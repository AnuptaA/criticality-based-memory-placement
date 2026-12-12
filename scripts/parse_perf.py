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

Speed: the perf script text is read in large chunks and parsed by worker processes
(--jobs). Lines in perf 5.15's usual form (pid, event:, addr, raw data_src, decoded
'|...|' block, weight last) are parsed with one regex over the chunk, and mapped and
counted with numpy. Every other line goes through parse_line, as before. The outputs
are identical to a line-by-line pass (test T10 compares the two).
"""
import argparse
import collections
import multiprocessing as mp
import os
import re
import subprocess
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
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


# perf 5.15 sample line: "  PID EVENT: ADDR DATA_SRC <decoded ...|...> WEIGHT". The weight must be the last
# token, after the last '|' (parse_line: last number after the decoded block).
FAST = re.compile(r"^[ \t]*(\d+)[ \t]+(\S*[A-Za-z]\S*):[ \t]+(?:0x)?([0-9a-fA-F]+)[ \t]+(?:0x)?([0-9a-fA-F]+)[ \t][^\n]*\|"
                  r"[^|\n]*?[ \t](\d+)[ \t]*$", re.M)
CHUNK = int(os.environ.get("PARSE_PERF_CHUNK", 64 << 20))
NSRC = len(al.SOURCES)
SRC_IDX = {x: i for i, x in enumerate(al.SOURCES)}

_CTX = {}


def _init(ctx):
    _CTX.update(ctx)


def _aggregate(arr_i, page, nd, weight, src, codes_i):
    """Per-chunk sums keyed by (array, page) and, for codes, (node, page)."""
    out = {}
    if len(arr_i):
        kp = (arr_i.astype(np.uint64) << np.uint64(40)) | page.astype(np.uint64)
        u, inv = np.unique(kp, return_inverse=True)
        n = len(u)
        out["p"] = (u, np.bincount(inv, minlength=n), np.bincount(inv, weights=weight, minlength=n).astype(np.int64),
                    np.bincount(inv * NSRC + src, minlength=n * NSRC).reshape(n, NSRC))
        c = arr_i == codes_i
        if c.any():
            kn = (nd[c].astype(np.uint64) << np.uint64(24)) | page[c].astype(np.uint64)
            u, inv = np.unique(kn, return_inverse=True)
            out["n"] = (u, np.bincount(inv, minlength=len(u)),
                        np.bincount(inv, weights=weight[c], minlength=len(u)).astype(np.int64))
    return out


def parse_chunk(text):
    """Parse one chunk of perf script text (whole lines). Returns partial counts."""
    c = _CTX
    res = {"lines": 0, "parsed": 0, "pid": 0, "other": 0, "unmapped": 0, "events": collections.Counter(),
           "per_array": collections.Counter(), "unparsed": []}
    lines = text.split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    m = FAST.findall(text)
    # fast path only if every line is a sample line in the usual form; otherwise line by line
    if len(m) == len(lines):
        rows = m
        slow = []
    else:
        rows, slow = [], []
        for ln in lines:
            r = FAST.match(ln)
            if r and r.end() == len(ln):
                rows.append(r.groups())
            else:
                slow.append(ln)
    A, P, N, W, S = [], [], [], [], []
    if rows:
        pid_s, ev_s, addr_s, ds_s, w_s = zip(*rows)
        res["lines"] += len(rows)
        res["parsed"] += len(rows)
        ev_c = collections.Counter(ev_s)
        res["events"].update(ev_c)
        keep = np.ones(len(rows), dtype=bool)
        if c["event"]:
            bad = {e for e in ev_c if c["event"] not in e}
            if bad:
                keep = np.fromiter((e not in bad for e in ev_s), dtype=bool, count=len(rows))
                res["other"] += int((~keep).sum())
        pids = np.array(pid_s, dtype=np.int64)
        keep &= pids == c["pid"]
        idx = np.nonzero(keep)[0]
        res["pid"] += len(idx)
        if len(idx):
            addr = np.fromiter((int(addr_s[i], 16) for i in idx), dtype=np.uint64, count=len(idx))
            ds_u = {}
            src = np.fromiter((ds_u.setdefault(ds_s[i], SRC_IDX[al.classify_data_src(int(ds_s[i], 16))]) for i in idx),
                              dtype=np.int64, count=len(idx))
            w = np.array([w_s[i] for i in idx], dtype=np.int64)
            ai = np.searchsorted(c["starts"], addr, side="right").astype(np.int64) - 1
            ok = ai >= 0
            ok[ok] = addr[ok] < c["ends"][ai[ok]]
            res["unmapped"] += int((~ok).sum())
            ai, addr, w, src = ai[ok], addr[ok], w[ok], src[ok]
            base = c["starts"][ai]
            page = (addr // np.uint64(c["ps"]) - base // np.uint64(c["ps"])).astype(np.int64)
            nd = ((addr - base) // np.uint64(c["csize"])).astype(np.int64)
            for k, nm in enumerate(c["names"]):
                cnt = int((ai == k).sum())
                if cnt:
                    res["per_array"][nm] += cnt
            A.append(ai); P.append(page); N.append(nd); W.append(w); S.append(src)
    # other lines: the reference parser, line by line
    sa, sp, sn, sw, ss = [], [], [], [], []
    for line in slow:
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        res["lines"] += 1
        r = parse_line(line)
        if r is None:
            if len(res["unparsed"]) < 5:
                res["unparsed"].append(line[:200])
            continue
        res["parsed"] += 1
        spid, event, addr, weight, data_src, _ = r
        res["events"][event] += 1
        if c["event"] and c["event"] not in event:
            res["other"] += 1
            continue
        if spid != c["pid"]:
            continue
        res["pid"] += 1
        i = int(np.searchsorted(c["starts"], np.uint64(addr), side="right")) - 1
        if i < 0 or addr >= int(c["ends"][i]):
            res["per_array"]["<unmapped>"] += 1
            continue
        base = int(c["starts"][i])
        res["per_array"][c["names"][i]] += 1
        sa.append(i); sp.append(addr // c["ps"] - base // c["ps"]); sn.append((addr - base) // c["csize"])
        sw.append(weight or 0)
        ss.append(SRC_IDX[al.classify_data_src(data_src) if data_src is not None else "other"])
    if sa:
        A.append(np.array(sa, dtype=np.int64)); P.append(np.array(sp, dtype=np.int64))
        N.append(np.array(sn, dtype=np.int64)); W.append(np.array(sw, dtype=np.int64)); S.append(np.array(ss, dtype=np.int64))
    if res["unmapped"]:
        res["per_array"]["<unmapped>"] += res["unmapped"]
    if A:
        res["agg"] = _aggregate(np.concatenate(A), np.concatenate(P), np.concatenate(N), np.concatenate(W),
                                np.concatenate(S), c["codes_i"])
    return res


def chunks(stream):
    """Whole-line text chunks of about CHUNK bytes from a binary stream."""
    rest = b""
    while True:
        buf = stream.read(CHUNK)
        if not buf:
            break
        buf = rest + buf
        cut = buf.rfind(b"\n")
        if cut < 0:
            rest = buf
            continue
        rest = buf[cut + 1:]
        yield buf[:cut + 1].decode("utf-8")
    if rest:
        yield rest.decode("utf-8") + "\n"


def merge(parts, key):
    """Sum partial (keys, counts...) tuples over chunks. Sums are integers below 2**53, so the
    float bincount is exact."""
    parts = [p[key] for p in parts if key in p]
    if not parts:
        return None
    u, inv = np.unique(np.concatenate([p[0] for p in parts]), return_inverse=True)
    out = [u]
    for j in range(1, len(parts[0])):
        vals = np.concatenate([p[j] for p in parts]).astype(np.int64)
        if vals.ndim == 1:
            out.append(np.rint(np.bincount(inv, weights=vals, minlength=len(u))).astype(np.int64))
        else:
            out.append(np.stack([np.rint(np.bincount(inv, weights=vals[:, k], minlength=len(u))).astype(np.int64)
                                 for k in range(vals.shape[1])], axis=1))
    return out


def reference(args):
    """The original line-by-line pass (kept as the reference for tests: --reference)."""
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
    ap.add_argument("--jobs", type=int, default=min(8, os.cpu_count() or 1), help="worker processes")
    ap.add_argument("--reference", action="store_true", help="original line-by-line pass (slow; for tests)")
    args = ap.parse_args(argv)
    if args.reference:
        return reference(args)

    lay = al.load_layout(args.layout)
    pid = int(lay["pid"])
    ps = int(lay.get("page_size", al.PAGE))
    arrays = sorted(lay["arrays"].items(), key=lambda kv: kv[1]["base"])
    names = [n for n, _ in arrays]
    ctx = {"pid": pid, "ps": ps, "event": args.event, "names": names, "csize": al.code_size(lay),
           "starts": np.array([a["base"] for _, a in arrays], dtype=np.uint64),
           "ends": np.array([a["base"] + a["bytes"] for _, a in arrays], dtype=np.uint64),
           "codes_i": names.index("codes") if "codes" in names else -1}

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
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, bufsize=1 << 22)
        stream = proc.stdout
    elif args.script_text == "-":
        stream = sys.stdin.buffer
    else:
        stream = open(args.script_text, "rb")

    parts = []
    tot = collections.Counter()
    events, per_array = collections.Counter(), collections.Counter()
    unparsed = []

    def take(r):
        for k in ("lines", "parsed", "pid", "other"):
            tot[k] += r[k]
        events.update(r["events"])
        per_array.update(r["per_array"])
        unparsed.extend(r["unparsed"][:max(0, 5 - len(unparsed))])
        if "agg" in r:
            parts.append(r["agg"])

    if args.jobs <= 1:
        _init(ctx)
        for ch in chunks(stream):
            take(parse_chunk(ch))
    else:
        with mp.get_context("fork").Pool(args.jobs, initializer=_init, initargs=(ctx,)) as pool:
            pending = collections.deque()
            for ch in chunks(stream):  # at most 2 x jobs chunks in flight (bounded memory), results in order
                pending.append(pool.apply_async(parse_chunk, (ch,)))
                while len(pending) >= 2 * args.jobs:
                    take(pending.popleft().get())
            while pending:
                take(pending.popleft().get())
    if proc is not None:
        proc.wait()

    n_lines, n_parsed, n_pid = tot["lines"], tot["parsed"], tot["pid"]
    n_mapped = sum(v for k, v in per_array.items() if k != "<unmapped>")
    parsed_frac = n_parsed / n_lines if n_lines else 1.0
    pg = merge(parts, "p")
    with open(args.out + ".pages.csv", "w") as f:
        f.write("array,page_index,samples,lat_sum," + ",".join(al.SOURCES) + "\n")
        if pg is not None:
            u, cnt, lat, srcs = pg
            ai, page = (u >> np.uint64(40)).astype(np.int64), (u & np.uint64((1 << 40) - 1)).astype(np.int64)
            order = sorted(range(len(u)), key=lambda j: (al.ARRAY_ORDER.get(names[ai[j]], 9), names[ai[j]], page[j]))
            for j in order:
                f.write(f"{names[ai[j]]},{page[j]},{cnt[j]},{lat[j]}," + ",".join(str(x) for x in srcs[j]) + "\n")
    nd_ = merge(parts, "n")
    with open(args.out + ".nodes.csv", "w") as f:
        f.write("node,page_index,samples,lat_sum\n")
        if nd_ is not None:
            u, cnt, lat = nd_
            nd, page = (u >> np.uint64(24)).astype(np.int64), (u & np.uint64((1 << 24) - 1)).astype(np.int64)
            for j in np.lexsort((page, nd)):
                f.write(f"{nd[j]},{page[j]},{cnt[j]},{lat[j]}\n")
    summary = {
        "layout": args.layout, "pid": pid, "lines": n_lines, "parsed": n_parsed, "parsed_frac": parsed_frac,
        "samples_pid": n_pid, "samples_mapped": n_mapped,
        "mapped_frac": (n_mapped / n_pid) if n_pid else None,
        "per_array": dict(per_array), "events": dict(events), "other_event_skipped": tot["other"],
        "unparsed_examples": unparsed, "perf_script_fields": fields_used,
    }
    al.write_json(args.out + ".summary.json", summary)
    print(f"parse_perf: {n_lines} lines, {n_parsed} parsed, {n_pid} for pid {pid}, {n_mapped} mapped "
          f"({dict(per_array)})")
    if parsed_frac < args.min_parsed:
        al.die(f"only {parsed_frac:.3f} of lines parsed; examples: {unparsed}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
