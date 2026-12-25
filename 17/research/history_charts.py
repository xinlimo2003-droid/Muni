"""Render market history and statistical diagnostics from Step 1 tables."""
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.dates as mdates
from matplotlib.patches import Patch
from matplotlib.ticker import MaxNLocator, PercentFormatter, StrMethodFormatter
import numpy as np
import pandas as pd


INK, MUTED, GRID = "#162f44", "#456175", "#dce5eb"
EARLY, LATE = "#5277a0", "#007d70"
NEG = "#bd552a"
COLORS = (EARLY, LATE)
LABELS = ("Training period", "Holdout period")


def style(ax, axis="y"):
    ax.spines[:].set_visible(False)
    ax.set_axisbelow(True)
    ax.tick_params(length=0, pad=5, colors=MUTED)
    ax.grid(axis=axis, color=GRID, linewidth=.7)
    ax.tick_params(axis="both", labelsize=9)


def save(fig, out, stem):
    fig.savefig(out / f"{stem}.png", dpi=225, bbox_inches="tight", pad_inches=.08)
    plt.close(fig)


def market_panels(frame, title):
    fig, axes = plt.subplots(3, 1, figsize=(10, 6.6), sharex=True,
                            gridspec_kw={"height_ratios": [2.6, 1, 1]})
    fig.subplots_adjust(left=.085, right=.985, top=.86, bottom=.08, hspace=.55)
    fig.text(.085, .975, title, size=16, weight="bold", va="top", color=INK)
    fig.text(.985, .966, f"{frame.date.iloc[0]:%Y-%m-%d}  —  {frame.date.iloc[-1]:%Y-%m-%d}",
             ha="right", va="top", color=MUTED, size=10)
    for ax in axes:
        style(ax)
        ax.yaxis.set_major_locator(MaxNLocator(5 if ax is axes[0] else 3))
    axes[0].yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    return fig, axes


def overview(frame, out):
    fig, (price, drawdown, vol) = market_panels(frame, "标的价格与风险")
    dates = frame.date
    boundary = dates[frame.period == "late"].iloc[0]
    for ax in (price, drawdown, vol):
        ax.axvspan(boundary, dates.iloc[-1], color="#ecf6f5", zorder=-2)
        ax.axvline(boundary, color=LATE, ls="--", lw=.9)
    price.set_xlim(dates.iloc[0], dates.iloc[-1])
    price.set_title("日收盘价（美元 / 吨）", loc="left", pad=10)
    price.plot(dates, frame.close, color=EARLY, lw=.9, label="收盘价")
    price.plot(dates, frame.ma60, color=INK, lw=1.6, label="60 日均线")
    price.legend(loc="lower center", bbox_to_anchor=(.43, 1), ncol=2, fontsize=9)
    price.set_title(f"浅色区为样本外  ·  {boundary:%Y-%m-%d} 起", loc="right", color=LATE, pad=10)
    price.margins(y=.2)
    for i, label, y in [(frame.close.idxmax(), "最高", 10), (frame.close.idxmin(), "最低", -15)]:
        day, value = dates.loc[i], frame.close.loc[i]
        price.scatter(day, value, s=22, color=INK, zorder=4)
        # Keep price labels clear of the vertical holdout marker and plot edges.
        left, right = ((dates.iloc[0], boundary) if day < boundary else (boundary, dates.iloc[-1]))
        ha = "left" if day-left < right-day else "right"
        dx = 4 if ha == "left" else -4
        price.annotate(f"{label} {value:,.1f}  ·  {day:%Y-%m-%d}", (day, value),
                       xytext=(dx, y), textcoords="offset points", ha=ha, color=INK, size=9)

    drawdown.set_title("收盘价相对历史高点的回撤", loc="left", pad=7)
    drawdown.set_title(f"最大回撤  {abs(frame.drawdown.min()):.1%}", loc="right", color=NEG, pad=7)
    drawdown.fill_between(dates, frame.drawdown, 0, color=NEG, alpha=.19)
    drawdown.plot(dates, frame.drawdown, color=NEG, lw=.85)
    drawdown.set_ylim(top=0)
    vol.set_title("20 日滚动年化波动率", loc="left", pad=7)
    vol.set_title(f"期末  {frame.vol20.iloc[-1]:.1%}", loc="right", color=LATE, pad=7)
    vol.plot(dates, frame.vol20, color=LATE, lw=1)
    vol.set_ylim(bottom=0)
    for ax in (drawdown, vol):
        ax.yaxis.set_major_formatter(PercentFormatter(1, decimals=0))
    vol.xaxis.set_major_locator(mdates.AutoDateLocator(minticks=5, maxticks=9))
    vol.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m"))
    save(fig, out, "market_overview")


