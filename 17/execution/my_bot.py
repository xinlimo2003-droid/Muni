"""muniQuant 初赛机器人，基于官方 qualifier_bot_template.py。

本地练习回放：python execution/my_bot.py --replay
监控模式：python execution/my_bot.py --challenge 23
使用当前挑战的历史预热，密钥可由终端隐藏输入或 MUNIQUANT_BOT_KEY 提供。
"""
from __future__ import annotations

import argparse
import csv
import math
import os
import time
from collections import deque
from datetime import date, datetime, timedelta
from getpass import getpass
from pathlib import Path
from tempfile import TemporaryDirectory

if __package__:
    from . import monitor, strategy_loader
    from .muniquant_client import APIError, Client, RateLimited, ServerUnavailable
else:
    import monitor, strategy_loader
    from muniquant_client import APIError, Client, RateLimited, ServerUnavailable


# Step 2 训练首选 blend_5_12h_50%。以团队当前权益为基准。
CAPITAL_FRACTION = 0.50
NEWS_WEIGHT = 0.75
LOOKBACK_DAYS = 5
MAX_ACTIONS = 5


def next_day(day: date) -> date:
    day += timedelta(days=1)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day


def read_closes(path: Path, *, before: date | None = None, lookback=LOOKBACK_DAYS) -> list[tuple[date, float]]:
    """读取回看期所需的连续收盘价。"""
    if path.is_dir():
        path = path / "prices_daily.csv"
    with path.open(encoding="utf-8-sig", newline="") as src:
        rows = deque((r for r in csv.DictReader(src)
                      if before is None or date.fromisoformat(r["date"]) < before),
                     maxlen=lookback + 1)
    closes = [(date.fromisoformat(r["date"]), float(r["close"])) for r in rows]
    if (len(closes) != lookback + 1
            or any(not math.isfinite(p) or p <= 0 for _, p in closes)
            or any(next_day(a[0]) != b[0] for a, b in zip(closes, closes[1:]))):
        raise ValueError("请检查当前挑战的日线历史和收盘价顺序")
    return closes


def parse_bar(value) -> datetime | None:
    try:
        t = datetime.fromisoformat(value)
    except (TypeError, ValueError):
        return None
    if (t.tzinfo is not None or t.weekday() >= 5 or not 8 <= t.hour <= 19
            or t.minute or t.second or t.microsecond):
        return None
    return t


def following(bar: datetime) -> datetime:
    if bar.hour == 19:
        return datetime.combine(next_day(bar.date()), datetime.min.time()).replace(hour=8)
    return bar + timedelta(hours=1)


