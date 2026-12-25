"""初赛离线回放、时间边界及训练集选参检查。"""
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import pytest

from backtesting import muniquant_backtest as engine
from backtesting import step2


def simulate(prices, wishes, **kwargs):
    day = datetime(2026, 1, 5, 8)
    bars = [engine.Bar(day + timedelta(days=i//12, hours=i%12), p) for i, p in enumerate(prices)]
    return engine.replay_qualifier(bars, wishes, 0, len(bars), record=True, **kwargs)


def test_snapshot_first_tick_forced_exit_and_costs():
    # 08:00 价格变化不能被开赛前的信号赚到。100万美元的 25% 仅够买 2 手。
    result, trace = simulate([4000, 4100], [.25, .25])
    assert [r["lots"] for r in trace] == [0, 2]
    assert [r["forced"] for r in trace] == [0, 1]
    assert result["trades"] == result["wins"] == 1
    assert result["factor"] == .125
    assert result["gross_pnl"] == 5000
    assert result["cost"] == pytest.approx((4000+4100)*50*.00025)
    assert result["equity"] == 1_000_000 + 5000 - result["cost"]
    assert result["sharpe"] == pytest.approx(np.sqrt(252*12/2))
    assert trace[0]["net_return"] == 0
    assert trace[-1]["lots_next"] == 0


def test_rates_partial_fill_and_one_completed_trade_per_direction():
    result, t = simulate([1000]*8, [0, .6, .6, -.6, -.6, -.6, 0, 0])
    assert [r["lots"] for r in t] == [0, 20, 20, -5, -5, -20, -10, 0]
    assert [r["client_orders"] for r in t] == [4, 0, 5, 0, 3, 2, 2, 0]
    assert result["peak_lots"] == 20
    assert result["trades"] == 2
    assert sum(r["trade_pnl"] or 0 for r in t) == pytest.approx(-result["cost"])


def test_reduced_position_and_cost_of_reopening():
    result, t = simulate([4000]*5, [0, -.5, -.25, -.25, 0])
    assert result["trades"] == 1
    assert result["cost"] == pytest.approx(250)
    assert t[-1]["net_return"] == 0
    base, _ = simulate([4000]*24, [.25]*24)
    flat, _ = simulate([4000]*24, [.25]*24, flatten_daily=True)
    assert base["trades"] == 1 and flat["trades"] == 2
    assert flat["cost"] == 2*base["cost"]


def test_no_trade_and_budget():
    r, _ = simulate([4000]*12, [.05]*12)
    assert r["trades"] == r["sharpe"] == r["cost"] == r["factor"] == 0
    assert engine.target_lots(.5, 1_000_000, 4000, .00025) == 4
    assert engine.target_lots(-.5, 1_000_000, 4000, .00025) == -5
    r, _ = simulate([4000, 4000], [0, -1.])
    assert r["peak_lots"] == 9  # 扣成本后的资金限制
    with pytest.raises(ValueError):
        simulate([4000]*2, [0, 1.1])


def test_blend_missing_news_and_hold():
    x = pd.DataFrame(dict(inventory=[1., -1., 0.], rev5=[1., 1., 1.]))
    path = step2.target_path(x, step2.Rule("blend", 5, 6), delay=1)
    assert path[:12] == [0] + [.5]*5 + [0]*6
    assert path[12:24] == [0] + [-.25]*5 + [0]*6
    assert path[24:] == [0]*12


def test_rolling_features_cannot_see_today_close_or_later_headlines():
    days = pd.bdate_range("2026-01-01", periods=30)
    hours = days.repeat(12) + pd.to_timedelta(np.tile(range(8, 20), 30), unit="h")
    h = pd.DataFrame(dict(open=np.arange(360)+2000., close=np.arange(360)+2001.), index=hours)
    d = h.groupby(days.repeat(12)).agg({"open": "first", "close": "last"})
    t = days[-1]
    news = pd.DataFrame(dict(window=["pre_open", "intraday"], sentiment=["positive", "negative"],
                             category="INVENTORIES", day=t, tradable_from_bar=[hours[-12], hours[-11]]))
    a = step2.indicators(h, d, news)
    assert a.inventory.iloc[-1] == -1 and a.inventory.iloc[-2] == 0
    h.loc[t:, "close"] = 100
    d.loc[t, "close"] = 100
    pd.testing.assert_frame_equal(a, step2.indicators(h, d, news))


@pytest.mark.skipif(not (step2.SOURCE / "news.csv").exists(), reason="本地练习数据缺失")
def test_end_to_end_and_independent_reconciliation(tmp_path):
    tables = step2.run(out=tmp_path)
    assert len(tables["training"]) == 152 * 6
    assert len(tables["walk_forward"]) == 3
    assert tables["training"].end.max() < tables["oos"].start.min()
    assert tables["matches"].hours.eq(2040).all()
    assert tables["matches"].groupby("rule").size().eq(3).all()
    winner = tables["oos"].query("training_winner").iloc[0]
    assert winner.rule == "blend_5_12h_50%"
    assert winner.sharpe == pytest.approx(1.45345, abs=.0001)
    # 用整手成交的现金流和收盘盯市独立还原每条权益曲线。
    paths = pd.read_csv(tmp_path / "hourly.csv")
    for rule, t in paths.groupby("rule"):
        row = tables["oos"].set_index("rule").loc[rule]
        assert t.lots.iloc[0] == t.lots_next.iloc[-1] == 0
        assert t.lots.abs().max() <= 20
        assert t.client_orders.rolling(2).sum().max() <= 5
        assert (t.net_return[t.lots == 0] == 0).all()
        delta = t.lots_next - t.lots
        cost = (delta.abs()*t.close*25*.00025).sum()
        assert row.cost == pytest.approx(cost)
        assert row.equity == pytest.approx(1e6 - (delta*t.close*25).sum() - cost)
        assert t.trade_pnl.sum() == pytest.approx(row.equity - 1e6)
        assert row.trades == t.trade_pnl.count()
        assert row.sharpe == pytest.approx(t.net_return.mean()/t.net_return.std()*np.sqrt(3024))
