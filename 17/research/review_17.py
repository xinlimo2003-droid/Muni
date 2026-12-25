"""复算第 17 场。项目根目录运行 python -m research.review_17。只读原始日志。"""
from pathlib import Path
import numpy as np
import pandas as pd

from backtesting.muniquant_backtest import Bar, LOT_TONNES, replay_qualifier, sharpe

ROOT = Path(__file__).resolve().parents[1]
RUN = "20261225-123513-373048"
OUT = ROOT / "results/17/live_trading" / RUN
FEE = .00025


def read_run():
    log = ROOT / "logs/17" / RUN
    def load(name):
        return pd.read_csv(log / f"{name}.csv")
    ticks, signals, orders, equity = map(load, ["market_ticks", "signals", "orders", "equity"])
    assert ticks.step.tolist() == signals.step.tolist() == list(range(2040))
    assert not ticks.recovered.any() and signals.target.isna().sum() == 1
    assert orders.status.tolist() == ["request", "response"] * 65
    for field in ("step", "side", "requested"):
        assert orders[field].tolist()[::2] == orders[field].tolist()[1::2]
    fills = orders[orders.status == "response"].copy()
    assert (fills.requested == fills.filled).all()
    fills["delta"] = fills.filled.astype(int) * np.where(fills.side == "sell", -1, 1)
    ticks["target"] = signals.target.fillna(0.)
    ticks["bar"] = pd.to_datetime(ticks.bar)
    assert ticks.bar.is_monotonic_increasing and ticks.bar.is_unique
    return ticks, fills, equity.dropna(subset=["step"])


def reconstruct(ticks, fills, equity):
    # 1067 的第二张卖单与下一根行情交错。按次小时成交解释前后两次权益；
    # 日志无成交价，此时间分配为推断。两笔每吨成本均取 0.65 美元。
    t = ticks[["step", "bar", "mid", "target"]].copy()
    effective = fills.step.copy()
    split = (fills.step == 1067) & (fills.delta == -3)
    assert split.sum() == 1
    effective.loc[split] += 1
    t["change"] = fills.delta.groupby(effective).sum().reindex(t.index, fill_value=0)
    t.loc[2039, "change"] = -t.change.sum()  # 假定末根由平台平仓
    t["after"] = t.change.cumsum()
    t["held"] = t.after.shift(fill_value=0)
    first = equity.groupby("step").team_equity.first()
    last = equity.groupby("step").team_equity.last()
    t["cost"] = (first-last).reindex(t.index, fill_value=0.)
    t.loc[1067:1068, "cost"] = t.change.loc[1067:1068].abs() * LOT_TONNES * .65
    t.loc[2039, "cost"] = abs(t.held.iloc[-1]) * LOT_TONNES * t.mid.iloc[-1] * FEE
    assert (t.cost >= 0).all() and (t.cost.gt(0) == t.change.ne(0)).all()
    t["gross"] = t.held * LOT_TONNES * t.mid.diff().fillna(0)
    t["net"] = t.gross - t.cost
    t["equity"] = first.iloc[0] + t.net.cumsum()
    # 每个交易日末的最后一次查询，1067 读取已跨至 1068，2039 是结束后查询。
    samples = equity[equity.step != 2039].copy()
    samples.loc[(samples.step == 1067) & (samples.bot_lots < 0), "step"] = 1068
    np.testing.assert_allclose(t.equity.at[1067] + t.cost.at[1067], first.at[1067])
    closing = samples.groupby("step").last().drop(1067)
    np.testing.assert_allclose(t.equity.loc[closing.index], closing.team_equity, atol=.001, rtol=0)
    np.testing.assert_equal(t.after.loc[closing.index].to_numpy(), closing.bot_lots.to_numpy())
    t["hour_return"] = t.net / (t.equity - t.net)
    t["drawdown"] = 1 - t.equity / t.equity.cummax().clip(lower=first.iloc[0])
    t["day"] = t.step // 12 + 1
    return t


def trades(t):
    # 按持仓方向划分完整交易。换向时按实际平仓和开仓手数分摊成本。
    out = []
    for row in t.itertuples():
        closed = min(abs(row.held), abs(row.change)) if row.held*row.change < 0 else 0
        exit_cost = row.cost * closed / abs(row.change) if row.change else 0
        if row.held:
            trade["gross"] += row.gross
            trade["cost"] += exit_cost
            if row.held * row.after <= 0:
                trade.update(end=row.bar, hours=row.step-trade["start_step"],
                             net=trade["gross"]-trade["cost"])
                out.append(trade)
        if row.after:
            if row.after * row.held <= 0:
                trade = dict(start=row.bar, start_step=row.step, side="long" if row.after>0 else "short",
                             gross=0., cost=0.)
            trade["cost"] += row.cost - exit_cost
    result = pd.DataFrame(out)
    np.testing.assert_allclose(result.net.sum(), t.net.sum())
    return result


def compare(t):
    seed = pd.read_csv(ROOT / "data/17/muniquant_qualifier_history/prices_daily.csv").close
    history = pd.concat([seed.tail(21), t.mid.iloc[11::12]], ignore_index=True)
    bars = [Bar(r.bar, r.mid) for r in t.itertuples()]
    stats = []
    for window, fraction in [(20,.30), (10,.30), (20,.50)]:
        daily = -np.sign(history.diff(window).iloc[20:-1]) * fraction
        targets = np.repeat(daily.to_numpy(), 12)
        if (window, fraction) == (20,.30):
            np.testing.assert_allclose(targets[1:], t.target.iloc[:-1])
        result, trace = replay_qualifier(bars, targets, 0, len(bars), record=True)
        stats.append(dict(days=window, fraction=fraction, **result))
        if (window, fraction) == (20,.30):
            t["model_after"] = [r["lots_next"] for r in trace]
            t["model_equity"] = [r["equity"] for r in trace]
    return pd.DataFrame(stats)


def main():
    t = reconstruct(*read_run())
    deals = trades(t)
    sims = compare(t)
    print("gross, cost, net, sharpe, mdd", t.gross.sum(), t.cost.sum(), t.net.sum(),
          sharpe(t.hour_return.tolist()), t.drawdown.max())
    print(deals.groupby("side").net.agg(["count", "sum", lambda x:(x>0).sum()]))
    print(deals.sort_values("net").iloc[[0,1,-3,-2,-1]])
    print(t.groupby(t.bar.dt.strftime("%Y-%m")).net.sum())
    print(t[t.after != t.model_after].head(), (t.after!=t.model_after).sum())
    print(sims[["days","fraction","net_return","sharpe","max_drawdown","trades","wins","cost"]].to_string(index=False))
    end = t.drawdown.idxmax()
    peak = t.equity.loc[:end].idxmax()
    print("peak/trough",t.loc[[peak,end],["bar","equity"]])
    for name, table in zip(["hourly_reconstruction","completed_trades","same_market"], (t, deals, sims)):
        table.to_csv(OUT / (name+".csv"), index=False, float_format="%.10g")


if __name__ == "__main__":
    main()