class Strategy:
    """按可交易日汇总新闻。在 19:00 这根线收盘后先更新日线，再决策。"""

    def __init__(self, history, config=None):
        config = config or {}
        self.family = config.get("strategy", "blend")
        if self.family not in ("blend", "reversal"):
            raise ValueError("未知策略")
        self.fraction = config.get("capital_fraction", CAPITAL_FRACTION)
        self.hold = config.get("holding_hours", 12)
        self.closes = deque(history, maxlen=config.get("lookback_days", LOOKBACK_DAYS) + 1)
        self.news = {}
        self.last_bar = None
        self.last_step = None
        self.target_day = None
        self.target = 0.0
        self.inventory = self.reversal = None
        self.reason = "尚无信号"

    def on_headline(self, item):
        if self.family == "reversal":
            return
        if not isinstance(item, dict) or item.get("window") != "pre_open":
            return
        t = parse_bar(item.get("tradable_from_bar"))
        if not t or t.hour != 8:
            return
        day = t.date()
        sentiment = item.get("sentiment")
        # 记录批次中的无效条目，避免把损坏的库存新闻当成空头信号。
        if not item.get("category") or sentiment not in ("positive", "negative"):
            self.news[day] = None
        elif self.news.get(day, False) is not None:
            negative = item["category"] == "INVENTORIES" and sentiment == "negative"
            self.news[day] = self.news.get(day, False) or negative

    def exposure(self, day):
        inventory = self.news.get(day)
        self.inventory = self.reversal = None
        if self.family == "blend" and inventory is None:
            self.reason = "盘前新闻缺失或无效，目标空仓"
            return 0.0
        if len(self.closes) < self.closes.maxlen or next_day(self.closes[-1][0]) != day:
            self.reason = "连续日线不足，目标空仓"
            return 0.0
        first, last = self.closes[0][1], self.closes[-1][1]
        reversal = (last < first) - (last > first)
        self.reversal = reversal
        if self.family == "reversal":
            self.reason = f"{self.closes.maxlen - 1} 日纯反转，收盘价 {first:g} → {last:g}"
            return self.fraction * reversal
        self.inventory = 1 if inventory else -1
        self.reason = "库存信号与反转信号已计算"
        signal = NEWS_WEIGHT * (1 if inventory else -1) + (1 - NEWS_WEIGHT) * reversal
        return self.fraction * signal

    def on_bar(self, msg):
        """只在有效的新实时 tick 返回目标。补发 tick 只更新状态。"""
        clock = msg.get("qualifier") or {}
        if not isinstance(clock, dict):
            return None
        step = msg.get("step")
        if not isinstance(step, int) or (self.last_step is not None and step <= self.last_step):
            return None
        bar = parse_bar(clock.get("bar"))
        if bar is None and msg.get("recovered") and self.last_bar is not None:
            if step == self.last_step + 1:
                bar = following(self.last_bar)
        if bar is None or (self.last_bar and bar <= self.last_bar):
            return None
        self.last_bar, self.last_step = bar, step
        for item in msg.get("news") or []:
            self.on_headline(item)
        mid = msg.get("mid")
        if not isinstance(mid, (int, float)) or not math.isfinite(mid) or mid <= 0:
            return None
        if bar.hour == 19:
            if self.closes and next_day(self.closes[-1][0]) != bar.date():
                self.closes.clear()  # 缺失日收盘价时重新预热，不能跨缺口计算
            self.closes.append((bar.date(), mid))
        if msg.get("recovered") or msg.get("state", "running") != "running":
            return None
        next_bar = parse_bar(clock.get("next_bar"))
        if next_bar != following(bar):
            return None  # 比赛最后一根线由服务器平仓
        day = next_bar.date()
        if day != self.target_day:
            self.target_day = day
            self.target = self.exposure(day)
            self.news = {d: v for d, v in self.news.items() if d > day}
        if next_bar.hour >= 8 + self.hold:
            self.reason = "持仓时间结束，目标空仓"
            return 0.0
        return self.target


class QualifierClient(Client):
    """保留官方 set_exposure 和整手拆单。超额部分等下一个有效 tick 再处理。"""

    def __init__(self, *args, clock=time.monotonic, **kwargs):
        super().__init__(*args, **kwargs)
        self.clock = clock
        self.actions = deque()
        self.pending_lots = None

    def order(self, *args, **kwargs):
        now = self.clock()
        while self.actions and now - self.actions[0] >= 1:
            self.actions.popleft()
        if len(self.actions) >= MAX_ACTIONS:
            raise RateLimited(429, "当前一秒的本地订单额度用完")
        self.actions.append(now)
        mon = getattr(self, "monitor", None)
        if not mon:
            return super().order(*args, **kwargs)
        if not mon.auth:
            raise PermissionError("尚未通过行情认证")
        side, qty = args[:2] if len(args) >= 2 else (kwargs.get("side"), kwargs.get("qty"))
        mon.row("orders", mon.step, side, qty, "", "request")
        try:
            result = super().order(*args, **kwargs)
        except APIError as exc:
            mon.row("orders", mon.step, side, qty, "", exc.status)
            mon.event(f"订单异常 HTTP {exc.status}，请核查成交与团队限制", True)
            raise
        mon.row("orders", mon.step, side, qty, result.get("filled"), "response")
        return result

    def account(self):
        account = super().account()
        mon = getattr(self, "monitor", None)
        if mon:
            bot = account.get("bot")
            if not isinstance(bot, dict) or "position" not in bot:
                raise PermissionError("请使用 My Bots 的 Bot Key")
            if bot.get("active") is False:
                raise PermissionError("机器人已停用，请检查 My Bots")
            mon.account(account)
        return account

    def target_position(self, lots, *args, **kwargs):
        self.pending_lots = lots
        position = super().target_position(lots, *args, **kwargs)
        if position == lots:
            self.pending_lots = None
        elif self.last_refusal and lots != 0:
            # 资金或持仓上限导致拒单时，不在每根线反复加码。若仍反向则先退回空仓。
            self.pending_lots = 0 if position * lots < 0 else None
        return position


