"""Timing, costs and regression checks for the supplied synthetic history."""
import numpy as np
import pandas as pd
import pytest

from research import historical_analysis as analysis


def test_costs_use_exit_notional():
    assert analysis.net(0, 1) == -5
    assert analysis.net(100, 1) == pytest.approx(94.975)
    assert analysis.net(100, -1) == pytest.approx(-105.025)
    assert analysis.net(-500, 0) == 0


def test_news_cutoffs_and_duplicates():
    days = pd.bdate_range("2026-01-02", periods=2)
    n = pd.DataFrame({
        "window": ["after_close", "after_close", "intraday", "intraday"],
        "day": [days[1], days[1], days[0], days[1]],
        "tradable_from_bar": pd.to_datetime(["2026-01-05 08:00", "2026-01-05 08:00",
                                            "2026-01-02 14:00", "2026-01-05 15:00"]),
        "category": "MACRO", "sentiment": "negative",
    })
    flags = analysis.presence(n, days)
    assert flags["after_close", "MACRO", "negative"].tolist() == [False, True]
    assert flags["intraday", "MACRO", "negative"].tolist() == [True, False]


def test_event_horizon_starts_at_tradable_open_and_stays_inside_sample():
    idx = pd.date_range("2026-01-02 08:00", periods=4, freq="h")
    h = pd.DataFrame({"open": [100, 110, 121, 119], "close": [110, 121, 119, 130]}, index=idx)
    n = pd.DataFrame({"tradable_from_bar": [idx[1], idx[1], idx[3]], "signed": [0.7, -0.5, -0.4],
                      "category": "MACRO", "window": "intraday"})
    events = [row for row in analysis.news_events(h, n, idx.normalize().unique())
              if row["group"] == "all"]
    assert [r["n"] for r in events] == [2, 1, 0]
    assert events[0]["mean_bp"] == pytest.approx(5000 * (121/110 - 130/119))
    assert events[1]["mean_bp"] == pytest.approx(10000 * (130/110 - 1))


def test_holm_counts_sparse_comparisons_and_separates_periods():
    frame = pd.DataFrame({"period": ["early", "early", "early", "late"],
                          "p": [0.01, np.nan, 0.02, 0.01]})
    corrected = analysis.adjust(frame)
    np.testing.assert_allclose(corrected.p_holm, [0.03, np.nan, 0.04, 0.01])


def test_risk_uses_prior_days_and_frozen_thresholds():
    idx = pd.bdate_range(end=analysis.SPLIT + pd.Timedelta(days=4), periods=60)
    h = pd.DataFrame({"open": 100., "close": np.linspace(100.1, 101, len(idx))}, index=idx)
    original, bounds = analysis.risk_series(h)
    h.loc[idx >= analysis.SPLIT, "close"] = 150.
    changed, later_bounds = analysis.risk_series(h)
    first_late = idx[idx >= analysis.SPLIT][0]
    assert bounds == later_bounds
    assert original.loc[first_late, "prior_20d_bp"] == changed.loc[first_late, "prior_20d_bp"]
    assert changed.prior_20d_bp.isna().sum() == 20


def test_momentum_uses_preceding_return():
    idx = pd.bdate_range("2025-01-01", periods=3)
    bars = pd.DataFrame({"open": [100., 110., 99.], "close": [110., 99., 108.9]}, index=idx)
    first = next(analysis.momentum(bars, bars, bars.open, bars.open))
    assert first["n"] == 2
    assert first["mean_bp"] == pytest.approx(-1000)
    assert first["reversal_net_bp"] == pytest.approx(995)


def test_market_chart_data_uses_trailing_windows_and_tradable_days():
    days = pd.bdate_range("2026-01-02", periods=61)
    closes = np.r_[np.arange(100., 160.), 140.]
    daily = pd.DataFrame(dict(open=np.r_[100., closes[:-1]], high=160., low=99.,
                              close=closes, volume_lots=100), index=days)
    news = pd.DataFrame(dict(day=[days[1], days[1], days[-1]],
                             sentiment=["positive", "positive", "negative"]))
    frame = analysis.market_daily(daily, news, days[40])
    assert frame.date.tolist() == list(days)
    assert frame.period.tolist() == ["early"] * 40 + ["late"] * 21
    assert frame.news_positive.iloc[:2].tolist() == [0, 2]
    assert frame.news_negative.sum() == frame.news_negative.iloc[-1] == 1
    assert frame.ma60.isna().sum() == 59
    assert frame.ma60.iloc[59] == pytest.approx(closes[:60].mean())
    assert frame.ma20.iloc[-1] == pytest.approx(closes[-20:].mean())
    assert frame.drawdown.iloc[-1] == pytest.approx(140/159-1)
    assert frame.vol20.isna().sum() == 19
    assert frame.vol20.iloc[-1] == pytest.approx(daily.close.pct_change().tail(20).std()*np.sqrt(252))


@pytest.mark.skipif(not (analysis.SOURCE / "news.csv").exists(), reason="Private practice CSVs absent")
def test_download_and_split(tmp_path):
    tables = analysis.study()
    audit = tables["audit"].iloc[0]
    assert (audit.days, audit.bars, audit.headlines, audit.matched) == (1566, 18792, 23200, 23198)
    market = tables["market_daily"]
    assert len(market) == audit.days
    assert market.news_positive.sum() + market.news_negative.sum() == audit.matched
    analysis.save_study(tables, tmp_path)
    for chart in ("market_overview", "recent_market"):
        assert (tmp_path / f"{chart}.png").read_bytes().startswith(b"\x89PNG")
    periods = tables["periods"].set_index("period")
    assert periods.loc["early", "end"] < periods.loc["late", "start"]
    for col in ["days", "bars", "headlines"]:
        assert periods.loc["early", col] + periods.loc["late", col] == periods.loc["full", col]
    assert tables["news_presence"].groupby("period").size().eq(324).all()
    assert tables["calendar"].groupby("period").size().eq(77).all()
    followup = tables["followup"].set_index("category").loc["INVENTORIES"]
    assert (followup.n_present, followup.n_absent) == (332, 190)
    assert followup.diff_bp == pytest.approx(35.5917, abs=1e-4)
    assert followup.p_holm_followup < .05 < followup.p_holm
    controlled = tables["inventory_controls"].set_index("period")
    assert controlled.loc["late", "adjusted_gap_bp"] == pytest.approx(38.5069, abs=1e-4)
    inv = tables["diagnostics"].query("case == 'inventory' and entry_hour == 8 and fee_bp == 2.5")
    net = inv.set_index("period").loc["late", "mean_bp"]
    assert net == pytest.approx(12.01728, abs=1e-5)
    assert (tables["volatility_tests"].p_holm < .05).all()
