"""muniQuant 初赛单品种离线回测。只用 Python 3.9+ 标准库，不联网、不下单。

python muniquant_backtest.py --demo
python muniquant_backtest.py qualifier_history/prices_hourly.csv
python muniquant_backtest.py prices_hourly.csv --news news.csv --bps 5
python muniquant_backtest.py --self-test
项目根目录运行 python -m backtesting.step2 可执行整手、限频的初赛回测。

每行是按时间递增、已收盘的一小时，bar 表示该小时起点。无时间列时沿用文件顺序。
首次运行后请保留样本外结果，反复根据同一段结果调参会使其失去检验意义。
"""
import argparse
import csv
import math
import random
import statistics
from datetime import datetime, timedelta
from pathlib import Path
from typing import NamedTuple


# 1. 策略区。history[-1] 是刚收盘的价格，目标从下一根 K 线开始生效。
# 返回 [-1,1] 内的目标仓位。0 平仓，None 或重复的目标表示维持已有手数。
def momentum(history, next_bar, headlines, window):
    if len(history) <= window:
        return 0.0
    change = history[-1] / history[-1-window] - 1
    if abs(change) < 0.001:  # 信号弱于 0.1% 时空仓，示例阈值
        return 0.0
    return 0.5 if change > 0 else -0.5


def reversal(history, next_bar, headlines, window):
    return -momentum(history, next_bar, headlines, window)


def news_signal(history, next_bar, headlines, window):
    # 仅使用 tradable_from_bar 与下根 K 线相同的新闻。无信号则平仓。
    value = sum({"positive": 1, "negative": -1}.get(n["sentiment"].lower(), 0)
                * float(n.get("strength") or 1) for n in headlines)
    return 0.5 if value > 0 else -0.5 if value < 0 else 0.0


def candidates(with_news):
    rules = [(f"{fn.__name__}_{w}h", fn, w)
             for fn in (momentum, reversal) for w in (3, 6, 12, 24)]
    if with_news:
        rules.append(("news_1h", news_signal, 1))
    # 新策略按同样的方式添加，例如 rules.append(("my_rule", my_rule, 6))
    return rules


# 2. 数据区。先检查 CSV，避免把日期倒序或不同合约混在一起。
class Bar(NamedTuple):
    time: object
    close: float


def rows(path):
    with open(path, newline="", encoding="utf-8-sig") as file:
        sample = file.read(4096)
        file.seek(0)
        dialect = csv.Sniffer().sniff(sample, delimiters=",;\t") if any(
            x in sample for x in ",;\t") else "excel"
        for row in csv.DictReader(file, dialect=dialect):
            if None in row:
                raise ValueError(f"{path} 存在多余的字段")
            yield {k.strip().lower(): (v or "").strip() for k, v in row.items()}


def stamp(value):
    dt = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if dt.minute or dt.second or dt.microsecond:
        raise ValueError(f"需要整小时数据，收到 {value}")
    return dt


def read_prices(path, price_col=None, time_col=None):
    data = []
    for row in rows(path):
        if not data:
            price_col = price_col or next((k for k in ("close", "close_price", "price", "c") if k in row), "")
            time_col = time_col or next((k for k in ("bar", "timestamp", "datetime", "date_time", "time") if k in row), "")
            if price_col not in row or (time_col and time_col not in row):
                raise ValueError(f"请用 --price-col 或 --time-col 指定列。已有 {list(row)}")
        p = float(row[price_col])
        if not math.isfinite(p) or p <= 0:
            raise ValueError(f"收盘价无效，数据行 {len(data)+1}")
        t = row.get(time_col, "")
        if "date" in row and ("hour" in row or (t and len(t) <= 8)):
            hour = row.get("hour") or t
            t = row["date"] + " " + (f"{int(hour):02}:00" if hour.isdigit() else hour)
        dt = stamp(t) if t else None
        if data and ((dt is None) != (data[-1].time is None) or
                     (dt is not None and dt <= data[-1].time)):
            raise ValueError("时间缺失、重复或倒序，请按时间升序提供单品种数据")
        data.append(Bar(dt, p))
    if data and data[0].time is None:
        print("警告：未找到时间列，假设 CSV 已按小时升序排列。")
    return data


def read_news(path, bars):
    valid = {b.time for b in bars}
    result = {}
    for row in rows(path):
        t = stamp(row["tradable_from_bar"])
        if t in valid:
            result.setdefault(t, []).append(row)
    if not result:
        raise ValueError("没有新闻能匹配行情时间，请核对 bar 起点、时区及 tradable_from_bar")
    return result


