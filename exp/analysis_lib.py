"""Shared analysis helpers: page math, layouts, rankings, comparison metrics.

Page definition (NOTES.md "Definitions"): a page is a 4 KB virtual page of an
index array; page_index = (addr >> 12) - (array_base >> 12). Equivalently, for
an array-relative byte offset `off` and m = base % 4096:
    page_index = (m + off) // 4096
Trace attribution (offset based) and PEBS attribution (address based) both go
through page_of(), so they agree whenever the runs share base % 4096 (R1).
"""
import json
import os
import sys

import numpy as np

PAGE = 4096
RANKED_ARRAYS = ("codes", "neighbors", "offsets")
ARRAY_ORDER = {"codes": 0, "neighbors": 1, "offsets": 2, "levels": 3}
CODE_SIZE = 512  # SIFT (d = 128, float32); use code_size(layout) for other datasets


def code_size(layout):
    """Bytes per vector in `codes` from a layout (elem_size); 512 if absent (SIFT)."""
    try:
        return int(layout["arrays"]["codes"]["elem_size"])
    except (KeyError, TypeError):
        return CODE_SIZE


class AnalysisError(Exception):
    pass


# ---------------------------------------------------------------- page math
def page_of(offset, base_mod, ps=PAGE):
    """Array-relative page index of array-relative byte offset(s)."""
    return (np.asarray(offset, dtype=np.int64) + int(base_mod)) // ps


def n_pages(nbytes, base_mod, ps=PAGE):
    if nbytes <= 0:
        return 0
    return (int(base_mod) + int(nbytes) - 1) // ps + 1


def page_byte_range(page_index, base_mod, nbytes, ps=PAGE):
    """[start, end) array-relative byte range covered by page_index."""
    s = np.asarray(page_index, dtype=np.int64) * ps - int(base_mod)
    e = s + ps
    return np.maximum(s, 0), np.minimum(e, int(nbytes))


def addr_to_page(addr, base, ps=PAGE):
    addr = np.asarray(addr, dtype=np.uint64).astype(np.int64)
    return addr // ps - int(base) // ps


# ---------------------------------------------------------------- layouts
def load_json(path):
    with open(path) as f:
        return json.load(f)


def load_layout(path):
    lay = load_json(path)
    if "arrays" not in lay:
        raise AnalysisError(f"{path}: not a layout file (no 'arrays')")
    for name, a in lay["arrays"].items():
        a.setdefault("base_mod_page", a["base"] % lay.get("page_size", PAGE))
    lay["_path"] = path
    return lay


def check_base_mod_consistent(layouts, arrays=RANKED_ARRAYS):
    """layouts: {run_name: layout}. Raise AnalysisError naming every mismatch."""
    problems = []
    names = list(layouts)
    for arr in arrays:
        vals = {}
        for n in names:
            a = layouts[n]["arrays"].get(arr)
            if a is None:
                problems.append(f"run '{n}' has no array '{arr}'")
                continue
            vals[n] = int(a["base_mod_page"])
        if len(set(vals.values())) > 1:
            detail = ", ".join(f"{n}={v}" for n, v in vals.items())
            problems.append(f"array '{arr}': base % 4096 differs across runs: {detail}")
        sizes = {n: int(layouts[n]["arrays"][arr]["bytes"]) for n in names if arr in layouts[n]["arrays"]}
        if len(set(sizes.values())) > 1:
            problems.append(f"array '{arr}': byte size differs across runs: {sizes}")
    if problems:
        raise AnalysisError("page identity check failed (R1):\n  " + "\n  ".join(problems))


# ---------------------------------------------------------------- rankings
def rank_order(values, arrays, pages):
    """Indices sorted by value descending, ties by (array, page_index) ascending."""
    values = np.asarray(values, dtype=np.float64)
    akey = np.array([ARRAY_ORDER[a] for a in arrays]) if not np.issubdtype(np.asarray(arrays).dtype, np.integer) \
        else np.asarray(arrays)
    return np.lexsort((np.asarray(pages), akey, -values))


def top_n(values, arrays, pages, n):
    return rank_order(values, arrays, pages)[: int(n)]


def spearman(x, y):
    from scipy.stats import spearmanr
    x = np.asarray(x, dtype=float)
    y = np.asarray(y, dtype=float)
    if np.all(x == x[0]) or np.all(y == y[0]):
        return float("nan")
    return float(spearmanr(x, y).correlation)


def top_overlap(a, b, arrays, pages, frac):
    """|top_frac(a) ∩ top_frac(b)| / |top_frac(a)|."""
    n = max(1, int(round(frac * len(a))))
    ta = set(top_n(a, arrays, pages, n).tolist())
    tb = set(top_n(b, arrays, pages, n).tolist())
    return len(ta & tb) / n


