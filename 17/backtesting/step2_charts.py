"""从 Step 2 的汇总和逐小时结果生成中文报告插图。"""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.ticker import PercentFormatter


OUT = Path(__file__).resolve().parents[1] / "results/step2"
NAVY, TEAL, BLUE, ORANGE = "#172f46", "#00796c", "#4d72a1", "#bd552a"
KEYS = ["blend_5_12h_50%", "blend_20_12h_50%", "inventory_vol_0_12h_50%"]
NAMES = ["库存 + 5 日反转", "库存 + 20 日反转", "库存 + 波动率调仓"]
COLORS = [TEAL, BLUE, ORANGE]


def style(ax):
    ax.spines[:].set_visible(False)
    ax.set_axisbelow(True)
    ax.grid(axis="y", color="#dce5eb", lw=.65)
    ax.tick_params(length=0, labelsize=8, pad=5, colors="#456175")
    ax.margins(x=.01)


def save(fig, folder, name):
    fig.savefig(folder / f"{name}.png", dpi=210, bbox_inches="tight", pad_inches=.08)
    plt.close(fig)


def charts(folder=OUT, choice=None):
    hourly = pd.read_csv(folder / "hourly.csv", parse_dates=["bar"])
    moving = pd.read_csv(folder / "rolling.csv", parse_dates=["start"])
    ranking = pd.read_csv(folder / "ranking.csv")
    keys = list(hourly.rule.unique()[:3])
    if choice:
        keys = [choice] + [k for k in keys if k != choice][:2]
    labels = dict(zip(KEYS, NAMES))
    labels.update({"reversal_20_12h_30%": "20 日反转 30%", "reversal_10_12h_30%": "10 日反转 30%",
                   "inventory_long_0_6h_30%": "库存仅做多 30%"})
    names = [labels.get(k, k) for k in keys]
    fig, (a, b) = plt.subplots(2, 1, figsize=(7.1, 3.08), sharex=True,
                               gridspec_kw={"height_ratios": [2, 1], "hspace": .25})
    for ax in (a, b):
        style(ax)
        ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    for key, name, color in zip(keys, names, COLORS):
        path = hourly[hourly.rule == key]
        a.plot(path.bar, path.equity / 1e6 - 1, label=name, color=color, lw=1.05)
    focal = hourly[hourly.rule == keys[0]]
    b.fill_between(focal.bar, -focal.drawdown, color=TEAL, alpha=.85)
    a.legend(loc="lower center", bbox_to_anchor=(.5, 1.01), ncol=3, frameon=False, fontsize=9)
    b.set_title("本场所选策略的回撤" if choice else "训练首选的回撤", loc="left", fontsize=9, pad=3)
    b.xaxis.set_major_locator(mdates.MonthLocator(bymonth=[1, 4, 7, 10]))
    b.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))
    save(fig, folder, "equity")

    fig, ax = plt.subplots(figsize=(7.1, 2.2))
    style(ax)
    for key, label, color in zip(keys, names, COLORS):
        t = moving[moving.rule == key]
        ax.plot(t.start, t.sharpe, color=color, lw=1.3, label=label, marker="o", ms=2.5)
    ax.xaxis.set_major_locator(mdates.MonthLocator(interval=2))
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))
    ax.axhline(0, color=NAVY, lw=.7)
    ax.legend(loc="lower center", bbox_to_anchor=(.5, 1.01), ncol=3, frameon=False, fontsize=9)
    save(fig, folder, "rolling")

    fig, ax = plt.subplots(figsize=(7.1, 1.85))
    style(ax)
    horizons = [3, 6, 9, 12]
    for i, size in enumerate([.30, .50]):
        data = ranking[(ranking.family == "blend") & (ranking.lookback == 5) &
                       (ranking.fraction == size)].sort_values("hold")
        x = np.arange(len(horizons)) + (i-.5)*.32
        bars = ax.bar(x, data.q25, width=.30, color=[BLUE, TEAL][i], label=f"基础仓位 {size:.0%}")
        ax.bar_label(bars, fmt="%.2f", padding=2, fontsize=8.5)
    ax.set_xticks(range(len(horizons)), [f"{h} 小时" for h in horizons])
    ax.margins(y=.3)
    ax.axhline(0, color=NAVY, lw=.7)
    ax.legend(ncol=2, frameon=False, loc="upper left", fontsize=9)
    save(fig, folder, "holding")


def render(folder=OUT, choice=None):
    with plt.rc_context({"font.sans-serif": ["Noto Sans CJK SC", "Noto Sans CJK JP",
                                            "Microsoft YaHei", "SimHei", "DejaVu Sans"],
                         "text.color": NAVY, "axes.titlecolor": NAVY}):
        charts(folder, choice=choice)


if __name__ == "__main__":
    render()