def trade(client, history, log=print, config=None):
    """官方消息循环。目标变化时下单，同一目标只补足上次限频未完成的手数。"""
    strategy = Strategy(history, config)
    sent = None
    refused_day = None
    mon = getattr(client, "monitor", None)
    stream = client.stream(on_reconnect=mon.retry) if mon else client.stream()
    for msg in stream:
        kind = msg.get("type")
        if kind == "finished" or (kind == "snapshot" and msg.get("state") == "finished"):
            log(f"比赛结束，账户权益 {client.account()['equity']:,.2f} USD")
            if mon:
                mon.finish()
            return
        if kind == "snapshot":
            strategy, sent, refused_day = Strategy(history, config), None, None
            client.pending_lots = None
            for item in msg.get("news") or []:
                strategy.on_headline(item)
            log("已收到行情快照，等待实时 tick")
            continue
        if kind != "tick":
            continue
        if mon:
            mon.tick(msg)
        target = strategy.on_bar(msg)
        if target is None:
            if mon:
                reason = "补发行情，仅更新历史" if msg.get("recovered") else "非交易状态、时钟或价格无效、重复或末根行情"
                mon.signal(strategy, None, reason)
            continue
        if mon and not mon.auth:
            mon.signal(strategy, target, "等待行情认证，禁止下单")
            continue
        try:
            if target != sent or (refused_day and refused_day != strategy.target_day):
                client.pending_lots = None
                refused_day = None
                position = client.set_exposure(target)
                sent = target
            elif client.pending_lots is not None:
                position = client.target_position(client.pending_lots)
            else:
                if mon:
                    if mon.ticks % 12 == 0:
                        client.account()
                    reason = "目标未变化，不重复下单" if target else strategy.reason
                    if refused_day:
                        reason = "已有拒单，等待下次决策"
                    mon.signal(strategy, target, reason)
                continue
        except (RateLimited, ServerUnavailable) as exc:
            # 目标手数已计算时保留该值。下次先查真实持仓，避免重复补单。
            sent = target if client.pending_lots is not None else None
            if mon:
                mon.signal(strategy, target, "限频或服务暂不可用")
                mon.event(type(exc).__name__, True)
            log(f"{strategy.last_bar} {type(exc).__name__}，待下一个实时 tick 核对持仓")
            continue
        if client.last_refusal:
            refused_day = strategy.target_day
        status = "，服务器拒绝了部分或全部调整" if client.last_refusal else ""
        if mon:
            reason = status or strategy.reason
            if target and position == 0 and not status:
                reason = "实际为零手，检查整手资金、报价和仓位上限"
            mon.signal(strategy, target, reason)
        log(f"{strategy.last_bar} 目标 {target:+.1%}，实际 {position:+d} 手{status}")


def run(url: str, key: str, history: Path | None = None):
    with QualifierClient(url, key) as client:
        if history is None:
            with TemporaryDirectory() as tmp:
                paths = client.download_history(tmp)
                seed = read_closes(Path(paths["prices_daily.csv"]))
        else:
            seed = read_closes(history)
        print(f"日线预热至 {seed[-1][0]}，等待模拟比赛行情")
        trade(client, seed)


