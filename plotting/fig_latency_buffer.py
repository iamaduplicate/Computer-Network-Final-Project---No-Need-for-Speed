"""Baseline latency (a) and buffer ahead at the marker (b), every trial, by mode.

Shows that each latency mode is effectively a buffer setting. Reference lines
mark YouTube's 5 s Ultra-low target and the 16 s outage length.
"""
from common import COL, MODES, RED, RES_HANDLES, TWO, Line2D, figure, legend_top, panel_label, strip


def plot(data):
    d = data.trials
    fig, axes = figure(TWO, 2.1, ncols=2)
    for ax, col, label in zip(axes, ["base", "ebuf"], ["Baseline latency (s)", "Buffer ahead at marker (s)"]):
        for i, m in enumerate(MODES):
            strip(ax, d[d["mode"] == m], col, i, COL[m], seed=3 * i)
            ax.hlines(d[d["mode"] == m][col].median(), i - .36, i + .36, color=COL[m], lw=1.4)
        ax.set_xticks(range(3), MODES)
        ax.set_ylabel(label)
    for ax, y, text, c in [(axes[0], 5, "5 s", "0.5"), (axes[1], 16, "16 s outage", RED)]:
        ax.axhline(y, color=c, ls="--", lw=0.6, zorder=1)
        ax.annotate(text, (1, y), xycoords=("axes fraction", "data"), xytext=(3, 0),
                    textcoords="offset points", va="center", color=c)
    for ax, letter in zip(axes, "ab"):
        panel_label(ax, letter)
    legend_top(fig, RES_HANDLES + [Line2D([], [], color="0.3", lw=1.4, label="median per mode")])
    fig.subplots_adjust(wspace=0.35)
    return fig