def recent(frame, out):
    d = frame.tail(60)
    fig, (price, volume, news) = market_panels(d, f"最近 {len(d)} 个交易日")
    x = np.arange(len(d))
    colors = np.where(d.close >= d.open, LATE, NEG)
    price.set_xlim(-.8, len(d)-.2)
    price.set_title("日 K 线（美元 / 吨）", loc="left", pad=10)
    price.vlines(x, d.low, d.high, color=colors, lw=1)
    price.bar(x, d.close-d.open, bottom=d.open, width=.62, color=colors)
    price.hlines(d.close, x-.31, x+.31, color=colors, lw=.8)
    ma, = price.plot(x, d.ma20, color=INK, lw=1.3, label="20 日均线")
    price.set_title(f"最新收盘  {d.close.iloc[-1]:,.1f}", loc="right", pad=10)
    volume.set_title("成交量（手）", loc="left", pad=7)
    volume.bar(x, d.volume_lots, width=.68, color=colors)
    price.legend(handles=[ma, Patch(color=LATE, label="上涨或持平"),
                          Patch(color=NEG, label="下跌")],
                 loc="lower center", bbox_to_anchor=(.54, 1), ncol=3, fontsize=9)
    news.set_title("按首次可交易日统计的新闻数（条）", loc="left", pad=7)
    news.bar(x, d.news_positive, width=.68, color=EARLY, label="正面新闻")
    news.bar(x, d.news_negative, bottom=d.news_positive, width=.68, color="#d7a24c",
             label="负面新闻")
    news.legend(ncol=2, loc="lower right", bbox_to_anchor=(1, 1), fontsize=9)
    ticks = np.unique(np.linspace(0, len(d)-1, min(len(d), 9), dtype=int))
    news.set_xticks(ticks, d.date.iloc[ticks].dt.strftime("%m-%d"))
    save(fig, out, "recent_market")


def comparisons(data, out):
    fig, ax = plt.subplots(figsize=(6.55, 2.4))
    style(ax, "x")
    ax.axvline(0, color=INK, linewidth=1)
    results = data["followup"].nsmallest(4, "p_holm_early") if len(data["followup"]) else data["followup"]
    if results.empty:
        ax.text(.5, .5, "No training signal passed the Holm test", transform=ax.transAxes,
                ha="center", va="center")
        ax.set_axis_off()
        save(fig, out, "news_gaps")
        return
    labels = [f"{r.weekday} / {r.window} / {r.category} {r.sentiment}" for r in results.itertuples()]
    for i, suffix in enumerate(["_early", ""]):
        x = results["diff_bp" + suffix]
        errors = [x - results["lo95_bp"+suffix], results["hi95_bp"+suffix] - x]
        ax.errorbar(x, np.arange(len(results))[::-1] + (.15 if not i else -.15), xerr=errors,
                    color=COLORS[i], marker="oD"[i], capsize=3, ms=5, ls="none",
                    label=LABELS[i], elinewidth=1.5)
    ax.set_yticks(range(len(labels)), labels[::-1], fontsize=8)
    ax.set_xlabel("Return difference (bp)")
    ax.legend(ncol=2, loc="lower center", bbox_to_anchor=(.5, 1.01))
    save(fig, out, "news_gaps")


def yearly(data, out):
    years = data["annual"]
    fig, ax = plt.subplots(figsize=(7.1, 1.55))
    style(ax)
    y = years.inventory_net_bp
    labels = [str(x) for x in years.year]
    labels[0] += "*"
    labels[-1] += "*"
    ax.bar(labels, y, color=[LATE if x > 0 else NEG for x in y], width=.54)
    ax.axhline(0, color=INK, lw=.7)
    ax.set_yticks([0, 10, 20, 30])
    for i, value in enumerate(y):
        ax.text(i, value + (1.3 if value > 0 else -1), f"{value:+.1f}", ha="center",
                va="bottom" if value > 0 else "top", fontsize=9, color=INK, weight="bold")
    ax.margins(y=.3)
    save(fig, out, "inventory_years")