def challenge(name, root):
    config = strategy_loader.load(root / "results" / name, name)
    print(f"场次 {name} | {config['rule']} | 稳定性检查 {config.get('stability_passed')} | 将自动下模拟订单")
    if input("确认策略、场次和团队资金分配后输入 YES 开始连接 ").strip() != "YES":
        print("已取消，未连接")
        return
    mon = monitor.Monitor(root, name, config)
    try:
        key = os.getenv("MUNIQUANT_BOT_KEY", "").strip()
        if not key:
            mon.event("尚未连接，请粘贴 Bot Key 并按回车，输入不会显示")
            key = getpass("Bot Key（隐藏） ").strip()
        if not key:
            raise ValueError("密钥为空")
        with QualifierClient("https://qualifier.muniquant.org", key) as client:
            client.monitor = mon
            bot = client.account()["bot"]
            state = "Active" if bot.get("active") is True else "请在 My Bots 确认 Active"
            mon.event(f"账户认证通过 | {state}")
            with TemporaryDirectory() as tmp:
                paths = client.download_history(tmp)
                if strategy_loader.fingerprint(tmp) != config["history_sha256"]:
                    raise ValueError("服务器历史与本场分析数据不同，已停止")
                seed = read_closes(Path(paths["prices_daily.csv"]), lookback=int(config["lookback_days"]))
            mon.event(f"历史已核对，日线预热至 {seed[-1][0]}")
            connect = client._connect
            client._connect = lambda path: monitor.Socket(connect(path), mon)
            trade(client, seed, log=mon.event, config=config)
    except APIError as exc:
        mon.event(f"接口 HTTP {exc.status}，请检查认证、挑战状态和网络", True)
        raise
    except (ValueError, OSError, KeyError, csv.Error, KeyboardInterrupt, EOFError) as exc:
        mon.event(f"程序停止 {type(exc).__name__}，请核对平台持仓", True)
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("server", nargs="?", help="官方模拟比赛服务器 URL")
    parser.add_argument("key", nargs="?", help="可省略，建议使用隐藏输入")
    parser.add_argument("--history", type=Path, help="指定当前挑战的历史目录")
    parser.add_argument("--replay", action="store_true", help="离线回放最近 170 个交易日")
    parser.add_argument("--challenge", choices=["practice"] + [str(i) for i in range(17,31)])
    args = parser.parse_args()
    root = Path(__file__).resolve().parents[1]
    if args.challenge and (args.server or args.history):
        parser.error("--challenge 不能与手动服务器或历史路径同时使用")
    if args.challenge and not args.replay:
        return challenge(args.challenge, root)
    if args.replay and args.server:
        parser.error("离线回放无需服务器或密钥")
    if not args.server:
        if __package__:
            from .replay_bot import replay
        else:
            from replay_bot import replay
        if args.challenge:
            config = strategy_loader.load(root / "results" / args.challenge, args.challenge)
            parent = root / "data" / args.challenge
            sources = [p for p in (parent, *parent.iterdir())
                       if all((p / f).is_file() for f in strategy_loader.FILES)]
            if len(sources) != 1 or strategy_loader.fingerprint(sources[0]) != config["history_sha256"]:
                raise ValueError("本地历史与出赛配置不匹配")
            print(f"离线核对 {args.challenge} | {config['rule']}")
            replay(sources[0], config=config)
        else:
            replay(args.history)
        return
    key = args.key or os.getenv("MUNIQUANT_BOT_KEY") or getpass("请输入模拟比赛 Bot Key（隐藏） ")
    if not key.strip():
        parser.error("缺少 Bot Key")
    run(args.server, key.strip(), args.history)


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        raise SystemExit("已停止，请检查平台持仓") from None
    except APIError as err:
        raise SystemExit(f"比赛接口错误 HTTP {err.status}，请检查权限、比赛状态和网络。") from None
    except (OSError, ValueError, csv.Error, KeyError) as err:
        raise SystemExit(f"运行失败：{err}") from None
