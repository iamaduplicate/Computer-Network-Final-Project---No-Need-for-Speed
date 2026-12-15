"""Latency before the outage and right after playback resumed, 16 s outages that stalled.

The band is the interquartile range of undisturbed Normal-mode controls.
"""
import numpy as np
from matplotlib.patches import Patch

from common import COL, MODES, ONE, dot, figure, legend_top, size


def plot(data):
    s16 = data.stalled[data.stalled.D == 16]
    normal = data.trials.query("mode == 'Normal' and D == 0").base
    fig, ax = figure(ONE, 2.4)
    ax.axhspan(normal.quantile(.25), normal.quantile(.75), color=COL["Normal"], alpha=0.1, lw=0)
    for i, m in enumerate(MODES):
        k = s16[s16["mode"] == m].sort_values("base")
        x = i + np.linspace(-0.27, 0.27, len(k))
        ax.vlines(x, k.base, k.post, color=COL[m], lw=0.8, alpha=0.6)
        ax.scatter(x, k.base, s=size(10), color=COL[m], zorder=3)
        ax.scatter(x, k.post, s=size(12), facecolor="white", edgecolor=COL[m], zorder=3)
        ax.text(i, -1.5, f"n = {len(k)}", ha="center", va="top", color="0.35")
    ax.set(xticks=range(3), xticklabels=MODES, ylim=(-4, 41), xlim=(-0.5, 2.5),
           ylabel="Source-to-player latency (s)")
    legend_top(fig, [dot("before outage", "0.3"), dot("after resume", "0.3", hollow=True),
                     Patch(color=COL["Normal"], alpha=0.15, label="Normal controls (IQR)")])
    return fig
