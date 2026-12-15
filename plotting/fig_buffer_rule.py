"""The buffer-deficit rule: stall ~= max(0, effective outage - buffer) + overhead.

(a) Stall against buffer deficit for every outage trial, with the rule drawn
    as a line and the overhead as a band. Diamonds are the Auto and overseas
    trials. (b) Stall minus deficit per stalled trial, i.e. restart overhead by mode.
"""
import numpy as np
from matplotlib.patches import Patch

from common import (COL, MODE_HANDLES, MODES, MRK, RES_HANDLES, TWO, dot, figure, jitter,
                    legend_top, panel_label, size)


def plot(data):
    o, st, ovh = data.outages, data.stalled, data.overhead
    fig, (ax, bx) = figure(TWO, 2.4, ncols=2, gridspec_kw={"width_ratios": [1.6, 1]})

    x = np.linspace(-8, 21, 200)
    rule = np.clip(x, 0, None)
    ax.plot(x, rule, color="0.3", lw=0.9)
    ax.fill_between(x, rule, np.where(x > 0, x + ovh, 0), color="0.85", lw=0)
    for (m, h), k in o.groupby(["mode", "h"]):
        ax.scatter(k.deficit, k.stall, s=size(18), marker=MRK[h], color=COL[m], edgecolor="white", lw=0.3, zorder=3)
    ax.scatter(data.extra.deficit, data.extra.stall, s=size(20), marker="D", facecolor="none", edgecolor="0.2", zorder=3)
    ax.axvline(0, color="0.6", lw=0.5, ls=":")
    ax.text(-4, 4, "buffer outlasts\noutage, no stall", color="0.35", ha="center")
    ax.set(xlabel="Effective outage minus buffer at onset (s)", ylabel="Playback stall (s)")

    for i, m in enumerate(MODES):
        r = st[st["mode"] == m].pipe(lambda k: k.stall - k.deficit.clip(lower=0))
        bx.scatter(i + jitter(len(r), 0.12, i), r, s=size(13), color=COL[m], edgecolor="white", lw=0.3, zorder=3)
        bx.hlines(r.median(), i - .3, i + .3, color=COL[m], lw=1.4)
    bx.axhline(0, color="0.6", lw=0.5)
    bx.set(xticks=range(3), xticklabels=MODES, ylabel="Stall minus deficit (s)")

    panel_label(ax, "a")
    panel_label(bx, "b", -0.25)
    legend_top(fig, MODE_HANDLES + RES_HANDLES +
               [dot("Auto / overseas", "0.2", "D", hollow=True), Patch(color="0.85", label=f"deficit + {ovh:.1f} s")],
               ncol=5)
    fig.subplots_adjust(wspace=0.35)
    return fig
