"""只记录白名单字段，每次启动使用独立目录。"""
import csv
import json
import shutil
import time
from datetime import datetime

if __package__:
    from .muniquant_client import Unauthorized
else:
    from muniquant_client import Unauthorized

HEADERS = {
    "market_ticks": ("step", "bar", "mid", "news_count", "recovered"),
    "signals": ("step", "news", "reversal", "target", "reason"),
    "orders": ("step", "side", "requested", "filled", "status"),
    "equity": ("step", "team_equity", "bot_lots"),
}


def possible_reset(values):
    """比赛结束后账户可能已切换回初始状态，保留原始读数供复核。"""
    return len(values) >= 3 and values[0] == values[-1] and values[-2] != values[-1]


class Monitor:
    def __init__(self, root, name, config=None):
        run = datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        self.root, self.name = root, name
        self.folder = root / "logs" / name / run
        self.out = root / "results" / name / "live_trading" / run
        self.folder.mkdir(parents=True)
        if config:
            snapshot = {k: config[k] for k in ("rule", "history_sha256")}
            (self.folder / "strategy.json").write_text(json.dumps(snapshot), encoding="utf-8")
        for key, fields in HEADERS.items():
            self.row(key, *fields)
        (self.folder / "errors.log").touch()
        self.ticks = self.recovered = self.reconnects = self.errors = 0
        self.step = self.last_tick = None
        self.auth = self.running = False
        self.samples = []
        self.reason = "等待行情"
        self.event(f"场次 {name} | 日志 {self.folder}")

    def row(self, key, *values):
        with (self.folder / (key+".csv")).open("a", encoding="utf-8", newline="") as f:
            csv.writer(f).writerow([datetime.now().isoformat(timespec="milliseconds") if
                                    values != HEADERS[key] else "time", *values])

    def event(self, message, error=False):
        self.errors += int(error)
        line = f"[{datetime.now():%H:%M:%S}] {message}"
        print(line, flush=True)
        with (self.folder / ("errors.log" if error else "connection.log")).open("a", encoding="utf-8") as f:
            print(line, file=f)

    def retry(self, info):
        self.auth = False
        self.reconnects += 1
        self.event(f"行情断开，准备重连 | 第 {self.reconnects} 次", True)

    def tick(self, msg):
        self.mid = msg.get("mid")
        self.step = msg.get("step")
        recovered = bool(msg.get("recovered"))
        self.recovered += int(recovered)
        self.ticks += int(not recovered)
        if not recovered:
            self.running = msg.get("state", "running") == "running"
            self.last_tick = time.monotonic()
        clock = msg.get("qualifier") or {}
        self.row("market_ticks", self.step, clock.get("bar") if isinstance(clock, dict) else None,
                 msg.get("mid"), len(msg.get("news") or []), recovered)

    def account(self, account):
        equity = float(account["equity"])
        pos = account["bot"]["position"]
        self.samples.append((equity,pos))
        self.row("equity", self.step, equity, pos)

    def signal(self, strategy, target, reason):
        self.row("signals", self.step, strategy.inventory, strategy.reversal, target, reason)
        if self.ticks <= 1 or self.ticks % 12 == 0 or reason != self.reason:
            equity, pos = self.samples[-1]
            pct = "—" if target is None else f"{target:+.1%}"
            elapsed = time.monotonic()-self.last_tick if self.last_tick else 0
            start = self.samples[0][0]
            change = equity / start - 1 if start else 0
            news = "不参与" if strategy.family == "reversal" else strategy.inventory
            print(f"行情认证 {'通过' if self.auth else '等待'} | 实时 {self.ticks}/2040 "
                  f"补发 {self.recovered} 重连 {self.reconnects} 错误 {self.errors} | "
                  f"step {self.step} 价格 {self.mid} 距行情 {elapsed:.1f}s | 新闻 {news} "
                  f"反转 {strategy.reversal} 目标 {pct} | 最近采样 {pos:+d} 手 "
                  f"团队权益 {equity:,.2f} ({change:+.2%}) | {reason}", flush=True)
        self.reason = reason

    def finish(self):
        self.out.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(self.folder/"orders.csv", self.out/"trade_history.csv")
        values = [x[0] for x in self.samples]
        pending = possible_reset(values)
        raw_end = values[-1]
        if pending:
            values = values[:-1]
        peak = values[0]
        dd = []
        for value in values:
            peak = max(peak, value)
            dd.append(value/peak-1 if peak else 0)
        with (self.out/"performance.csv").open("w", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(["start_equity","end_equity","sampled_drawdown","ticks","recovered","errors","possible_reset"])
            writer.writerow([values[0],raw_end,-min(dd),self.ticks,self.recovered,self.errors,pending])
        warning = ("结束后账户读数回到初始值，疑似重置。下列统计和曲线仅截至最后一次赛中采样，"
                   "最终收益待核对。\n\n" if pending else "")
        (self.out/"live_report.md").write_text(
            f"# 本次运行\n\n{warning}实时 {self.ticks} 条，补发 {self.recovered} 条，重连 {self.reconnects} 次。"
            f"团队权益从 {values[0]:,.2f} 到 {values[-1]:,.2f} USD，采样最大回撤 {-min(dd):.2%}。"
            "仅覆盖连接期间，成交明细以平台为准。\n\n![Equity](equity_curve.png)\n\n![Drawdown](drawdown.png)\n",
            encoding="utf-8")
        from matplotlib.figure import Figure
        for key, series, label in [("equity_curve",values,"Team equity (USD)"),("drawdown",dd,"Drawdown")]:
            fig = Figure(figsize=(8,3), layout="constrained")
            ax = fig.subplots()
            ax.plot(series, color="#087e82", marker="." if len(series)<3 else None)
            ax.set(xlabel="Account sample", ylabel=label)
            ax.grid(alpha=.2)
            fig.savefig(self.out/(key+".png"))
        self.event(f"赛后报告 {self.out / 'live_report.md'}")
        # 仅在比赛结束并保存原始汇总后加载 PDF 依赖。
        try:
            if __package__:
                from .quiz_report import generate
            else:
                from quiz_report import generate
            pdf = generate(self.root, self.name, self.folder.name)
            with (self.out / "live_report.md").open("a", encoding="utf-8") as report:
                report.write("\n[中文赛后复盘及指标解读](quiz_report.pdf)\n")
            self.event(f"中文复盘 {pdf}")
        except Exception as exc:
            self.event(f"PDF 生成失败（{type(exc).__name__}），原始汇总已保存。可离线重新生成。", True)


class Socket:
    """观察客户端内部消费的 auth 回执，不保存请求或原始消息。"""
    def __init__(self, ws, monitor):
        self.ws, self.monitor = ws, monitor
        monitor.auth = False
        monitor.event("WebSocket 已连接，等待行情认证")
        self.send, self.close = ws.send, ws.close

    def recv(self):
        m = self.monitor
        try:
            raw = self.ws.recv(timeout=10) if m.running or not m.auth else self.ws.recv()
        except TimeoutError:
            m.event("10 秒无行情或认证响应，准备重连", True)
            raise
        msg = json.loads(raw)
        if msg.get("type") == "auth":
            m.auth = msg.get("ok") is True
            if not m.auth:
                from_error = "行情认证失败，已禁止下单"
                m.event(from_error, True)
                raise Unauthorized(401, from_error)
            m.event("行情认证通过")
        elif msg.get("type") in ("snapshot","status"):
            m.running = msg.get("state") == "running"
            m.event("市场已运行" if m.running else "等待市场运行或结束确认")
        return raw