def calendar_risk(data, out):
    c = data["calendar"]
    fig, (a, b) = plt.subplots(2, 1, figsize=(7.15, 3.55),
                              gridspec_kw={"height_ratios": [1.1, 1], "hspace": .47})
    style(a)
    for i, period in enumerate(("early", "late")):
        hourly = c[(c.period == period) & (c.weekday == "All")]
        a.plot(range(12), hourly.mean_abs_bp, marker="oD"[i], markersize=4, color=COLORS[i],
               linewidth=1.8, label=LABELS[i])
    a.set_xticks(range(12), labels=[f"{hour:02d}" for hour in range(8, 20)])
    a.set_yticks([20, 25, 30, 35, 40])
    a.set_xlim(-.5, 11.5)
    a.legend(loc="lower right", bbox_to_anchor=(1, 1.01), ncol=2, borderaxespad=0)
    a.set_title("Mean absolute move  /  bp", loc="left", pad=6)
    x = c[(c.period == "late") & (c.weekday != "All") & (c.interval != "day")]
    cells = x.pivot(index="weekday", columns="interval", values="mean_bp")
    cells = cells.loc[["Mon", "Tue", "Wed", "Thu", "Fri"]]
    b.imshow(cells, aspect="auto", cmap="BrBG", vmin=-10, vmax=10)
    b.set_yticks(range(5), cells.index)
    b.set_xticks(range(12), labels=[f"{hour:02d}" for hour in range(8, 20)])
    b.tick_params(length=0, colors=MUTED, pad=5, labelsize=9)
    b.spines[:].set_visible(False)
    b.set_title("Holdout period    /    Mean signed return by bar start, bp", loc="left", pad=6)
    for (i, j), val in np.ndenumerate(cells.to_numpy()):
        b.text(j, i, f"{val:+.1f}", fontsize=8.5, color="white" if abs(val) >= 5 else INK,
               ha="center", va="center")
    save(fig, out, "calendar_risk")


def trends(data, out):
    fig, axes = plt.subplots(1, 2, figsize=(7.25, 2.15), gridspec_kw={"wspace": .23})
    for ax, unit, label in zip(axes, ["bar", "day"], ["Next hour", "Next day"]):
        style(ax)
        ax.axhline(0, lw=1, color=INK)
        for i, period in enumerate(("early", "late")):
            sub = data["momentum"].query("unit == @unit and period == @period")
            errors = [sub.mean_bp - sub.lo95_bp, sub.hi95_bp - sub.mean_bp]
            ax.errorbar(np.arange(len(sub)) + (-.12 if not i else .12), sub.mean_bp,
                        yerr=errors, marker="oD"[i], ms=4, color=COLORS[i], ls="none",
                        elinewidth=1.3, capsize=2, label=LABELS[i])
            ax.set_xticks(range(len(sub)), sub.lookback)
        ax.set_title(label+"   /   bp", loc="left")
        ax.set_xlabel("Lookback in " + ("bars" if unit == "bar" else "days"), color=MUTED)
    axes[1].legend(loc="lower right", bbox_to_anchor=(1.03, 1.13), ncol=2)
    save(fig, out, "momentum")


def render(out):
    frame = pd.read_csv(out / "market_daily.csv", parse_dates=["date"])
    with plt.rc_context({"font.sans-serif": ["Noto Sans CJK SC", "Microsoft YaHei", "SimHei",
                                             "PingFang SC", "DejaVu Sans"],
                         "axes.titleweight": "bold", "axes.titlecolor": INK,
                         "axes.titlesize": 10, "legend.frameon": False, "text.color": INK}):
        overview(frame, out)
        recent(frame, out)
    data = {x: pd.read_csv(out / f"{x}.csv") for x in ["followup", "annual", "calendar", "momentum"]}
    with plt.rc_context({"font.family": "sans-serif", "font.sans-serif": ["Lato", "DejaVu Sans"],
                         "font.size": 9.5, "axes.titleweight": "bold", "axes.titlecolor": INK,
                         "axes.titlesize": 10, "legend.frameon": False, "text.color": INK}):
        for chart in (comparisons, yearly, calendar_risk, trends):
            chart(data, out)


if __name__ == "__main__":
    render(Path(__file__).resolve().parents[1] / "results/historical_analysis")
