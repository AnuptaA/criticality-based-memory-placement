#!/usr/bin/env python3
"""Map PEBS samples from `perf script` output to index pages.

Input: text from
    perf script -F event,pid,addr,weight,data_src -i <perf.data>
(either --script-text FILE, or --perf-data FILE to run perf script here).
Each sample line looks like (perf 5.15; spacing varies):
    1234 mem_load_l3_miss_retired.remote_dram:  7f12a4c01040   1080142 |OP LOAD|LVL ...|...       0
Parsing is order-agnostic for weight: the first hex token after the event is
the data address, the token directly before the decoded '|...|' block is the
raw data_src, and the remaining decimal token is the weight (latency).

Only samples whose pid matches layout.json are kept. Each address is mapped
to (array, page_index) with page_index = (addr >> 12) - (base >> 12); codes
addresses also map to node = (addr - codes_base) // 512.

Outputs (prefix --out PREFIX):
  PREFIX.pages.csv   array,page_index,samples,lat_sum,<one column per source>
  PREFIX.nodes.csv   node,page_index,samples,lat_sum  (codes samples only; a
                     512 B vector can straddle two pages when base % 4096 != 0)
  PREFIX.summary.json  totals, mapped fraction, unparsed lines, per-array counts
"""
import argparse
import collections
import re
import subprocess
import sys

import numpy as np

sys.path.insert(0, __import__("os").path.dirname(__file__))
import analysis_lib as al  # noqa: E402

HEX = re.compile(r"^(0x)?[0-9a-fA-F]+$")
DEC = re.compile(r"^[0-9]+$")


def parse_line(line):
    """Return (pid, event, addr, weight, data_src) or None if not a sample line."""
    line = line.rstrip("\n")
    if not line.strip() or line.lstrip().startswith("#"):
        return None
    decoded = ""
    bar = line.find("|")
    if bar >= 0:
        last = line.rfind("|")
        decoded = line[bar:last + 1]
        pre, post = line[:bar], line[last + 1:]
    else:
        pre, post = line, ""
    toks = pre.split()
    ev_i = next((i for i, t in enumerate(toks) if t.endswith(":") and any(c.isalpha() for c in t)), None)
    if ev_i is None or ev_i == 0:
        return None
    pid_tok = toks[ev_i - 1]
    if "/" in pid_tok:  # pid/tid form
        pid_tok = pid_tok.split("/")[0]
    if not DEC.match(pid_tok):
        return None
    pid = int(pid_tok)
    event = toks[ev_i][:-1]
    rest = toks[ev_i + 1:]
    if not rest or not HEX.match(rest[0]):
        return None
    addr = int(rest[0], 16)
    data_src = None
    weight = None
    middle = rest[1:]
    if bar >= 0:
        # data_src: raw hex printed right after the address, then perf's decoded
        # text. perf 5.15.223 (c6420) drops the leading "|OP LOAD|LVL " so the
        # decoded text starts with words ("LFB or LFB hit|SNP ...|BLK  N/A");
        # older output starts with "|OP LOAD|...". weight is the last number on
        # the line (after the decoded block), else a number before data_src.
        if middle and HEX.match(middle[0]):
            data_src = int(middle[0], 16)
            middle = middle[1:]
        post_nums = [t for t in post.split() if DEC.match(t)]
        if post_nums:
            weight = int(post_nums[-1])
        else:
            nums = [t for t in middle if DEC.match(t)]
            weight = int(nums[0]) if nums else None
        return pid, event, addr, weight, data_src, decoded
    nums = [t for t in middle + post.split() if DEC.match(t)]
    if nums:
        weight = int(nums[0])
    return pid, event, addr, weight, data_src, decoded


