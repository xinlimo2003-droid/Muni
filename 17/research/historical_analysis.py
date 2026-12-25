"""Reproduce the offline Step 1 study with the supplied qualifier CSV files."""
import argparse
from itertools import product
from pathlib import Path

import numpy as np
import pandas as pd
from scipy import stats
from statsmodels.regression.linear_model import OLS
from statsmodels.stats.multitest import multipletests

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data/practice/muniquant_qualifier_history"
OUTPUT = ROOT / "results/historical_analysis"
SPLIT = pd.Timestamp("2024-12-15")
WEEK = ("Mon", "Tue", "Wed", "Thu", "Fri")
FEE = 2.5
BP = 10_000


def require(condition, message):
    if not condition:
        raise ValueError(message)


def load_history(source):
    h = pd.read_csv(source / "prices_hourly.csv", parse_dates=["timestamp", "bar_end"],
                    index_col="timestamp")
    d = pd.read_csv(source / "prices_daily.csv", parse_dates=["date"], index_col="date")
    n = pd.read_csv(source / "news.csv", parse_dates=["timestamp", "tradable_from_bar"])
    for frame, key in [(h, h.index), (d, d.index), (n, n.news_id)]:
        require(key.is_unique and not frame.isna().any().any(), "Duplicate key or missing field")
    require(d.index.equals(pd.bdate_range(d.index.min(), d.index.max())), "Incomplete daily grid")
    hours = pd.to_timedelta(np.tile(np.arange(8, 20), len(d)), unit="h")
    require(h.index.equals(d.index.repeat(12) + hours), "Hourly grid is incomplete or unordered")
    require((h.bar_end == h.index + pd.Timedelta(hours=1)).all(), "Unexpected bar duration")
    for frame, dates in [(h, h.index), (d, d.index), (n, pd.DatetimeIndex(n.timestamp))]:
        require((frame.weekday == np.asarray(WEEK)[dates.day_of_week]).all(), "Weekday mismatch")
    require((h.open.iloc[1:].values == h.close.iloc[:-1].values).all(), "Discontinuous bar prices")
    require(((h.low > 0) & (h.low <= h[["open", "close"]].min(axis=1)) &
             (h.high >= h[["open", "close"]].max(axis=1))).all(), "Invalid price range")
    daily = h.groupby(h.index.normalize()).agg(
        {"open": "first", "high": "max", "low": "min", "close": "last", "volume_lots": "sum"})
    require((daily == d[daily.columns]).all().all(), "Daily data disagree with hourly bars")
    require(n.sentiment.isin(["positive", "negative"]).all() and n.strength.between(0, 1).all(),
            "Invalid news sentiment or strength")
    window = np.select([n.timestamp.dt.hour < 8, n.timestamp.dt.hour >= 20],
                       ["pre_open", "after_close"], "intraday")
    require((n.window == window).all(), "Inconsistent news window")
    require((n.timestamp <= n.tradable_from_bar).all(), "Headline precedes its publication")
    matched = n.tradable_from_bar.isin(h.index)
    require((n.loc[~matched, "tradable_from_bar"] > h.index[-1]).all(),
            "Unmatched headline inside the price history")
    news = n.loc[matched].copy()
    news["day"] = news.tradable_from_bar.dt.normalize()
    news["signed"] = news.strength * np.where(news.sentiment == "positive", 1, -1)
    audit = dict(start=d.index[0].date(), end=d.index[-1].date(), days=len(d), bars=len(h),
                 headlines=len(n), matched=len(news), beyond_history=len(n)-len(news),
                 news_bars=news.tradable_from_bar.nunique(), daily_mismatches=0)
    return h, d, news, audit


def bps(data):
    return (data.close / data.open - 1) * BP


def net(gross, direction, fee=FEE):
    """Round trip, measured per unit of entry notional. Exit cost uses the exit price."""
    return gross * direction - fee * (2 + gross / BP) * abs(direction)


def hac_mean(series, days, lags=5):
    """Mean with a Bartlett HAC interval on daily sums of centered observations."""
    x = series.dropna()
    if x.empty:
        return dict(n=0, mean_bp=np.nan, sd_bp=np.nan, positive_rate=np.nan,
                    lo95_bp=np.nan, hi95_bp=np.nan, p=np.nan)
    mu = x.mean()
    scores = (x - mu).groupby(x.index.normalize()).sum().reindex(days, fill_value=0).to_numpy()
    var = scores @ scores
    for k in range(1, lags + 1):
        var += 2 * (1 - k / (lags + 1)) * (scores[k:] @ scores[:-k])
    se = np.sqrt(max(0, var)) / len(x)
    p = 2 * stats.norm.sf(abs(mu / se)) if se else np.nan
    return dict(n=len(x), mean_bp=mu, sd_bp=x.std(), positive_rate=(x > 0).mean(),
                lo95_bp=mu - 1.96 * se, hi95_bp=mu + 1.96 * se, p=p)


