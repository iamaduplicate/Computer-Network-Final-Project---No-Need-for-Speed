"""Who stalled during a 16 s outage.

(a) Each trial placed by its buffer at outage onset; filled = stalled,
    hollow = played through. (b) Stall length of stalled trials; the median is drawn as a line and printed under each mode.
"""
import numpy as np

from common import COL, MODES, RED, TWO, dot, figure, jitter, legend_top, panel_label, size


def plot(data):
    o = data.outages[data.outages.D == 16]
    fig, (ax, bx) = figure(TWO, 2.6, ncols=2, gridspec_kw={"width_ratios": [1.35, 1]})
    ax.axvline(16, color=RED, lw=1.2)
    ax.annotate("16 s outage", (16, 1), xycoords=("data", "axes fraction"), xytext=(4, -4),
                textcoords="offset points", va="top", color=RED)
    for i, m in enumerate(MODES):
        k = o[o["mode"] == m]
        y = 2 - i + jitter(len(k), 0.18, i)
        hit = (k.stall > 0).to_numpy()
        ax.scatter(k.ebuf[hit], y[hit], s=size(30), color=COL[m], edgecolor="white", zorder=3)
        ax.scatter(k.ebuf[~hit], y[~hit], s=size(30), facecolor="none", edgecolor=COL[m], lw=1.5, zorder=3)
        ax.annotate(f"{hit.sum()} of {len(k)} stalled", (1, 2 - i), xycoords=("axes fraction", "data"),
                    xytext=(6, 0), textcoords="offset points", va="center", color=COL[m], fontweight="bold")

        s = k[hit].stall
        bx.scatter(i + jitter(len(s), 0.15, i), s, s=size(25), color=COL[m], edgecolor="white", zorder=3)
        bx.hlines(s.median(), i - .32, i + .32, color=COL[m], lw=2)
    ax.set(yticks=[2, 1, 0], yticklabels=MODES, ylim=(-0.6, 2.6), xlim=(0, 25),
           xlabel="Buffer ahead when the outage began (s)")
    medians = o[o.stall > 0].groupby("mode").stall.median()
    bx.set(xticks=range(3), xticklabels=[f"{m}\n{medians[m]:.1f} s" for m in MODES], xlim=(-0.6, 2.6),
           ylim=(0, 22), ylabel="Stall length (s), stalled trials")
    panel_label(ax, "a", -0.02)
    panel_label(bx, "b")
    legend_top(fig, [dot("stalled"), dot("played through", hollow=True)])
    fig.subplots_adjust(wspace=0.95)
    return fig
