"""Share of each trial's baseline window with latency below 5 s (Low and Ultra-low)."""
from common import COL, ONE, RES_HANDLES, figure, legend_top, strip

MODES_LL = ["Low", "Ultra-low"]


def plot(data):
    d = data.trials
    fig, ax = figure(ONE, 2.0)
    for i, m in enumerate(MODES_LL):
        strip(ax, d[d["mode"] == m], "below5", i, COL[m], seed=10 + 3 * i)
    ax.set(xticks=[0, 1], xticklabels=MODES_LL, xlim=(-0.5, 1.5), ylim=(-5, 105),
           ylabel="Baseline time below 5 s (%)")
    legend_top(fig, RES_HANDLES)
    return fig
