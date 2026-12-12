"""Shared style, data access and number checks for the figure scripts in this directory.

Every figure is drawn twice: a PDF at exactly its print size (width x height in inches, fonts >= 7 pt;
no tight-bbox cropping, constrained layout fits everything inside the page) and a PNG at 200 dpi whose fonts
are 13 pt (the same layout scaled up). Outputs go to analysis/figures/out/.

Numbers are taken from the final run: results/final/csv/*_by_campaign.csv (scripts/aggregate.py; the
`campaign` column is the repetition) and, where needed, each repetition's signals.csv.gz, aggregated the
same way as scripts/report_numbers.py. Repetitions: SIFT and GIST at recall 0.90 rep1-rep4, every other
configuration rep1-rep3. All six metrics are treated the same way. check() compares each plotted number
with results/final/report_numbers.md at the precision printed there; any mismatch stops the script before
anything is drawn.
"""
import os
import re
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.abspath(os.path.join(HERE, "..", ".."))
RES = os.path.join(REPO, "results")
CSV = os.path.join(RES, "final", "csv")
REPORT = os.path.join(RES, "final", "report_numbers.md")
OUT = os.path.join(HERE, "out")
sys.path.insert(0, os.path.join(REPO, "scripts"))
import workloads as wl  # noqa: E402

# ------------------------------------------------------------------ fixed encodings
METRICS = ("C_cal", "C_core", "M", "C_TOR", "C_proxy", "H")  # drawing / legend order
NON_H = tuple(m for m in METRICS if m != "H")
METRIC_COLOR = {"C_cal": "#257de0", "C_core": "#6a4ce2", "M": "#f47230", "C_TOR": "#00b894", "C_proxy": "#f2a600",
                "H": "#8a8a8a"}
METRIC_LABEL = {"C_cal": r"$C_{\mathrm{cal}}$ (calibrated cost)", "M": r"$M$ (miss count)",
                "C_core": r"$C_{\mathrm{core}}$ (core counter cost)",
                "C_TOR": r"$C_{\mathrm{TOR}}$ (uncore counter cost)",
                "C_proxy": r"$C_{\mathrm{proxy}}$ (code-based cost)", "H": r"$H$ (hotness)"}
METRIC_SHORT = {"C_cal": r"$C_{\mathrm{cal}}$", "C_core": r"$C_{\mathrm{core}}$", "M": r"$M$",
                "C_TOR": r"$C_{\mathrm{TOR}}$",
                "C_proxy": r"$C_{\mathrm{proxy}}$", "H": r"$H$"}
ARRAYS = ("codes", "neighbors", "offsets")
ARRAY_COLOR = {"codes": "#6a4ce2", "neighbors": "#ee7fac", "offsets": "#008a17"}
INK, INK2, GRID = "#191919", "#666666", "#e5e5e5"
GAP_YLABEL = "Gap closed vs. hotness (%)"  # y label of rq3_placement and rq4_ablations

BUDGETS = (1, 5, 10)
MAIN = ("sift_r90", "gist_r90")
CONFIGS = ("sift_r90", "gist_r90", "sift_r80", "sift_r95", "zipf06_r90", "zipf08_r90", "zipf099_r90")
REPORT_NAME = {"sift_r90": "SIFT main (recall 0.90)", "gist_r90": "GIST main (recall 0.90)",
               "sift_r80": "SIFT recall 0.80", "sift_r95": "SIFT recall 0.95", "zipf06_r90": "SIFT-Zipf s=0.6",
               "zipf08_r90": "SIFT-Zipf s=0.8", "zipf099_r90": "SIFT-Zipf s=0.99"}
CONFIG_LABEL = {"sift_r90": "SIFT", "gist_r90": "GIST", "sift_r80": "SIFT, recall 0.80",
                "sift_r95": "SIFT, recall 0.95", "zipf06_r90": "SIFT, s = 0.6", "zipf08_r90": "SIFT, s = 0.8",
                "zipf099_r90": "SIFT, s = 0.99"}
# H buckets as stored by scripts/analysis.py (each excludes the ones above it) and their display labels
BUCKETS = ("top 0.1%", "top 1%", "top 10%", "rest")
BUCKET_LABEL = {"top 0.1%": "top 0.1%", "top 1%": "0.1–1%", "top 10%": "1–10%", "rest": "rest"}

PRINT_PT = 7.0          # base font of the PDFs (smallest text at final size)
SLIDE_PT = 13.0         # base font of the PNGs
SINGLE, DOUBLE = 3.33, 7.0  # print widths, single and double column (in; ACM sigplan two-column)


