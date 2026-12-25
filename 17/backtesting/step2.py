"""Step 2 初赛历史回测。在项目根目录运行 python -m backtesting.step2。"""
import argparse
from dataclasses import asdict, dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np
import pandas as pd

if not __package__:  # 支持 VSCodium 直接运行当前文件
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from backtesting.muniquant_backtest import Bar, replay_qualifier
from research.historical_analysis import FEE, ROOT, SOURCE, SPLIT, bps, load_history

OUTPUT = ROOT / "results/step2"
DAY, MATCH = 12, 170
LOOKBACKS = {
    "inventory": (0,), "inventory_long": (0,), "inventory_short": (0,),
    "inventory_vol": (0,), "reversal": (5, 10, 20),
    "blend": (5, 10, 20), "confirm": (5, 10, 20), "blend_vol": (5, 10, 20),
    "momentum": (6, 12, 24),
}


@dataclass(frozen=True)
class Rule:
    family: str
    lookback: int = 0  # 动量按小时，其余按交易日
    hold: int = DAY
    fraction: float = .50

    @property
    def key(self):
        return f"{self.family}_{self.lookback}_{self.hold}h_{self.fraction:.0%}"


def grid():
    return [Rule(name, w, hold, size) for name, windows in LOOKBACKS.items()
            for w in windows for hold in (3, 6, 9, 12) for size in (.30, .50)]


def indicators(hourly, daily, news):
    """08:00 决策。只用已结束的 bar 和此时已可交易的盘前新闻。"""
    pre = news[(news.window == "pre_open") & (news.tradable_from_bar.dt.hour == 8)]
    negative = pre[(pre.category == "INVENTORIES") & (pre.sentiment == "negative")]
    data = pd.DataFrame(index=daily.index)
    # 整批盘前新闻为空时不因缺报而做空。
    data["inventory"] = np.where(daily.index.isin(pre.day),
                                 np.where(daily.index.isin(negative.day), 1., -1.), 0.)
    rv = np.sqrt(bps(hourly).pow(2).groupby(hourly.index.normalize()).sum())
    # 120 bp 为固定参考值，不读取整段样本分位数。
    data["scale"] = (120 / rv.shift(1).rolling(20).mean()).clip(.6, 1.4)
    for w in LOOKBACKS["reversal"]:
        data[f"rev{w}"] = -np.sign(daily.open.diff(w))
    for w in LOOKBACKS["momentum"]:
        change = hourly.open.pct_change(w).iloc[::DAY].to_numpy()
        data[f"mom{w}"] = np.where(abs(change) >= .001, np.sign(change), 0.)
    return data.fillna(0.)


def target_path(features, rule, delay=0):
    """每天只做一次方向判断。延迟测试保留原定离场时间。"""
    if not 0 <= delay < rule.hold <= DAY:
        raise ValueError("持有时间或入场延迟无效")
    inv = features.inventory.to_numpy()
    name = rule.family
    if name == "inventory_long":
        signal = np.maximum(inv, 0)
    elif name == "inventory_short":
        signal = np.minimum(inv, 0)
    elif name in ("inventory", "inventory_vol"):
        signal = inv
    elif name == "momentum":
        signal = features[f"mom{rule.lookback}"].to_numpy()
    else:
        rev = features[f"rev{rule.lookback}"].to_numpy()
        if name == "reversal":
            signal = rev
        elif name == "confirm":
            signal = inv * (inv == rev)
        elif name in ("blend", "blend_vol"):
            signal = np.where(inv == 0, 0, .75 * inv + .25 * rev)
        else:
            raise ValueError(f"未知策略 {name}")
    if name.endswith("_vol"):
        signal = signal * features.scale.to_numpy()
    targets = np.zeros((len(features), DAY))
    targets[:, delay:rule.hold] = rule.fraction * signal[:, None]
    return targets.ravel().tolist()


def windows(start, stop):
    """从区间末端往前排完整比赛，零头留在区间开头。"""
    first = start + (stop-start) % MATCH
    return [(s, s+MATCH) for s in range(first, stop, MATCH)]