def adjust(frame):
    """Holm correction by table and period. Ineligible tests still count in family size."""
    frame["p_holm"] = np.nan
    for _, block in frame.groupby("period"):
        vals = multipletests(block.p.fillna(1).to_numpy(), method="holm")[1]
        frame.loc[block.index, "p_holm"] = np.where(block.p.isna(), np.nan, vals)
    return frame


def presence(n, days):
    # One flag per day and exact category/window/sentiment. The midday decision
    # may use only headlines already tradable by the 14:00 open.
    by_cutoff = n.tradable_from_bar.dt.hour <= np.where(n.window == "intraday", 14, 8)
    return (n[by_cutoff].groupby(["day", "window", "category", "sentiment"]).size()
            .unstack(["window", "category", "sentiment"]).reindex(days).fillna(0).gt(0))


def news_screen(h, d, flags, period, first_day):
    midday = h.open[h.index.hour == 14].to_numpy()
    returns = {8: bps(d), 14: (d.close / midday - 1) * BP}
    minimum = 10 if period == "late" else 15
    for (window, category, sentiment), weekday in product(flags.columns, ("All", *WEEK)):
        hour = 14 if window == "intraday" else 8
        y = returns[hour]
        if window == "after_close":  # No preceding evening in the download for day one.
            y = y[y.index != first_day]
        if weekday != "All":
            y = y[d.loc[y.index, "weekday"] == weekday]
        flag = flags.loc[y.index, (window, category, sentiment)]
        yes, no = y[flag], y[~flag]
        row = dict(window=window, category=category, sentiment=sentiment, weekday=weekday,
                   entry_hour=hour, n_present=len(yes), n_absent=len(no),
                   present_bp=yes.mean(), absent_bp=no.mean(), diff_bp=yes.mean()-no.mean(),
                   lo95_bp=np.nan, hi95_bp=np.nan, p=np.nan)
        if min(len(yes), len(no)) >= minimum:
            test = stats.ttest_ind(yes, no, equal_var=False)
            lo, hi = test.confidence_interval()
            row.update(p=test.pvalue, lo95_bp=lo, hi95_bp=hi)
        yield row


def news_events(h, n, days):
    # Each tradable bar contributes at most once to each grouping. A forward
    # window must end within this period, including for the last day of discovery.
    groups = [("all", "all", n)]
    for key in ["category", "window"]:
        groups.extend((key, label, group) for label, group in n.groupby(key))
    for horizon in [1, 3, 12]:
        fwd = (h.close.shift(1-horizon) / h.open - 1) * BP
        for key, label, group in groups:
            score = group.groupby("tradable_from_bar").signed.sum().round(10)
            sign = np.sign(score[score != 0])
            y = fwd.reindex(sign.index)
            yield dict(group=key, label=label, horizon_bars=horizon,
                       positive_bp=y[sign > 0].mean(), negative_bp=y[sign < 0].mean(),
                       net_bp=net(y, sign).mean(), **hac_mean(y * sign, days))


def calendar(h, d):
    for weekday, hour in product(("All", *WEEK), (None, *range(8, 20))):
        if hour is None and weekday == "All":
            continue
        frame = d if hour is None else h[h.index.hour == hour]
        if weekday != "All":
            frame = frame[frame.weekday == weekday]
        r = bps(frame)
        yield dict(weekday=weekday, interval="day" if hour is None else f"{hour:02d}:00",
                   mean_abs_bp=r.abs().mean(), **hac_mean(r, d.index))


def momentum(h, d, hourly_open, daily_open):
    for unit, frame, history, windows in [
            ("bar", h, hourly_open, (1, 3, 6, 12, 24, 60)),
            ("day", d, daily_open, (1, 2, 5, 10, 20))]:
        r = bps(frame)
        for w in windows:
            # The opening mark is the preceding close. No current close in the predictor.
            past = history.pct_change(w).reindex(frame.index)
            sign = np.sign(past.replace(0, np.nan))
            yield dict(unit=unit, lookback=w, correlation=past.corr(r),
                       trend_net_bp=net(r, sign).mean(), reversal_net_bp=net(r, -sign).mean(),
                       **hac_mean(r * sign, d.index))