# ------------------------------------------------------------------ campaigns and aggregation
def camps(cfg):
    """Repetitions of the final run for a configuration."""
    return ["rep1", "rep2", "rep3", "rep4"] if cfg in MAIN else ["rep1", "rep2", "rep3"]


def by(name):
    path = os.path.join(CSV, f"{name}_by_campaign.csv")
    if not os.path.exists(path):
        missing(path)
    return pd.read_csv(path)


def sel(df, cfg, **kw):
    d = df[(df.config == cfg) & df.campaign.isin(camps(cfg))]
    for k, v in kw.items():
        d = d[d[k] == v]
    return d


def mean_se(x):
    x = pd.Series(x, dtype=float).dropna()
    se = x.std(ddof=1) / np.sqrt(len(x)) if len(x) > 1 else float("nan")
    return float(x.mean()), float(se)


def headroom_cell(g):
    """Same as scripts/report_numbers.py: mean gap closed (%), paired difference vs H (points) and its SE =
    max(across-repetition SE, combined within-round SE sqrt(sum se_c^2) / n)."""
    n = len(g)
    h = 100 * g.headroom.mean()
    d = 100 * g.diff_vs_H.mean()
    se_across = 100 * g.diff_vs_H.std(ddof=1) / np.sqrt(n) if n > 1 else 0.0
    se_within = 100 * np.sqrt((g.diff_vs_H_se ** 2).sum()) / n
    return h, d, max(se_across, se_within), n


def gap_table(cfgs):
    """Rows (config, metric, budget, gap %, diff vs H points, SE points, campaigns)."""
    hd = by("headroom")
    rows = []
    for cfg in cfgs:
        for m in METRICS:
            for b in BUDGETS:
                g = sel(hd, cfg, policy=m, budget_pct=b)
                if not len(g):
                    missing(f"headroom rows for {cfg} {m} {b}%")
                h, d, se, n = headroom_cell(g)
                rows.append(dict(config=cfg, metric=m, budget=b, gap=h, diff=d, se=se, campaigns=n))
    return pd.DataFrame(rows)


def signals(cfg, campaign):
    path = os.path.join(wl.config_dir(campaign, cfg, RES), "signals.csv.gz")
    if not os.path.exists(path):
        missing(path)
    return pd.read_csv(path)


def missing(what):
    print(f"MISSING INPUT: {what}; figure skipped", file=sys.stderr)
    sys.exit(3)


# ------------------------------------------------------------------ report_numbers.md checks
def report_tables(section):
    """[(bold title or None, header, rows)] of the tables in '## <section>.' of report_numbers.md."""
    text = open(REPORT).read()
    m = re.search(rf"^## {section}\. .*?$(.*?)(?=^## \d+\. |\Z)", text, flags=re.M | re.S)
    if not m:
        raise SystemExit(f"report_numbers.md has no section {section}")
    out, title, tab = [], None, []
    for line in m.group(1).splitlines() + [""]:
        if line.startswith("|"):
            tab.append([c.strip() for c in line.strip().strip("|").split("|")])
            continue
        if tab:
            out.append((title, tab[0], tab[2:]))
            tab = []
        b = re.match(r"\*\*(.+?)\*\*", line)
        if b:
            title = b.group(1)
    return out


def report_table(section, title=None):
    for t, header, rows in report_tables(section):
        if title is None or t == title:
            return header, rows
    raise SystemExit(f"report_numbers.md section {section} has no table '{title}'")


def num(cell):
    """Leading number of a cell like '3.65 (+0.22 ± 0.08 ✓)' or '0.037 ± 0.000'."""
    return float(re.match(r"\s*([-+]?[\d,]*\.?\d+)", cell).group(1).replace(",", ""))


def decimals(cell):
    m = re.match(r"\s*[-+]?[\d,]*\.(\d+)", cell)
    return len(m.group(1)) if m else 0


class Checker:
    """Collects comparisons against the report; finish() stops the script on any mismatch."""

    def __init__(self, name):
        self.name, self.bad, self.n = name, [], 0

    def __call__(self, what, value, cell, tol=None):
        dec = decimals(cell)
        self.n += 1
        if abs(value - num(cell)) > (0.5 * 10 ** -dec if tol is None else tol) + 1e-9:
            self.bad.append(f"{what}: computed {value:.{dec + 2}f}, report_numbers.md has {cell}")

    def finish(self):
        if self.bad:
            print(f"\n{self.name}: {len(self.bad)} number(s) differ from results/final/report_numbers.md; not plotting:",
                  file=sys.stderr)
            for b in self.bad:
                print("  " + b, file=sys.stderr)
            sys.exit(2)
        print(f"{self.name}: {self.n} numbers match results/final/report_numbers.md")