def capture(metric, ranking, arrays, pages, frac):
    """Share of sum(metric) on the top `frac` pages ranked by `ranking`."""
    metric = np.asarray(metric, dtype=float)
    tot = metric.sum()
    if tot == 0:
        return float("nan")
    n = max(1, int(round(frac * len(metric))))
    return float(metric[top_n(ranking, arrays, pages, n)].sum() / tot)


def h4_counts(H, samples, arrays, pages, frac=0.10):
    """H4 evidence: among the top `frac` of pages by H, how many got zero / < 5
    remote-miss samples. A reported result, not a gate."""
    H = np.asarray(H, dtype=np.float64)
    s = np.nan_to_num(np.asarray(samples, dtype=np.float64), nan=0.0)
    n = max(1, int(round(frac * len(H))))
    top = top_n(H, arrays, pages, n)
    z = int((s[top] == 0).sum())
    lt5 = int((s[top] < 5).sum())
    return {"top10_by_H_pages": n, "zero_samples": z, "lt5_samples": lt5, "frac_zero": z / n, "frac_lt5": lt5 / n}


def budget_count(universe, pct):
    return int(round(universe * pct / 100.0))


# ---------------------------------------------------------------- data_src
# Linux perf_mem_data_src bitfields (include/uapi/linux/perf_event.h).
LVL_NA, LVL_HIT, LVL_MISS, LVL_L1, LVL_LFB, LVL_L2, LVL_L3 = 0x1, 0x2, 0x4, 0x8, 0x10, 0x20, 0x40
LVL_LOC_RAM, LVL_REM_RAM1, LVL_REM_RAM2, LVL_REM_CCE1, LVL_REM_CCE2 = 0x80, 0x100, 0x200, 0x400, 0x800
LVLNUM_ANY_CACHE, LVLNUM_LFB, LVLNUM_RAM, LVLNUM_PMEM = 0xB, 0xC, 0xD, 0xE
SOURCES = ("l1", "lfb", "l2", "l3", "local_dram", "remote_dram", "remote_cache", "other")


def classify_data_src(ds):
    """Map a raw data_src value to one of SOURCES."""
    ds = int(ds)
    lvl = (ds >> 5) & 0x3FFF
    lvl_num = (ds >> 33) & 0xF
    remote = (ds >> 37) & 0x1
    if lvl & (LVL_REM_RAM1 | LVL_REM_RAM2):
        return "remote_dram"
    if lvl & LVL_LOC_RAM:
        return "local_dram"
    if lvl & (LVL_REM_CCE1 | LVL_REM_CCE2):
        return "remote_cache"
    if lvl & LVL_HIT:
        if lvl & LVL_L1:
            return "l1"
        if lvl & LVL_LFB:
            return "lfb"
        if lvl & LVL_L2:
            return "l2"
        if lvl & LVL_L3:
            return "l3"
    # Kernels >= 5.x on SKL/SKX (intel_pmu_pebs_data_source_skl) encode some L3
    # misses only through mem_lvl_num + remote, with mem_lvl = HIT (no level
    # bit): e.g. remote DRAM = LVLNUM_RAM | REM, remote cache = LVLNUM_ANY_CACHE | REM.
    if lvl_num and not (lvl & LVL_MISS):
        if lvl_num == LVLNUM_RAM:
            return "remote_dram" if remote else "local_dram"
        if lvl_num in (LVLNUM_ANY_CACHE, 3) and remote:
            return "remote_cache"
        return {1: "l1", 2: "l2", 3: "l3", LVLNUM_LFB: "lfb"}.get(lvl_num, "other")
    return "other"


def encode_data_src(source):
    """Inverse used by synthetic fixtures (op=LOAD, hit at the given level)."""
    lvl = {"l1": LVL_L1 | LVL_HIT, "lfb": LVL_LFB | LVL_HIT, "l2": LVL_L2 | LVL_HIT, "l3": LVL_L3 | LVL_HIT,
           "local_dram": LVL_LOC_RAM | LVL_HIT, "remote_dram": LVL_REM_RAM1 | LVL_HIT,
           "remote_cache": LVL_REM_CCE1 | LVL_HIT, "other": LVL_NA}[source]
    return 0x2 | (lvl << 5)  # mem_op = LOAD (0x2)


# ---------------------------------------------------------------- misc
def write_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w") as f:
        json.dump(obj, f, indent=1, sort_keys=True)
        f.write("\n")


def sha256_file(path):
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def die(msg, code=1):
    print(f"FATAL: {msg}", file=sys.stderr)
    sys.exit(code)
