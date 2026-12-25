"""不访问网络，向官方客户端与 my_bot 的消息循环提供历史行情与模拟成交。"""
from __future__ import annotations

import csv
import math
import statistics
from collections import defaultdict
from datetime import date
from pathlib import Path

if __package__:
    from .my_bot import QualifierClient, following, parse_bar, read_closes, trade
    from .muniquant_client import LOT_T
else:
    from my_bot import QualifierClient, following, parse_bar, read_closes, trade
    from muniquant_client import LOT_T


PRACTICE = Path(__file__).resolve().parents[1] / "data/practice/muniquant_qualifier_history"
if not (PRACTICE / "prices_daily.csv").exists():
    PRACTICE = Path(__file__).resolve().parent / "practice/muniquant_qualifier_history"
FEE = .00025
START = 1_000_000


def rows(path):
    with path.open(encoding="utf-8-sig", newline="") as src:
        yield from csv.DictReader(src)


class ReplayClient(QualifierClient):
    """用本地现金账模拟 API，沿用官方 set_exposure、整手取整、拆单及持仓核对。"""

    def __init__(self, bars, headlines):
        super().__init__("https://offline.invalid", "", http=self, clock=lambda: self.step / 2)
        self.bars, self.headlines = bars, headlines
        self.step = self.lots = 0
        self.mid = self.fees = 0.
        self.cash = START
        self.trace = []

    def fill(self, change):
        cost = abs(change) * self.mid * LOT_T * FEE
        self.cash -= change * self.mid * LOT_T + cost
        self.lots += change
        self.fees += cost

    def request(self, method, path, *, json_body=None, **kwargs):
        if (method, path) == ("GET", "/market"):
            return dict(mid=self.mid, ask=self.mid*(1+FEE), bid=self.mid*(1-FEE))
        if (method, path) == ("GET", "/account"):
            return dict(bot={"position": self.lots}, equity=self.cash+self.lots*self.mid*LOT_T,
                        max_clip=5, position_limit=20)
        if (method, path) == ("POST", "/orders"):
            qty = json_body["qty"]
            side = 1 if json_body["side"] == "buy" else -1
            if not 1 <= qty <= 5 or abs(self.lots + side*qty) > 20:
                raise ValueError("模拟订单超出手数限制")
            self.fill(side*qty)
            return {"filled": qty}
        raise ValueError("回放不支持此接口")

    def stream(self):
        yield dict(type="snapshot", state="ready", news=self.headlines[self.bars[0][0]])
        previous = peak = START
        for i, (stamp, close) in enumerate(self.bars):
            self.step, self.mid = i, close
            held = self.lots
            end = i+1 == len(self.bars)
            next_bar = None if end else self.bars[i+1][0]
            yield dict(type="tick", step=i, mid=close, news=self.headlines.get(next_bar, []),
                       qualifier=dict(bar=stamp, next_bar=next_bar))
            if end:
                self.fill(-self.lots)
            # 新增手数的手续费与 Step 2 一致，分配给下一持仓小时。
            added = abs(self.lots) if held*self.lots <= 0 else max(0, abs(self.lots)-abs(held))
            equity = self.account()["equity"] + added * close * LOT_T * FEE
            peak = max(peak, equity)
            self.trace.append(dict(bar=stamp, lots=held, lots_next=self.lots, equity=equity,
                                   net_return=equity/previous - 1, drawdown=1 - equity/peak,
                                   closed=bool(held and held*self.lots <= 0)))
            previous = equity
        yield {"type": "finished"}


def replay(folder=None, *, end=None, days=170, log=print, config=None):
    """截至指定日期的连续整日回放。初始历史严格早于第一根回放线。"""
    folder = Path(folder) if folder else PRACTICE
    if days <= 0:
        raise ValueError("回放天数必须为正")
    bars = [(r["timestamp"], float(r["close"])) for r in rows(folder / "prices_hourly.csv")
            if end is None or r["timestamp"][:10] <= end][-days*12:]
    if len(bars) != days*12 or not bars[0][0].endswith("08:00"):
        raise ValueError("历史数据不足或首根小时线不完整")
    last = None
    for stamp, price in bars:
        t = parse_bar(stamp)
        if not t or (last and t != following(last)) or price <= 0 or not math.isfinite(price):
            raise ValueError(f"小时线异常 {stamp}")
        last = t
    history = read_closes(folder, before=date.fromisoformat(bars[0][0][:10]),
                          lookback=(config or {}).get("lookback_days", 5))
    headlines = defaultdict(list)
    for row in rows(folder / "news.csv"):
        when = row["tradable_from_bar"]
        if bars[0][0] <= when <= bars[-1][0]:
            if row["timestamp"] > when:
                raise ValueError("新闻发布时间晚于可交易时间")
            headlines[when].append(row)
    client = ReplayClient(bars, headlines)
    trade(client, history, log=lambda _: None, config=config)
    trace = client.trace
    returns = [row["net_return"] for row in trace]
    sd = statistics.stdev(returns)
    sr = statistics.mean(returns)/sd*math.sqrt(252*12) if sd else 0
    dd = max(row["drawdown"] for row in trace)
    count = sum(row["closed"] for row in trace)
    log(f"离线回放 {bars[0][0][:10]} 至 {bars[-1][0][:10]}，{days} 个交易日")
    log(f"夏普 {sr:.4f}，净收益 {client.cash/START-1:+.2%}，最大回撤 {dd:.2%}，"
        f"完成 {count} 笔，成本 {client.fees:,.2f} USD")
    return trace