def risk_series(h, split=SPLIT):
    # Realized movement is the root sum of squared hourly returns, in bp per day.
    rv = np.sqrt(bps(h).pow(2).groupby(h.index.normalize()).sum())
    trailing = rv.shift(1).rolling(20).mean()
    bounds = trailing[trailing.index < split].quantile([1/3, 2/3]).to_list()
    labels = pd.cut(trailing, [-np.inf, *bounds, np.inf], labels=["low", "middle", "high"])
    return pd.DataFrame(dict(realized_bp=rv, prior_20d_bp=trailing, regime=labels)), bounds


def risk_contrasts(h, risk):
    absolute = bps(h).abs()
    opening = pd.Series(absolute[h.index.hour == 8].values, index=risk.index)
    noon = pd.Series(absolute[h.index.hour == 12].values, index=risk.index)
    yield dict(contrast="abs_08_minus_12", **hac_mean(opening - noon, risk.index, lags=20))
    # Influence scores for the difference between two conditional means.
    rv = risk.realized_bp
    high, low = risk.regime == "high", risk.regime == "low"
    if high.any() and low.any():
        hi, lo = rv[high].mean(), rv[low].mean()
        scores = (rv-hi)*high/high.mean() - (rv-lo)*low/low.mean()
        row = hac_mean(scores + hi - lo, risk.index, lags=20)
        row.update(n=int(high.sum() + low.sum()), sd_bp=np.nan, positive_rate=np.nan)
        yield dict(contrast="realized_high_minus_low", **row)


