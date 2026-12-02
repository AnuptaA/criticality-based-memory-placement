#!/usr/bin/env python3
"""Runtime check that every perf event this project uses is available.

Called by exp/perf_probe.sh (start of E1a and E3). Checks:
  - counter groups G1-G4 (exp/perf_run.py GROUPS): each slot must resolve to an
    event listed by `perf list` (refreshes the cached listing perf_run.py uses);
  - PEBS events (exp/pebs.py EVENTS): each must actually open under
    `perf record -e EV -c 1000003 -d -W -- true` (precise modifiers, ldlat).
Writes a JSON report to --out. Exit 0 if all present, 11 (G1) otherwise;
PERF_ALLOW_MISSING=1 (only after A approves) downgrades missing *uncore*
events (`unc_*`, group G4) to a warning (perf_run.py then skips them and
records them in `missing_events`). A missing core or PEBS event still stops
at G1 (A, 2026-12-01: pre-approved for uncore UPI/IMC events only).
"""
import argparse
import json
import os
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(__file__))
import pebs  # noqa: E402
import perf_run  # noqa: E402


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--perf", default=os.environ.get("PERF", "perf"))
    ap.add_argument("--out", required=True)
    a = ap.parse_args(argv)
    cache = os.path.join(os.environ.get("PERF_DIR", "/tmp"), ".perf_list.txt")
    if os.path.exists(cache):
        os.remove(cache)  # always check against a fresh listing
    report = {"groups": {}, "pebs": {}, "missing": []}
    for g in sorted(set(perf_run.GROUPS) - perf_run.OPTIONAL):
        chosen, missing = perf_run.resolve_events(g, a.perf)
        report["groups"][g] = {"chosen": chosen, "missing": missing}
        report["missing"] += [f"{g}:{m}" for m in missing]
    tmp = tempfile.mkdtemp(prefix="evcheck_")
    for name, ev in pebs.EVENTS.items():
        data = os.path.join(tmp, f"{name}.data")
        p = subprocess.run([a.perf, "record", "-e", ev, "-c", "1000003", "-d", "-W", "-o", data, "--", "true"],
                           capture_output=True, text=True)
        ok = p.returncode == 0
        report["pebs"][name] = {"event": ev, "opens": ok, "stderr_tail": "" if ok else p.stderr.strip()[-300:]}
        if not ok:
            report["missing"].append(f"PEBS:{ev}")
    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    with open(a.out, "w") as f:
        json.dump(report, f, indent=1)
    if report["missing"]:
        print("perf_events_check: missing or unopenable events: " + ", ".join(report["missing"]), file=sys.stderr)
        non_uncore = [m for m in report["missing"] if not m.split(":", 1)[1].startswith("unc_")]
        if os.environ.get("PERF_ALLOW_MISSING") == "1":
            if non_uncore:
                print("perf_events_check: PERF_ALLOW_MISSING=1 covers uncore events only; still missing: "
                      + ", ".join(non_uncore), file=sys.stderr)
                return perf_run.EXIT_G1
            print("perf_events_check: PERF_ALLOW_MISSING=1, continuing (missing uncore events are skipped and recorded)",
                  file=sys.stderr)
            return 0
        return perf_run.EXIT_G1
    print(f"perf_events_check: all {sum(len(v['chosen']) for v in report['groups'].values())} counter events "
          f"and {len(report['pebs'])} PEBS events available")
    return 0


if __name__ == "__main__":
    sys.exit(main())