def ranking(matches):
    """所有训练场都满 8 笔后，按夏普下四分位、中位数、最差回撤排序。"""
    summary = matches.groupby("rule").agg(
        family=("family", "first"), lookback=("lookback", "first"), hold=("hold", "first"),
        fraction=("fraction", "first"), matches=("sharpe", "size"), min_trades=("trades", "min"),
        positive=("sharpe", lambda x: (x > 0).sum()), q25=("capped_sr", lambda x: x.quantile(.25)),
        median=("capped_sr", "median"), worst=("capped_sr", "min"),
        max_dd=("max_drawdown", "max"), mean_return=("net_return", "mean")).reset_index()
    summary["eligible"] = summary.min_trades >= 8
    return summary.sort_values(["eligible", "q25", "median", "max_dd", "rule"],
                               ascending=[False, False, False, True, True], ignore_index=True)


def select(train_rows):
    """仅接收训练赛。按时间扩展窗口回看选参效果，再锁定每个策略族的参数。"""
    folds = []
    for k in range(3, int(train_rows.match.max())):
        chosen = ranking(train_rows[train_rows.match <= k]).iloc[0].rule
        check = train_rows[(train_rows.rule == chosen) & (train_rows.match == k+1)]
        folds.append(check.assign(trained_matches=k))
    ranks = ranking(train_rows)
    if not ranks.eligible.any():
        raise ValueError("没有策略在所有训练场都完成至少 8 笔交易")
    finalists = ranks.drop_duplicates("family").rule.tolist()
    return ranks, finalists, pd.concat(folds, ignore_index=True)