def bootstrap(x, seed=2026, block=10, draws=10000):
    """Circular moving blocks preserve serial dependence within sampled blocks."""
    rng = np.random.default_rng(seed)
    x = np.asarray(x)
    starts = rng.integers(len(x), size=(draws, (len(x)+block-1)//block))
    ids = (starts[:, :, None] + np.arange(block)).reshape(draws, -1)[:, :len(x)]
    return np.quantile(x[ids % len(x)].mean(axis=1), [.025, .975])


# Follow-up diagnostics selected after inspecting the early history. No parameter fit.
CASES = {
    "inventory": ("pre_open", "INVENTORIES", "negative", "All", 1),
    "supply": ("after_close", "SUPPLY_DISRUPTION", "positive", "Thu", -1),
    "energy": ("pre_open", "ENERGY_COSTS", "positive", "Fri", 1),
    "energy_all": ("pre_open", "ENERGY_COSTS", "positive", "All", 1),
}


def diagnostics(h, d, flags):
    for case, (window, category, sentiment, weekday, side) in CASES.items():
        dates = d.index if weekday == "All" else d.index[d.weekday == weekday]
        seen = flags.loc[dates, (window, category, sentiment)]
        sign = side * (2 * seen.astype(int) - 1)
        for hour, fee in [(8, FEE), (9, FEE), (8, 2*FEE)]:
            entry = pd.Series(h.open[h.index.hour == hour].values, index=d.index)
            move = (d.close[dates] / entry[dates] - 1) * BP
            result = net(move, sign, fee)
            row = hac_mean(result, dates)
            if case == "inventory" and hour == 8 and fee == FEE:
                row["block_lo95_bp"], row["block_hi95_bp"] = bootstrap(result)
            yield dict(case=case, entry_hour=hour, fee_bp=fee, gross_bp=(move*sign).mean(),
                       **row)


def annual(d, flags):
    for year, frame in d.groupby(d.index.year):
        r = bps(frame)
        row = dict(year=year, days=len(r), daily_sd_bp=r.std(),
                   price_change_pct=100*(frame.close.iloc[-1]/frame.open.iloc[0]-1))
        for case, (window, category, sentiment, weekday, side) in CASES.items():
            idx = frame.index if weekday == "All" else frame.index[frame.weekday == weekday]
            sign = side * (2 * flags.loc[idx, (window, category, sentiment)].astype(int) - 1)
            row[case+"_n"] = len(idx)
            row[case+"_net_bp"] = net(r[idx], sign).mean()
        yield row


def inventory_controls(d, flags):
    """Check if the gap reflects the weekday or calendar-month composition of the groups."""
    seen = flags.loc[d.index, ("pre_open", "INVENTORIES", "negative")]
    x = pd.DataFrame(dict(intercept=1., present=seen.astype(float), weekday=d.weekday,
                          month=d.index.strftime("%Y-%m")))
    x = pd.get_dummies(x, columns=["weekday", "month"], drop_first=True, dtype=float)
    fit = OLS(bps(d), x).fit(cov_type="HAC", cov_kwds={"maxlags": 5})
    lo, hi = fit.conf_int().loc["present"]
    return dict(n=len(d), adjusted_gap_bp=fit.params["present"], lo95_bp=lo,
                hi95_bp=hi, p_pointwise=fit.pvalues["present"])


def market_daily(daily, news, split):
    """Descriptive series at each close. News is grouped by first tradable day."""
    data = daily[["open", "high", "low", "close", "volume_lots"]].copy()
    data["period"] = np.where(data.index < split, "early", "late")
    for window in (20, 60):
        data[f"ma{window}"] = data.close.rolling(window).mean()
    data["drawdown"] = data.close / data.close.cummax() - 1
    data["vol20"] = (data.close / data.open - 1).rolling(20).std() * np.sqrt(252)
    for sentiment in ("positive", "negative"):
        counts = news.loc[news.sentiment == sentiment].groupby("day").size()
        data[f"news_{sentiment}"] = counts.reindex(data.index, fill_value=0)
    return data.rename_axis("date").reset_index()


def study(source=SOURCE, split=SPLIT):
    hourly, daily, news, audit = load_history(source)
    flags = presence(news, daily.index)
    risk, bounds = risk_series(hourly, split)
    audit.update(low_cut_bp=bounds[0], high_cut_bp=bounds[1])
    tables = {"audit": pd.DataFrame([audit]), "annual": pd.DataFrame(annual(daily, flags))}
    tables["market_daily"] = market_daily(daily, news, split)
    sections = {}
    periods = {"early": daily.index < split, "late": daily.index >= split,
               "full": np.ones(len(daily), dtype=bool)}
    for period, mask in periods.items():
        d = daily.loc[mask]
        h = hourly[hourly.index.normalize().isin(d.index)]
        n = news[news.day.isin(d.index)]
        v = risk.loc[d.index]
        hr, dr = bps(h), bps(d)
        p = dict(start=d.index[0].date(), end=d.index[-1].date(), days=len(d), bars=len(h),
                 headlines=len(n), price_start=d.open.iloc[0], price_end=d.close.iloc[-1],
                 daily_mean_bp=dr.mean(), daily_sd_bp=dr.std(), hourly_sd_bp=hr.std(),
                 annual_vol_pct=dr.std()*np.sqrt(252)/100, hourly_abs_acf1=hr.abs().autocorr(),
                 hourly_abs_acf12=hr.abs().autocorr(12), daily_abs_acf1=dr.abs().autocorr(),
                 realized_acf1=v.realized_bp.autocorr())
        regimes = [dict(regime=label, days=len(group), realized_bp=group.realized_bp.mean(),
                        daily_sd_bp=dr[group.index].std(), daily_mean_bp=dr[group.index].mean())
                   for label, group in v.groupby("regime", observed=True)]
        for name, rows in [
                ("periods", [p]), ("volatility", regimes),
                ("inventory_controls", [inventory_controls(d, flags)]),
                ("volatility_tests", risk_contrasts(h, v)),
                ("news_presence", news_screen(h, d, flags, period, daily.index[0])),
                ("news_events", news_events(h, n, d.index)),
                ("calendar", calendar(h, d)),
                ("momentum", momentum(h, d, hourly.open, daily.open)),
                ("diagnostics", diagnostics(h, d, flags))]:
            sections.setdefault(name, []).extend(dict(period=period, **row) for row in rows)
    for name, rows in sections.items():
        frame = pd.DataFrame(rows)
        tables[name] = adjust(frame) if "p" in frame else frame
    # Show the narrower comparison as a sensitivity check only. Both samples have
    # been inspected, so this cannot convert the study into a prospective trial.
    screen = tables["news_presence"]
    keys = ["window", "category", "sentiment", "weekday"]
    selected = screen[(screen.period == "early") & (screen.p_holm < .05)]
    check = screen[screen.period == "late"].merge(selected, on=keys, suffixes=("", "_early"))
    if len(check):
        check["p_holm_followup"] = multipletests(check.p.fillna(1), method="holm")[1]
    tables["followup"] = check
    return tables


def save_study(tables, out):
    if __package__:
        from .history_charts import render
    else:
        from history_charts import render
    out.mkdir(parents=True, exist_ok=True)
    for name, table in tables.items():
        table.to_csv(out / f"{name}.csv", index=False, float_format="%.10g")
    render(out)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=SOURCE)
    parser.add_argument("--out", type=Path, default=OUTPUT)
    args = parser.parse_args()
    tables = study(args.source)
    save_study(tables, args.out)
    print(tables["periods"].to_string(index=False))
    print(f"Saved {len(tables)} tables to {args.out}")


if __name__ == "__main__":
    main()
