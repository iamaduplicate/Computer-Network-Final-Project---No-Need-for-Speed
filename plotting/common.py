"""Shared data loading, derived quantities and plot styling.

Every figure module imports `load`, the palette constants and the helpers
from here, so a change to a colour, a definition or a column name is made
in one place.

Definitions used across figures
-------------------------------
effective outage  scheduled outage + network recovery time from the pcap
                  (median recovery is used where a trial has no pcap value)
buffer deficit    effective outage - buffer ahead at outage onset
restart overhead  median of (stall - deficit) over stalled trials
"""
from dataclasses import dataclass

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.lines import Line2D

MODES = ["Normal", "Low", "Ultra-low"]
COL = {"Normal": "#2f5d8c", "Low": "#d9822b", "Ultra-low": "#2e8b57"}
MRK = {480: "o", 720: "s", 1080: "^"}
RED = "#b22222"
SESSION_S, OUTAGE_AT_S = 300, 150

# en.csv header -> short column name
COLUMNS = {
    "Height (px)": "h", "Mode": "mode", "Outage (s)": "D",
    "Baseline latency (s)": "base", "Time below 5 s (%)": "below5",
    "Event buffer (s)": "ebuf", "Stall (s)": "stall", "Skipped (s)": "skip",
    "Added delay (s)": "add", "Network recovery (s)": "netrec",
    "Latency recovery (s)": "latrec", "Min sender speed (×)": "speed",
    "Baseline stalls": "bstalls", "Quality note": "note",
}

# Normal-mode outages from the report that are not in en.csv
# (3 with automatic quality, 3 with an overseas sender). Buffer and stall in s.
EXTRA = pd.DataFrame({"ebuf": [21.1, 16.2, 14.1, 17.1, 16.0, 16.0],
                      "stall": [0, 1.25, 2.96, 3.07, 1.56, 2.74]})


@dataclass
class Data:
    """All trials plus the subsets the figures use."""
    trials: pd.DataFrame    # all 60 fixed-quality trials
    outages: pd.DataFrame   # trials with an outage, with eff/deficit columns
    stalled: pd.DataFrame   # outage trials that stalled, with post/window columns
    extra: pd.DataFrame     # Auto and overseas outages, with a deficit column
    overhead: float         # median restart overhead (s)


def load(csv_path):
    """Read en.csv and compute every derived quantity once."""
    d = pd.read_csv(csv_path, na_values=["—"], encoding="utf-8-sig")
    d = d.rename(columns=COLUMNS)[list(COLUMNS.values())]

    o = d[d.D > 0].copy()
    o["eff"] = o.D + o.netrec.fillna(o.netrec.median())
    o["deficit"] = o.eff - o.ebuf
    st = o[o.stall > 0].copy()
    overhead = float((st.stall - st.deficit.clip(lower=0)).median())
    st["post"] = st.base + st["add"]                        # latency right after resume
    st["window"] = SESSION_S - OUTAGE_AT_S - st.eff         # observation left after the outage

    extra = EXTRA.assign(deficit=16 + o.netrec.median() - EXTRA.ebuf)
    return Data(d, o, st, extra, overhead)


# ---------------------------------------------------------------- styling
THEMES = {
    # ACM two-column paper: 8 pt text, widths in inches
    "paper": dict(font=8, scale=1.0, bg="white", ink="black"),
    # Slides: larger text, figure background matched to the deck
    "slides": dict(font=13, scale=1.8, bg="#F6F8F8", ink="#152B3D"),
}
ONE, TWO = 3.33, 7.0     # ACM column and page width (in)
_scale = 1.0


def set_theme(name="paper"):
    """Apply a theme to matplotlib's global settings."""
    global _scale
    t = THEMES[name]
    _scale = t["scale"]
    plt.rcParams.update({
        "font.family": "sans-serif", "font.size": t["font"],
        "axes.labelsize": t["font"], "legend.fontsize": t["font"] - 1,
        "xtick.labelsize": t["font"] - 1, "ytick.labelsize": t["font"] - 1,
        "figure.facecolor": t["bg"], "axes.facecolor": t["bg"], "savefig.facecolor": t["bg"],
        "text.color": t["ink"], "axes.labelcolor": t["ink"],
        "xtick.color": t["ink"], "ytick.color": t["ink"],
        "axes.spines.top": False, "axes.spines.right": False, "axes.linewidth": 0.6,
        "legend.frameon": False, "legend.handletextpad": 0.3,
        "savefig.bbox": "tight", "savefig.pad_inches": 0.03, "pdf.fonttype": 42,
    })


def figure(w, h, **kw):
    """plt.subplots with a size given in paper inches, scaled for the theme."""
    return plt.subplots(figsize=(w * _scale, h * _scale), **kw)


def size(points):
    """Marker or annotation size in paper units, scaled for the theme."""
    return points * _scale


# ---------------------------------------------------------------- helpers
def jitter(n, width, seed):
    """Reproducible horizontal jitter for strip plots."""
    return np.random.default_rng(seed).uniform(-width, width, n)


def dot(label, color="0.4", marker="o", hollow=False):
    """Legend handle for a scatter marker."""
    return Line2D([], [], color=color, marker=marker, ls="", ms=size(4.5),
                  mfc="none" if hollow else color, label=label)


MODE_HANDLES = [dot(m, COL[m]) for m in MODES]
RES_HANDLES = [dot(f"{h}p", marker=m) for h, m in MRK.items()]


def legend_top(fig, handles, ncol=None):
    """Put the legend above the axes so it never covers data."""
    fig.legend(handles=handles, loc="lower center", bbox_to_anchor=(0.5, 0.99),
               ncol=ncol or len(handles))


def panel_label(ax, letter, x=-0.12):
    """Bold (a), (b) label in the top-left corner of an axis."""
    ax.text(x, 1.02, f"({letter})", transform=ax.transAxes, fontweight="bold")


def strip(ax, df, col, x0, color, width=0.2, seed=0):
    """Strip plot of df[col] at x0, offset by resolution and marked by shape."""
    for j, (h, m) in enumerate(MRK.items()):
        v = df[df.h == h][col].dropna()
        ax.scatter(x0 + (j - 1) * width + jitter(len(v), 0.04, seed + j), v, marker=m,
                   s=size(13), color=color, edgecolor="white", lw=0.3, zorder=3)
