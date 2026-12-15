"""Delay added at resume against stall length, stalled trials.

Points on the diagonal skipped no content: every frozen second became delay.
"""
from common import COL, MODE_HANDLES, MRK, ONE, RES_HANDLES, figure, legend_top, size


def plot(data):
    st = data.stalled
    fig, ax = figure(ONE, 2.4)
    lim = st.stall.max() * 1.05
    ax.plot([0, lim], [0, lim], color="0.3", lw=0.8)
    for (m, h), k in st.groupby(["mode", "h"]):
        ax.scatter(k.stall, k["add"], s=size(18), marker=MRK[h], color=COL[m], edgecolor="white", lw=0.3, zorder=3)
    ax.text(0.97, 0.1, f"largest skip {st.skip.max():.2f} s", transform=ax.transAxes, ha="right", color="0.3")
    ax.set(xlim=(0, lim), ylim=(0, lim), xlabel="Playback stall (s)", ylabel="Delay added at resume (s)")
    legend_top(fig, [h for pair in zip(MODE_HANDLES, RES_HANDLES) for h in pair], ncol=3)
    return fig