def demo_data():
    rng = random.Random(2026)
    bars = []
    price = 100
    day = datetime(2026, 1, 5, 8)
    while len(bars) < 1200:
        if day.weekday() < 5:
            for h in range(12):
                price *= 1 + rng.gauss(0, 0.003)
                bars.append(Bar(day + timedelta(hours=h), price))
        day += timedelta(days=1)
    return bars


# 3. 评分区。没有其他队伍的基准值时，只报告 Sharpe 和交易次数系数。
def points(sr, trades, low, high):
    if not -10 <= low <= high <= 10:
        raise ValueError("基准需满足 -10 <= low <= high <= 10")
    sr = max(-10, min(10, sr))
    raw = 50 if low == high else 1 + 99 * (sr - low) / (high - low)
    return round(max(1, min(100, raw)) * min(1, trades / 8), 2)


def sharpe(returns):
    sd = statistics.stdev(returns) if len(returns) > 1 else 0
    return statistics.mean(returns) / sd * math.sqrt(252 * 12) if sd else 0.0


def path_metrics(returns, trades):
    sr = sharpe(returns)
    return dict(hours=len(returns), sharpe=sr, capped_sr=max(-10, min(10, sr)),
                trades=trades, factor=min(1, trades / 8))


# 4. 回放区。每段从净值 1、空仓开始，段前价格仅用来预热指标。
def replay(bars, start, stop, rule, bps=2.5, news=None, liquidate=True):
    if not 1 <= start < stop <= len(bars):
        raise ValueError("回放区间无效，至少需要一个前置收盘价")
    if not 0 <= bps < 10000:
        raise ValueError("bps 无效")
    name, signal, window = rule
    history = [b.close for b in bars[:start]]
    news = news or {}
    fee = bps / 10000
    equity = peak = 1.0
    units = target = drawdown = 0.0
    trades = 0
    trace = []
    for i in range(start, stop):
        bar = bars[i]
        p = history[-1]
        decision = signal(history, bar.time, news.get(bar.time, ()), window)
        desired = target if decision is None else float(decision)
        if not -1 <= desired <= 1:
            raise ValueError(f"{name} 仓位超出范围 {desired}")
        # 连续数量近似。目标不变时不反复发单，实际权重会随价格漂移。
        new_units = units if desired == target else desired * equity / p
        exits = int(units != 0 and units * new_units <= 0)
        cost = abs(new_units - units) * p * fee
        gross = new_units * (bar.close - p)
        forced = liquidate and i == stop-1 and new_units != 0
        if forced:
            cost += abs(new_units) * bar.close * fee
            exits += 1
        before = equity
        equity += gross - cost
        if equity <= 0:
            raise ValueError("模拟净值已非正，请检查价格跳跃和策略仓位")
        trades += exits
        peak = max(peak, equity)
        drawdown = max(drawdown, 1-equity/peak)
        trace.append(dict(bar=bar.time if bar.time is not None else i, reference=p,
                          close=bar.close, target=desired, position_units=new_units,
                          cost=cost, gross_pnl=gross, net_return=equity/before-1,
                          equity=equity, trades=trades, end_liquidation=int(forced)))
        units, target = new_units, desired
        history.append(bar.close)
    result = dict(strategy=name, **path_metrics([r["net_return"] for r in trace], trades),
                  net_return=equity-1,
                  max_drawdown=drawdown, cost=sum(r["cost"] for r in trace))
    return result, trace


# 初赛整手模式。targets[i] 在第 i 根 bar 开始前已知，等值目标保持原手数。
INITIAL_USD = 1_000_000
LOT_TONNES = 25
MAX_LOTS = 20
CLIP = 5
ORDERS_PER_SECOND = 5