def check_gaps(chk, tab):
    """Compare gap closed, difference and SE with the headroom tables of section 10."""
    for cfg, g in tab.groupby("config", sort=False):
        header, rows = report_table(10, REPORT_NAME[cfg])
        for r in rows:
            m = r[0]
            for b in BUDGETS:
                cell = r[header.index(f"{b}% headroom")]
                x = g[(g.metric == m) & (g.budget == b)].iloc[0]
                chk(f"{cfg} {m} {b}% gap", x.gap, cell)
                pm = re.search(r"\(([+-][\d.]+) ± ([\d.]+)", cell)
                if m != "H":
                    chk(f"{cfg} {m} {b}% diff", x["diff"], pm.group(1))
                    chk(f"{cfg} {m} {b}% SE", x.se, pm.group(2))


# ------------------------------------------------------------------ drawing
def _rc(scale):
    fs = PRINT_PT * scale
    plt.rcdefaults()
    plt.rcParams.update({
        "font.family": "DejaVu Sans", "font.size": fs, "axes.titlesize": fs, "axes.labelsize": fs,
        "xtick.labelsize": fs, "ytick.labelsize": fs, "legend.fontsize": fs, "legend.title_fontsize": fs,
        "text.color": INK, "axes.labelcolor": INK, "axes.edgecolor": INK2, "xtick.color": INK2,
        "ytick.color": INK2, "xtick.labelcolor": INK, "ytick.labelcolor": INK,
        "axes.spines.top": False, "axes.spines.right": False,
        "axes.grid": True, "axes.grid.axis": "y", "grid.color": GRID, "grid.linewidth": 0.6 * scale,
        "axes.axisbelow": True, "axes.linewidth": 0.6 * scale, "axes.titleweight": "bold",
        "xtick.major.width": 0.6 * scale, "ytick.major.width": 0.6 * scale,
        "xtick.major.size": 2.5 * scale, "ytick.major.size": 2.5 * scale,
        "lines.linewidth": 1.4 * scale, "lines.markersize": 4.5 * scale, "patch.linewidth": 0,
        "legend.frameon": False, "mathtext.fontset": "dejavusans",
        "pdf.fonttype": 42, "savefig.dpi": 200,
    })


def save(name, draw, width, height):
    """draw(fig, s) builds the figure; s is the scale factor (1 for the PDF, 13/7 for the PNG).
    The PDF page is exactly width x height inches (checked after saving)."""
    os.makedirs(OUT, exist_ok=True)
    paths = []
    for ext, s in (("pdf", 1.0), ("png", SLIDE_PT / PRINT_PT)):
        _rc(s)
        fig = plt.figure(figsize=(width * s, height * s), layout="constrained")
        fig.get_layout_engine().set(h_pad=0.02 * s, w_pad=0.02 * s, hspace=0.02, wspace=0.02)
        draw(fig, s)
        p = os.path.join(OUT, f"{name}.{ext}")
        meta = {"CreationDate": None} if ext == "pdf" else None  # byte-identical PDFs on rebuild
        fig.savefig(p, facecolor="white", metadata=meta)
        plt.close(fig)
        paths.append(p)
    box = re.search(rb"/MediaBox \[\s*0 0 ([\d.]+) ([\d.]+)\s*\]", open(paths[0], "rb").read())
    w_in, h_in = float(box.group(1)) / 72, float(box.group(2)) / 72
    if abs(w_in - width) > 0.005 or abs(h_in - height) > 0.005:
        sys.exit(f"{name}.pdf is {w_in:.3f} x {h_in:.3f} in, expected {width} x {height}")
    for p in paths:
        print("wrote", os.path.relpath(p, REPO))
    print(f"size {name}.pdf: {w_in:.2f} x {h_in:.2f} in")


def zero_line(ax, s, dashed=False):
    ax.axhline(0, color=INK, lw=0.8 * s, ls="--" if dashed else "-", zorder=1)


def bar_legend(fig, keys, colors, labels, s, ncol, y=1.0):
    handles = [plt.Rectangle((0, 0), 1, 1, color=colors[k]) for k in keys]
    fig.legend(handles, [labels[k] for k in keys], loc="outside upper center", ncol=ncol,
               handlelength=1.0, handleheight=0.9, handletextpad=0.4, columnspacing=1.0, borderaxespad=0)