def sharpe_interval(returns, draws=3000):
    """按连续 10 个交易日循环抽样，保留日内收益顺序和空仓小时。"""
    x = np.asarray(returns).reshape(-1, DAY)
    rng = np.random.default_rng(2026)
    start = rng.integers(len(x), size=(draws, (len(x)+9)//10))
    ix = (start[:, :, None] + np.arange(10)).reshape(draws, -1)[:, :len(x)] % len(x)
    count = x.size
    total = x.sum(axis=1)[ix].sum(axis=1)
    squares = (x*x).sum(axis=1)[ix].sum(axis=1)
    sd = np.sqrt(np.maximum(0, squares - total**2/count) / (count-1))
    sr = np.divide(total/count, sd, out=np.zeros_like(total), where=sd > 0) * np.sqrt(252*DAY)
    return np.quantile(sr, [.025, .975])


def run(source=SOURCE, out=OUTPUT, split=SPLIT, *, choice=None):
    hourly, daily, news, _ = load_history(source)
    features = indicators(hourly, daily, news)
    bars = [Bar(t, c) for t, c in hourly.close.items()]
    cut, end = daily.index.searchsorted(split), len(daily)
    train_dates, test_dates = windows(0, cut), windows(cut, end)
    if len(train_dates) < 4 or train_dates[0][0] < 20 or len(test_dates) < 3:
        raise ValueError("历史数据不足，需预热至少 20 天、4 个训练窗口和 3 个检验窗口，每个窗口 170 天")
    rules = {rule.key: rule for rule in grid()}
    if choice is not None and choice not in rules:
        raise ValueError("手动选择的策略不在本场回测列表内")

    @lru_cache(maxsize=4)
    def targets(rule, delay):
        return target_path(features, rule, delay)

    def simulate(rule, start, stop, fee=FEE, delay=0, record=False, flatten_daily=False):
        result, trace = replay_qualifier(bars, targets(rule, delay), start*DAY, stop*DAY,
                                         fee, record=record, flatten_daily=flatten_daily)
        row = dict(rule=rule.key, **asdict(rule), start=features.index[start].date(),
                   end=features.index[stop-1].date(), days=stop-start, bps=fee,
                   delay=delay, **result)
        return row, trace

    # 先完成训练及选参。后续只评估锁定的九个策略和固定基准，不重新排序。
    training = pd.DataFrame([dict(match=i, **simulate(rule, a, b)[0])
                             for rule in rules.values()
                             for i, (a, b) in enumerate(train_dates, 1)])
    ranks, finalists, walk = select(training)
    fixed = [Rule("inventory"), Rule("reversal", 20), Rule("inventory_vol"),
             Rule("blend", 20), Rule("momentum", 12)]
    locked = list(dict.fromkeys(finalists + [r.key for r in fixed]))
    if choice and choice not in locked:
        locked.append(choice)
    out.mkdir(parents=True, exist_ok=True)
    ranks["selected"] = ranks.rule.isin(finalists)
    full, matches, rolling, stress = [], [], [], []
    paths = []
    starts = sorted(set(range(cut, end-MATCH+1, 10)) | {end-MATCH})
    for key in locked:
        rule = rules[key]
        result, trace = simulate(rule, cut, end, record=True)
        lo, hi = sharpe_interval([r["net_return"] for r in trace])
        result.update(training_winner=key == finalists[0], family_winner=key in finalists,
                      sr_lo95=lo, sr_hi95=hi)
        full.append(result)
        paths.append(pd.DataFrame(trace).assign(rule=key))
        for i, (a, b) in enumerate(test_dates, 1):
            row, path = simulate(rule, a, b, record=key in (finalists[0], choice))
            matches.append(dict(match=i, **row))
            if path:
                prefix = "winner" if key == finalists[0] else "chosen"
                pd.DataFrame(path).to_csv(out / f"{prefix}_match_{i}.csv", index=False)
        for a in starts:
            rolling.append(simulate(rule, a, a+MATCH)[0])
        for scenario, fee, delay in [("free", 0, 0), ("base", FEE, 0),
                                     ("double", 2*FEE, 0), ("delay", FEE, 1),
                                     ("daily_flat", FEE, 0)]:
            row, _ = simulate(rule, cut, end, fee, delay, flatten_daily=scenario == "daily_flat")
            stress.append(dict(scenario=scenario, **row))
    all_tests = pd.DataFrame(full)
    contests = pd.DataFrame(matches)
    moving = pd.DataFrame(rolling)
    costs = pd.DataFrame(stress)
    stability = contests.groupby("rule", sort=False).agg(
        min_trades=("trades", "min"), wins_170=("net_return", lambda r: (r > 0).sum()),
        min_sr=("sharpe", "min"), median_sr=("sharpe", "median"), max_dd=("max_drawdown", "max"))
    stability["rolling_q25"] = moving.groupby("rule").sharpe.quantile(.25)
    stability["rolling_positive"] = moving.groupby("rule").net_return.apply(lambda r: (r > 0).mean())
    stability["double_cost_sr"] = costs[costs.bps == 2*FEE].set_index("rule").sharpe
    stability["delayed_sr"] = costs[costs.delay == 1].set_index("rule").sharpe
    stability["pass_check"] = ((stability.min_trades >= 8) & (stability.min_sr > 0) &
                               (stability.wins_170 == len(test_dates)) & (stability.rolling_q25 > 0)
                               & (stability.double_cost_sr > 0) & (stability.delayed_sr > 0))
    tables = dict(training=training, ranking=ranks, walk_forward=walk, oos=all_tests,
                  matches=contests, rolling=moving, stress=costs, stability=stability.reset_index())
    for name, frame in tables.items():
        frame.to_csv(out / f"{name}.csv", index=False, float_format="%.10g")
    pd.concat(paths).to_csv(out / "hourly.csv", index=False, float_format="%.12g")
    print(f"训练 {len(ranks)} 组，训练首选 {finalists[0]}。样本外结果按训练顺序排列。")
    print(all_tests[["rule", "sharpe", "net_return", "cost", "max_drawdown", "trades",
                     "hit_rate", "sr_lo95", "sr_hi95"]].round(4).to_string(index=False))
    print(stability.round(3).to_string())
    print(f"结果目录 {out}")
    return tables


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--source", type=Path, default=SOURCE)
    cli.add_argument("--out", type=Path, default=OUTPUT)
    args = cli.parse_args()
    run(args.source, args.out)