def probe_fields(perf, perf_data, fields):
    """True if `perf script -F fields` accepts this perf.data.

    perf 5.15 has no `perf script --max-events`, so start perf script, read
    one output line, and stop it. A rejected field set makes perf script exit
    non-zero before printing any sample.
    """
    p = subprocess.Popen([perf, "script", "-F", fields, "-i", perf_data],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    first = p.stdout.readline()
    if first:
        p.kill()
        p.communicate()
        return True, ""
    _, err = p.communicate()
    return p.returncode == 0, err


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--script-text", help="perf script output file ('-' for stdin)")
    src.add_argument("--perf-data", help="perf.data file; runs perf script")
    ap.add_argument("--perf", default="perf")
    ap.add_argument("--layout", required=True)
    ap.add_argument("--event", default=None, help="keep only this event name (substring match)")
    ap.add_argument("--out", required=True, help="output prefix")
    ap.add_argument("--min-parsed", type=float, default=0.99,
                    help="fail if fewer than this fraction of non-comment lines parse")
    args = ap.parse_args(argv)

    lay = al.load_layout(args.layout)
    pid = int(lay["pid"])
    ps = int(lay.get("page_size", al.PAGE))
    arrays = sorted(lay["arrays"].items(), key=lambda kv: kv[1]["base"])
    starts = np.array([a["base"] for _, a in arrays], dtype=np.uint64)
    ends = np.array([a["base"] + a["bytes"] for _, a in arrays], dtype=np.uint64)
    names = [n for n, _ in arrays]
    csize = al.code_size(lay)  # bytes per vector (512 for SIFT, 3840 for GIST)

    fields_used = None
    proc = None
    if args.perf_data:
        # perf script refuses fields the samples lack; try smaller field sets.
        err = ""
        for fields in ("event,pid,addr,weight,data_src", "event,pid,addr,data_src", "event,pid,addr"):
            ok, err = probe_fields(args.perf, args.perf_data, fields)
            if ok:
                fields_used = fields
                break
        if fields_used is None:
            al.die(f"perf script failed for all field sets: {err[:500]}")
        proc = subprocess.Popen([args.perf, "script", "-F", fields_used, "-i", args.perf_data],
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, bufsize=1 << 20)
        lines = proc.stdout
    elif args.script_text == "-":
        lines = sys.stdin
    else:
        lines = open(args.script_text)

    n_lines = n_parsed = n_pid = n_mapped = 0
    n_other_event = 0
    pages = collections.defaultdict(lambda: [0, 0, collections.Counter()])
    nodes = collections.defaultdict(lambda: [0, 0])
    per_array = collections.Counter()
    events = collections.Counter()
    unparsed_examples = []
    for line in lines:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        n_lines += 1
        r = parse_line(line)
        if r is None:
            if len(unparsed_examples) < 5:
                unparsed_examples.append(line[:200])
            continue
        n_parsed += 1
        spid, event, addr, weight, data_src, _ = r
        events[event] += 1
        if args.event and args.event not in event:
            n_other_event += 1
            continue
        if spid != pid:
            continue
        n_pid += 1
        i = int(np.searchsorted(starts, np.uint64(addr), side="right")) - 1
        if i < 0 or addr >= int(ends[i]):
            per_array["<unmapped>"] += 1
            continue
        name = names[i]
        base = int(starts[i])
        n_mapped += 1
        per_array[name] += 1
        p = addr // ps - base // ps
        rec = pages[(name, p)]
        rec[0] += 1
        rec[1] += weight or 0
        rec[2][al.classify_data_src(data_src) if data_src is not None else "other"] += 1
        if name == "codes":
            nd = (addr - base) // csize
            nodes[(nd, p)][0] += 1
            nodes[(nd, p)][1] += weight or 0

    if proc is not None:
        proc.wait()
    parsed_frac = n_parsed / n_lines if n_lines else 1.0
    with open(args.out + ".pages.csv", "w") as f:
        f.write("array,page_index,samples,lat_sum," + ",".join(al.SOURCES) + "\n")
        for (name, p) in sorted(pages, key=lambda k: (al.ARRAY_ORDER.get(k[0], 9), k[0], k[1])):
            s, lat, c = pages[(name, p)]
            f.write(f"{name},{p},{s},{lat}," + ",".join(str(c[x]) for x in al.SOURCES) + "\n")
    with open(args.out + ".nodes.csv", "w") as f:
        f.write("node,page_index,samples,lat_sum\n")
        for nd, p in sorted(nodes):
            f.write(f"{nd},{p},{nodes[(nd, p)][0]},{nodes[(nd, p)][1]}\n")
    summary = {
        "layout": args.layout, "pid": pid, "lines": n_lines, "parsed": n_parsed, "parsed_frac": parsed_frac,
        "samples_pid": n_pid, "samples_mapped": n_mapped,
        "mapped_frac": (n_mapped / n_pid) if n_pid else None,
        "per_array": dict(per_array), "events": dict(events), "other_event_skipped": n_other_event,
        "unparsed_examples": unparsed_examples, "perf_script_fields": fields_used,
    }
    al.write_json(args.out + ".summary.json", summary)
    print(f"parse_perf: {n_lines} lines, {n_parsed} parsed, {n_pid} for pid {pid}, {n_mapped} mapped "
          f"({dict(per_array)})")
    if parsed_frac < args.min_parsed:
        al.die(f"only {parsed_frac:.3f} of lines parsed; examples: {unparsed_examples}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