def target_lots(fraction, equity, mid, fee):
    """按客户端买卖报价向下取整。扣费后的资金上限在成交时检查。"""
    if not -1 <= fraction <= 1:
        raise ValueError("目标仓位必须在 [-1, 1] 内")
    side = 1 if fraction > 0 else -1
    lot_value = mid * LOT_TONNES
    lots = int(abs(fraction) * equity // (lot_value * (1 + side * fee)))
    return side * min(MAX_LOTS, lots)


def replay_qualifier(bars, targets, start, stop, bps=2.5, *, record=False, flatten_daily=False):
    """全路径计分。首个 tick 收到时第一根 bar 已结束，最后一个 tick 强平。

    每 0.5 秒一个 tick。相邻两个 tick 合计最多五笔订单，未成交的目标差额
    在后续 tick 继续处理，若目标改变则取消旧差额。收盘减仓费归刚结束的
    bar，新开仓费归下一根，避免把平仓费用分配给空仓小时。
    """
    if not 0 <= start < stop <= len(bars) or len(targets) != len(bars) or not 0 <= bps < 10000:
        raise ValueError("初赛回放区间、目标序列或交易成本无效")
    fee = bps / 10000
    equity = peak = INITIAL_USD
    drawdown = fees = gross_total = trade_pnl = entry_cost = 0.0
    lots = goal = previous_orders = trades = wins = orders = delayed = 0
    peak_lots = invested = 0
    target = 0.0
    returns, trace = [], []
    for i in range(start, stop):
        bar = bars[i]
        mid = bar.close
        value = mid * LOT_TONNES
        gross = lots * LOT_TONNES * (mid - bars[i-1].close) if lots else 0.0
        marked = equity + gross - entry_cost
        last = i == stop - 1
        desired = 0.0 if last else targets[i+1]
        # 反向只下净差额。强平由服务器完成，不占用客户端限额。
        available = ORDERS_PER_SECOND - previous_orders
        # 压力测试可要求每日收盘先平仓再建仓，两个动作共用限频额度。
        reset = flatten_daily and bar.time.hour == 19 and not last
        close_first = min(abs(lots), available * CLIP) if reset else 0
        used = (close_first + CLIP - 1) // CLIP
        position = lots - close_first * (1 if lots > 0 else -1)
        if desired != target or reset:
            goal = target_lots(desired, marked - close_first * value * fee, mid, fee)
            target = desired
        budget = (available - used) * CLIP
        delta = -position if last else max(-budget, min(budget, goal - position))
        after = position + delta
        # 超限时允许减仓。加仓或反向时，用扣除本次成本后的权益检查资金。
        while (abs(after) > abs(position) or position * after < 0) and (
                abs(after) * value > marked - (close_first + abs(after - position)) * value * fee):
            after -= 1 if after > 0 else -1
        delta = after - position
        actions = 0 if last else used + (abs(delta) + CLIP - 1) // CLIP
        previous_orders = actions
        orders += actions
        delayed += int(after != goal)
        closing = min(abs(position), abs(delta)) if position * delta < 0 else 0
        exit_cost = (close_first + closing) * value * fee
        next_entry = (abs(delta) - closing) * value * fee
        cost = entry_cost + exit_cost
        fees += cost
        gross_total += gross
        trade_pnl += gross - cost
        closed = bool(lots and (position == 0 or lots * after <= 0))
        if closed:
            trades += 1
            wins += int(trade_pnl > 0)
        before = equity
        equity = marked - exit_cost
        if equity <= 0:
            raise ValueError("模拟权益已非正")
        returns.append(equity / before - 1)
        peak = max(peak, equity)
        drawdown = max(drawdown, 1 - equity / peak)
        peak_lots = max(peak_lots, abs(lots))
        invested += int(lots != 0)
        if record:
            trace.append(dict(bar=bar.time, close=mid, lots=lots, gross_pnl=gross,
                              entry_cost=entry_cost, exit_cost=exit_cost, cost=cost,
                              equity=equity, net_return=returns[-1], drawdown=1-equity/peak,
                              target_next=target, lots_next=after, client_orders=actions,
                              trade_pnl=trade_pnl if closed else None, trades=trades,
                              forced=int(last and lots != 0)))
        if closed:
            trade_pnl = 0.0
        lots, entry_cost = after, next_entry
    result = dict(**path_metrics(returns, trades), gross_pnl=gross_total, cost=fees,
                  equity=equity, net_return=equity / INITIAL_USD - 1,
                  max_drawdown=drawdown, wins=wins, hit_rate=wins / trades if trades else 0,
                  orders=orders, deferred_ticks=delayed, peak_lots=peak_lots,
                  invested_fraction=invested / len(returns))
    return result, trace


def write_csv(path, records):
    with path.open("w", newline="", encoding="utf-8-sig") as out:
        writer = csv.DictWriter(out, fieldnames=list(records[0]))
        writer.writeheader()
        writer.writerows(records)


def self_test():
    def run(prices, wishes, **kw):
        stream = iter(wishes)
        return replay([Bar(i, x) for i, x in enumerate(prices)], 1, len(prices),
                      ("test", lambda *args: next(stream), 1), **kw)
    result, trace = run([100, 100, 100], [1, 0])
    assert math.isclose(result["net_return"], -0.0005) and result["trades"] == 1
    assert trace[0]["trades"] == 0
    assert run([100, 100, 100], [1, -1])[0]["trades"] == 2
    assert run([100, 100, 100], [1, 0.3])[0]["trades"] == 1
    assert run([100, 100], [1], liquidate=False)[0]["trades"] == 0
    assert math.isclose(run([100, 90], [-1], bps=0)[0]["net_return"], 0.1)
    assert run([100, 120, 120], [0, 1], bps=0)[0]["net_return"] == 0
    assert points(1.5, 12, -2, 3) == 70.30 and points(2.5, 4, -2, 3) == 45.05
    assert points(2, 4, 2, 2) == 25 and points(5, 0, -2, 3) == 0
    assert math.isclose(sharpe([0, .01, .02]), math.sqrt(252*12))
    assert sharpe([0, 0]) == 0
    print("Self-test OK")


def main():
    cli = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cli.add_argument("prices", nargs="?", type=Path)
    cli.add_argument("--demo", action="store_true", help="用合成数据检查流程")
    cli.add_argument("--self-test", action="store_true")
    cli.add_argument("--price-col", type=str.lower)
    cli.add_argument("--time-col", type=str.lower)
    cli.add_argument("--news", type=Path)
    cli.add_argument("--bps", type=float, default=2.5, help="单边交易成本")
    cli.add_argument("--no-liquidate", action="store_true", help="末尾保留未平仓头寸，不计入已完成笔数")
    cli.add_argument("--out", type=Path, help="输出目录，重复使用同目录会覆盖同名结果")
    args = cli.parse_args()
    if args.self_test:
        return self_test()
    if args.demo == bool(args.prices) or (args.demo and args.news):
        cli.error("选择 --demo 或输入行情 CSV。--news 仅搭配真实 CSV 使用。")
    if args.demo:
        print("DEMO | 合成随机数据，仅检查回测流程")
    bars = demo_data() if args.demo else read_prices(args.prices, args.price_col, args.time_col)
    if len(bars) < 60:
        cli.error("至少需要 60 根小时 K 线，建议使用完整 History")
    news = read_news(args.news, bars) if args.news else {}
    root = Path(__file__).resolve().parents[1]
    if args.out:
        output = args.out
    elif args.demo:
        output = root / "results/demo_results"
    else:
        source = args.prices.resolve().parent
        data = root / "data"
        if source == data / "practice/muniquant_qualifier_history":
            output = root / "results/backtest_results"
        elif source.is_relative_to(data):
            output = root / "results" / source.relative_to(data) / "backtest_results"
        else:
            output = source / "backtest_results"
    cut = int(len(bars) * 0.7)
    opts = dict(bps=args.bps, news=news, liquidate=not args.no_liquidate)
    # 所有候选使用相同的预热期，最终 30% 不参与排名。交易笔数仅作诊断。
    rules = candidates(bool(news))
    train = [replay(bars, 25, cut, rule, **opts)[0] for rule in rules]
    train.sort(key=lambda r: (r["capped_sr"], r["net_return"]), reverse=True)
    winner = next(rule for rule in rules if rule[0] == train[0]["strategy"])
    test, trace = replay(bars, cut, len(bars), winner, **opts)
    output.mkdir(parents=True, exist_ok=True)
    write_csv(output / "train.csv", train)
    write_csv(output / "test.csv", [test])
    write_csv(output / "equity.csv", trace)
    print(f"Train {cut-25} h | Test {len(bars)-cut} h | one-way cost {args.bps:g} bps")
    print("Split  Strategy            SR   Capped   Trades   Factor      Net      MaxDD")
    for r in train + [test]:
        label = "TEST" if r is test else "Train"
        print(f"{label:6} {r['strategy']:16} {r['sharpe']:6.2f} {r['capped_sr']:7.2f}"
              f" {r['trades']:8} {r['factor']:8.2f} {r['net_return']:9.2%} {r['max_drawdown']:9.2%}")
    if test["sharpe"] <= 0 or test["trades"] < 8:
        print("注意：样本外 Sharpe 非正或完成交易不足 8 笔。")
    print(f"结果目录 {output} | 笔数仅对应各自区间，无法直接推算正式积分。")


if __name__ == "__main__":
    try:
        main()
    except (ValueError, KeyError, OSError, csv.Error) as err:
        raise SystemExit(f"输入或回测错误：{err}") from err
