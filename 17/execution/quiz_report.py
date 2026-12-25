"""比赛复盘。只读取本地表格，不导入交易客户端。"""
import argparse
import csv
import json
import statistics
import time
from pathlib import Path
from tempfile import NamedTemporaryFile

from matplotlib import font_manager, rc_context
from matplotlib.backends.backend_pdf import PdfPages
from matplotlib.figure import Figure
from matplotlib.patches import Rectangle
from matplotlib.ticker import MaxNLocator, StrMethodFormatter

ROOT = Path(__file__).resolve().parents[1]
INK, TEAL, MUTED, RED = "#142D47", "#00776F", "#49647A", "#AF492D"
PALE = "#EFF6F6"


def rows(path):
    if path.is_file():
        with path.open(encoding="utf-8-sig", newline="") as src:
            yield from csv.DictReader(src)


def history(folder, log):
    """始终按配置规则匹配。训练冠军可能与参赛版本不同。"""
    config = folder / "strategy_config.json"
    cfg = json.loads(config.read_text(encoding="utf-8")) if config.exists() else {}
    saved = log / "strategy.json" if log else None
    if saved and saved.exists():
        original = json.loads(saved.read_text(encoding="utf-8"))
        if original["history_sha256"] != cfg.get("history_sha256"):
            return original["rule"], {}, [], {}, [], []
        cfg = original
    key = cfg.get("rule", "")
    base = folder / "backtesting"

    def selected(table):
        return [r for r in rows(base / (table + ".csv")) if key and r["rule"] == key]

    oos = next(iter(selected("oos")), {})
    matches = selected("matches")
    stress = {r["scenario"]: r for r in selected("stress")}
    checks = selected("replay_checks")
    returns = [float(r["net_return"]) for r in rows(base / "hourly.csv") if r["rule"] == key]
    if not oos or len(returns) != int(oos["hours"]):
        returns = []
    return key, oos, matches, stress, checks, returns


def execution_stats(log):
    equity = [float(r["team_equity"]) for r in rows(log / "equity.csv")]
    requests = responses = lots = 0
    for order in rows(log / "orders.csv"):
        requests += order["status"] == "request"
        if order["status"] == "response" and order["filled"]:
            responses += 1
            lots += abs(int(order["filled"]))
    active = sum(float(r["target"] or 0) != 0 for r in rows(log / "signals.csv"))
    return equity, requests, responses, lots, active


def index_curve(returns):
    curve = [100.]
    for r in returns:
        curve.append(curve[-1] * (1 + r))
    return curve


def drawdown_example(values):
    peak = high = low = values[0]
    for v in values:
        peak = max(peak, v)
        if v / peak < low / high:
            high, low = peak, v
    return high, low


# A4 坐标以磅为单位，从左上角开始。
W, H = 595, 842


class Page:
    def __init__(self, number, name, stage, title, subtitle):
        self.fig = Figure(figsize=(W/72, H/72))
        self.box(0, 0, W, 8, TEAL)
        self.text(38, 31, f"MUNIQUANT    /    CHALLENGE  {name}", 10, TEAL, True)
        self.text(557, 31, stage, 10, TEAL, right=True)
        self.text(38, 60, title, 23, INK, True)
        self.text(38, 101, subtitle, 10, MUTED)
        self.box(38, 792, 519, 1, "#CCDDE2")
        self.text(38, 804, "MUNIQUANT     /     团队复盘                                          模拟比赛   ·   金额单位为美元", 9, MUTED)
        self.text(557, 804, f"{number:02d}", 10, TEAL, True, right=True)

    def text(self, x, y, s, size=11, color=INK, bold=False, right=False):
        self.fig.text(x/W, 1-y/H, s, fontsize=size, color=color, va="top",
                      family="DejaVu Sans" if s.isascii() else None,
                      ha="right" if right else "left", weight="bold" if bold and s.isascii() else "normal",
                      parse_math=s.startswith("$"))

    def box(self, x, y, w, h, color=PALE):
        self.fig.add_artist(Rectangle((x/W, 1-(y+h)/H), w/W, h/H, ec="none", fc=color,
                                      transform=self.fig.transFigure, zorder=-1))

    def cards(self, metrics):
        for i, (label, value) in enumerate(metrics):
            x = 38 + i * 175
            self.box(x, 135, 169, 71)
            self.text(x+12, 144, label, 10, MUTED)
            self.text(x+12, 164, value, 17, TEAL, True)

    def block(self, y, title, *lines):
        self.text(38, y, title, 13, TEAL, True)
        for i, line in enumerate(lines):
            self.text(38, y+26+19*i, line, 10.5)

    def chart(self, x_label, y_label):
        ax = self.fig.add_axes([.16, .56, .76, .157])
        ax.spines[["top", "right", "bottom", "left"]].set_visible(False)
        ax.tick_params(length=0, pad=6, labelsize=9, colors=MUTED)
        ax.set_axisbelow(True)
        ax.grid(axis="y", color="#DCE8EB", lw=.65)
        ax.set_xlabel(x_label, color=MUTED, fontsize=10)
        ax.set_ylabel(y_label, color=MUTED, fontsize=10)
        return ax


def live_page(name, run, log, perf, matches, key, official):
    p = Page(1, name, "比赛记录   /   仅限本次连接", "本场账户发生了什么？",
             f"运行编号  {run}      ·      {key or '策略未记录'}")
    start, end = float(perf["start_equity"]), float(perf["end_equity"])
    equity, requests, responses, lots, active = execution_stats(log)
    pending = perf.get("possible_reset") == "True"
    if pending:
        equity = equity[:-1]
    change = end/start - 1 if start > 0 and not pending else None
    p.cards([("团队净盈亏  PnL", "待核对" if pending else f"{end-start:+,.2f}"),
             ("连接期收益率", f"{change:+.2%}" if change is not None else "待核对"),
             ("采样最大回撤", f'{float(perf["sampled_drawdown"]):.2%}')])
    if equity:
        ax = p.chart("账户采样序号（间隔不等）", "团队权益（美元）")
        ax.plot(range(1, len(equity)+1), equity, color=TEAL, lw=1.5, marker="." if len(equity)<5 else None)
        ax.xaxis.set_major_locator(MaxNLocator(integer=True))
        ax.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    ticks, errors = int(perf["ticks"]), int(perf["errors"])
    p.block(427, "先确认记录覆盖了多少比赛",
            f"实时行情 {ticks:,} 条，补发行情 {perf['recovered']} 条，错误日志 {errors} 条。完整赛程预期 2,040 条行情。",
            "结束后的读数疑似重置，曲线与回撤仅截至最后一次赛中采样。最终收益待核对。" if pending else
            f"收益率 = 期末权益 ÷ 期初权益 − 1。团队权益从 {start:,.2f} 到 {end:,.2f} 美元。",
            "团队权益包含同账户其他操作。采样可能漏掉低点，也无法还原官方逐小时夏普。")
    if not ticks:
        note = "缺少实时行情，无法评价机器人表现。先核对连接时段和平台成交。"
    elif errors or requests != responses:
        note = "优先核对错误日志和平台成交。缺少回执时，无法仅凭本地记录判断是否成交。"
    elif not lots:
        note = ("有持仓目标却没有确认成交。检查已有持仓、整手取整与限额。" if active else
                "没有记录到非零目标。先看 signals.csv 的 reason 列，检查预热和信号条件。")
    else:
        note = "有成交回执，且请求数与有效回执数相同。复盘时再核对是否有部分成交。"
    p.block(526, "执行检查   /   机器人订单",
            f"非零目标记录 {active:,} 条，发出 {requests} 次请求，收到 {responses} 条含数量的回执，合计成交 {lots} 手。",
            "同一目标可能持续多小时，一次换向也可能拆成多笔订单。成交手数不能当作交易次数。", note)
    comparison = "记录不足以同期比较。先核对缺失时段，再判断策略是否需要调整。"
    if ticks == 2040 and matches and change is not None:
        rates = [float(m["net_return"]) for m in matches]
        position = "低于" if change < min(rates) else "高于" if change > max(rates) else "落在"
        comparison = f"团队收益{position}历史回放范围（{min(rates):+.2%} 至 {max(rates):+.2%}）。单场结果不足以判定策略优劣。"
    p.block(630, "下一步怎样验证", comparison,
            "固定原策略，用同一段行情比较改动前后的仓位、成本和回撤，每次只改一个参数。")
    p.box(38, 714, 519, 54)
    p.text(49, 720, "平台成绩   /   来自团队手填的 challenge_summary.csv", 10, MUTED)
    p.text(49, 741, f"官方夏普   {official.get('live_sharpe') or '待核对'}          得分   {official.get('score') or '待核对'}"
                   f"          完成交易   {official.get('trades') or '待核对'}", 11, INK, True)
    return p


def reconstruction_pages(name, out, key, perf, matches, log, official):
    """附加经核对的离线账本，仅在本次运行已有复算表时使用。"""
    hourly = list(rows(out / "hourly_reconstruction.csv"))
    deals = list(rows(out / "completed_trades.csv"))
    sims = list(rows(out / "same_market.csv"))
    if not hourly or not deals or not sims:
        return []
    start = float(perf["start_equity"])
    values = [start] + [float(row["equity"]) for row in hourly]
    returns = [float(row["hour_return"]) for row in hourly]
    mean, sd = statistics.mean(returns), statistics.stdev(returns)
    sr = mean / sd * (252 * 12)**.5 if sd else 0
    peak, trough = drawdown_example(values)
    net = values[-1] - start
    costs = sum(float(r["cost"]) for r in hourly)
    pnl = [float(row["net"]) for row in deals]
    wins = sum(r > 0 for r in pnl)
    long = sum(float(row["net"]) for row in deals if row["side"] == "long")
    _, requests, responses, lots, _ = execution_stats(log)
    stage = "比赛复算   /   非官方成绩"
    p = Page(1, name, stage, "本场赚了多少，途中承受了多大回撤？",
             f"{key}    /    {len(hourly):,} 小时    ·    模拟日期 {hourly[0]['bar'][:10]} 至 {hourly[-1]['bar'][:10]}")
    p.cards([("估计净收益率", f"{net/start:+.2%}"), ("年化夏普", f"{sr:.2f}"), ("小时最大回撤", f"{1-trough/peak:.2%}")])
    ax = p.chart("比赛经过的交易日（每 12 小时为 1 日）", "累计净收益率（%）")
    ax.axhline(0, color=MUTED, lw=.7, ls="--")
    ax.plot([i/12 for i in range(len(values))], [100*(v/start-1) for v in values], color=TEAL, lw=1.15)
    ax.set_xlim(0, len(hourly)/12)
    half = len(hourly)//2
    ax.axvline(half/12, color=MUTED, lw=.7, ls=":")
    p.block(429, "盈亏来源   /   交易成本已扣除",
            f"毛盈亏 {net+costs:+,.2f} 美元，交易成本约 {costs:,.2f} 美元，净盈亏 {net:+,.2f} 美元。",
            f"前 {half//12} 天净赚 {values[half]-start:,.2f} 美元，后半程净赚 {values[-1]-values[half]:,.2f} 美元。",
            f"按小时复算，权益从阶段高点 {peak:,.2f} 美元跌到 {trough:,.2f} 美元，最大回撤 {1-trough/peak:.2%}。")
    p.block(533, "怎样从收益率得到夏普？",
            f"每小时收益率 = 当小时末权益 ÷ 上小时末权益 − 1。全程均值 {mean:.5%}，样本标准差 {sd:.5%}。",
            f"年化夏普 ≈ √(252 × 12) × ({mean:.5%}) ÷ {sd:.5%} = {sr:.2f}。收益越不稳定，分母越大。")
    p.block(625, "为什么没有采用结束后查询的余额？",
            f"结束后的余额回到了 {float(perf['end_equity']):,.0f} 美元。原始汇总中的零收益和末次跳跌不代表已核实成绩。",
            "复算使用赛中权益、成交手数和中间价。跨小时拆单为推断，末次强平按单边 2.5 bp 估算。")
    p.box(38, 716, 519, 53)
    p.text(49, 724, f"本地估算期末权益   {values[-1]:,.2f} 美元        ·        官方夏普   {official.get('live_sharpe') or '待核对'}"
           f"        ·        得分   {official.get('score') or '待核对'}", 10, TEAL)
    p.text(49, 744, "成绩按完整赛程计。官方积分还取决于同场其他队伍的夏普范围。", 10)
    q = Page(2, name, stage, "哪项选择起了作用？", "同一段比赛行情    /    每次只改变一个参数    /    历史回测另列于后续页")
    q.cards([("完成交易（含估计强平）", f"{len(pnl)} 笔"), ("胜率", f"{wins/len(pnl):.2%}"),
             ("最大单笔净盈利", f"{max(pnl):+,.2f}")])
    ax = q.chart("按平仓顺序排列的交易编号", "单笔净盈亏（美元）")
    ax.bar(range(1, len(pnl)+1), pnl, color=[TEAL if v>0 else RED for v in pnl])
    ax.axhline(0, lw=.6, color=MUTED)
    ax.yaxis.set_major_formatter(StrMethodFormatter("{x:,.0f}"))
    ax.xaxis.set_major_locator(MaxNLocator(integer=True))
    q.block(423, f"盈利 {wins} 笔，亏损 {sum(r<0 for r in pnl)} 笔   /   多空方向分别统计",
            f"多头净盈亏 {long:+,.2f} 美元，空头净盈亏 {net-long:+,.2f} 美元。最大单笔亏损 {min(pnl):,.2f} 美元。",
            f"机器人发出 {requests} 笔订单，收到 {responses} 条成交数量回执，合计 {lots} 手。一次换向可能需要多笔订单。")
    q.text(38, 503, "同场模拟   /   统一按每边 2.5 bp，假设当小时完成换仓", 13, TEAL, True)
    for i, labels in enumerate([("反转参数", "净收益率", "夏普", "最大回撤", "订单数")] +
                               [(f"{s['days']} 日  ×  {float(s['fraction']):.0%}", f"{float(s['net_return']):+.2%}",
                                 f"{float(s['sharpe']):.2f}", f"{float(s['max_drawdown']):.2%}", s["orders"]) for s in sims]):
        y = 530 + i*22
        if not i%2:
            q.box(38, y-2, 519, 22)
        for x, label in zip((50, 201, 309, 388, 492), labels):
            q.text(x, y, label, 10.5, INK if i else MUTED)
    diff = float(sims[0]["equity"]) - values[-1]
    q.block(631, "下一场优先检查执行时机",
            f"本场参赛版的模拟期末权益比复算高 {diff:,.2f} 美元。一次拆单可能跨到下一小时，需记录成交价核对。",
            "较高仓位虽然增加了收益，也放大回撤并增加拆单。先在新场次独立验证，再考虑调整仓位。")
    if matches:
        rates = [float(m["net_return"]) for m in matches]
        q.box(38, 717, 519, 52)
        q.text(49, 725, f"赛前同长度回放收益范围为 {min(rates):+.2%} 至 {max(rates):+.2%}，本场复算为 {net/start:+.2%}。", 10, TEAL)
        q.text(49, 745, "表格是事后模拟。单场胜出不足以证明某个参数在下一场仍然更好。", 10)
    return [p, q]


def review_page(p, result, matches, stress, checks, alternatives):
    family = result["family"]
    days, hold, fraction = result["lookback"], result["hold"], float(result["fraction"])
    if family == "reversal":
        logic = f"比较最近收盘价与 {days} 个交易日前的收盘价。上涨时做空，下跌时做多，持平时空仓。"
    elif family == "blend":
        logic = f"盘前库存信号占 75%，{days} 日价格反转占 25%。信号相反时，目标仓位会缩小。"
    else:
        logic = f"历史候选规则为 {result['rule']}。具体信号和执行条件请核对回测配置。"
    p.cards([("回看期", f"{days} 个交易日"), ("每日信号窗口", f"{hold} 小时"), ("目标仓位上限", f"{fraction:.0%}")])
    if matches:
        rates = [float(m["net_return"]) for m in matches]
        ax = p.chart("历史回放起止日期（每段均从空仓开始）", "扣费后收益率（%）")
        labels = [m["start"] + " 至 " + m["end"] if len(matches) <= 3 else m["match"] for m in matches]
        if len(matches) > 3:
            ax.set_xlabel("历史回放编号（每段均从空仓开始）")
        bars = ax.bar(labels, [r*100 for r in rates], width=.48,
                      color=[TEAL if r >= 0 else RED for r in rates])
        ax.bar_label(bars, labels=[f"{r:+.2%}" for r in rates], fontsize=9, padding=3, color=INK)
        ax.margins(y=.28)
        ax.axhline(0, color=MUTED, lw=.6)
        check = "回放反映历史上的表现，无法保证下一场盈利。"
        if checks:
            n = sum(int(r["bar_count"]) for r in checks)
            diffs = sum(int(r["position_discrepancies"]) for r in checks)
            check = f"离线机器人与回测共核对 {n:,} 个小时，有 {diffs} 个小时持仓不一致。"
        count = sum(r > 0 for r in rates)
        p.block(512, f"做得好的地方   /   分段验证，{len(rates)} 段中有 {count} 段盈利",
                f"每段 {matches[0]['days']} 个交易日。最弱一段 {min(rates):+.2%}，最强一段 {max(rates):+.2%}。"
                "只看最好一段会高估稳定性。", check)
    else:
        p.text(38, 290, "没有匹配该策略的分段回放记录。")
    p.block(425, "策略在做什么", logic,
            f"做多希望价格上涨，做空希望价格下跌。{fraction:.0%} 是调仓时的资金比例，实际手数会取整。")
    base = float(result["sharpe"])
    if "double" in stress and "delay" in stress:
        double = float(stress["double"]["sharpe"])
        delay = float(stress["delay"]["sharpe"])
        advice = ("先把每日平仓与延迟入场分开测试，确认哪一步影响更大。" if delay < min(double, base)
                  else "先按不同手续费重算，再比较减少换仓次数能否改善扣费后收益。" if double < base
                  else "两项测试的夏普都未降低。保留原参数，在新行情上继续验证。")
        if "daily_flat" in stress and delay < min(double, base):
            flat = float(stress["daily_flat"]["sharpe"])
            advice = f"仅改为每日平仓，夏普为 {flat:.2f}。下次分别记录换仓成本和错过首小时的盈亏。"
        p.block(620, "下一场优先验证什么",
                f"原夏普 {base:.2f}。成本翻倍后为 {double:.2f}，每天先空仓、晚一小时入场时为 {delay:.2f}。", advice)
    peer = next((r for r in alternatives if r["fraction"] != result["fraction"] and
                 all(r[k] == result[k] for k in ("family", "lookback", "hold", "start", "end", "bps"))), None)
    if peer:
        p.text(38, 578, f"同策略仓位从 {fraction:.0%} 改到 {float(peer['fraction']):.0%}，夏普从 {base:.2f} 到 {float(peer['sharpe']):.2f}，"
               f"最大回撤从 {float(result['max_drawdown']):.2%} 到 {float(peer['max_drawdown']):.2%}。", 10.5)
    p.box(38, 718, 519, 49)
    p.text(49, 727, "训练期用来选参数，检验期（OOS）用来检查策略在后续行情中的表现。", 10)
    trained = next((r for r in alternatives if r["training_winner"] == "True"), None)
    caveat = "下一场先固定参数，再用新行情检验。避免看到结果后反复修改规则，导致历史表现偏乐观。"
    if trained and trained["rule"] != result["rule"]:
        caveat = f"训练首选为 {trained['rule']}。改选参考了检验结果，还需在新行情中验证。"
    p.text(49, 745, caveat, 10)
    return p


def metrics_page(p, result, returns):
    r = result
    net = float(r["net_return"])
    p.cards([("累计净收益率", f"{net:+.2%}"), ("最大回撤  MDD", f'{float(r["max_drawdown"]):.2%}'),
             ("年化夏普  Sharpe", f'{float(r["sharpe"]):.2f}')])
    example = "例如，指数从 110 跌至 99，回撤为 1 − 99 ÷ 110 = 10%。"
    if returns:
        curve = index_curve(returns)
        high, low = drawdown_example(curve)
        example = f"本次最深的一次下跌从 {high:.2f} 到 {low:.2f}，回撤约为 1 − {low:.2f} ÷ {high:.2f} = {1-low/high:.2%}。"
        ax = p.chart("检验期经过的交易日（每 12 小时为 1 日）", "净值指数（起点 = 100）")
        x = [i/12 for i in range(len(curve))]
        ax.axhline(100, color=MUTED, lw=.8, ls="--")
        ax.plot(x, curve, color=TEAL, lw=1.1)
        ax.set_xlim(0, x[-1])
    else:
        p.text(38, 290, "缺少完整的小时收益序列，暂不绘制指数曲线。")
    p.block(428, "指数  Index   /   把起始资金统一写成 100",
            "净值指数 = 100 × 当时权益 ÷ 初始权益。权益指账户按当前价格计算的总价值。",
            f"起点 100，终点 {100*(1+net):.2f}，表示每 100 美元累计净变化 {100*net:+.2f} 美元。图中已扣成本。")
    p.block(524, "最大回撤  Drawdown   /   从此前高点跌了多少",
            "每个时点都与此前最高权益比较，取跌幅最大的一次。即使最终盈利，中途也可能回撤。", example)
    sharpe = "项目用每小时净收益计算，全年按 252 天、每天 12 小时折算。空仓小时也计入。"
    if returns and len(returns) > 1 and statistics.stdev(returns):
        avg, sd = statistics.mean(returns), statistics.stdev(returns)
        sharpe = f"代入本次小时数据，√(252 × 12) × ({avg:.5%}) ÷ {sd:.5%} ≈ {float(r['sharpe']):.2f}。"
    p.block(623, "夏普比率  Sharpe   /   为取得收益承受了多少波动",
            "平均收益为正且相同时，波动越小，夏普越高。夏普是比值，不能读成收益百分比。", sharpe)
    p.box(38, 715, 519, 57)
    p.text(50, 726, r"$SR = \sqrt{252\times12}\;\bar r\,/\,s_r$", 14, TEAL)
    p.text(235, 721, "r 为每小时净收益率，分子用均值，分母用样本标准差。", 10)
    p.text(235, 741, "本项目无风险利率取零，空仓小时也参与计算。", 10)
    return p


def costs_page(p, r):
    gross, cost, end = [float(r[k]) for k in ("gross_pnl", "cost", "equity")]
    trades, wins = int(r["trades"]), int(r["wins"])
    fee = float(r["bps"])
    p.cards([("毛盈亏  Gross PnL", f"{gross:+,.2f}"), ("交易成本  Cost", f"{cost:,.2f}"),
             ("净盈亏  Net PnL", f"{gross-cost:+,.2f}")])
    p.block(236, "01    盈亏和收益率有什么区别？",
            "盈亏按美元计，收益率按起始资金的比例计。净盈亏 = 毛盈亏 − 交易成本。",
            f"本次起始资金 {end-gross+cost:,.0f} 美元，期末权益 {end:,.2f} 美元，净收益率 {float(r['net_return']):+.2%}。")
    p.text(40, 315, r"$R=(E_{end}-E_{start})/E_{start}$", 14, TEAL)
    p.block(365, "02    费率里的 bp 是什么？",
            f"1 个基点（bp）是 0.01%。这里每次买入或卖出按成交金额的 {fee:g} bp 计费。",
            f"举例，买入 10,000 美元要付 {fee:.2f} 美元。按相同金额卖出再付一次，共 {2*fee:.2f} 美元。")
    p.text(40, 443, f"$C = 10{{,}}000 \\times {fee:g}/10{{,}}000 = {fee:g}$", 14, TEAL)
    ratio = f"{wins} ÷ {trades} = {wins/trades:.2%}" if trades else "没有完成交易，胜率无定义"
    p.block(492, "03    胜率高就一定赚得多吗？",
            f"回测把平仓或换向前的一段持仓算作一笔交易。胜率 = 盈利笔数 ÷ 完成笔数，本次为 {ratio}。",
            "举例，连续四次各赚 1 美元，第五次亏 6 美元。胜率有 80%，合计仍亏 2 美元。",
            "所以还要看每次赚多少、亏多少，并把成本算进去。")
    if r.get("sr_lo95") and r.get("sr_hi95"):
        p.block(608, "04    为什么夏普旁边还有一个区间？",
                f"把历史收益分块重新抽样，所得夏普的中间 95% 落在 {float(r['sr_lo95']):.2f} 至 {float(r['sr_hi95']):.2f}。",
                "区间越宽，说明估计越容易受样本影响。这个范围不能保证下一场的夏普。")
    p.box(38, 713, 519, 56)
    p.text(49, 721, "核对原表   /   本场 results 目录下的 backtesting 文件夹", 10, TEAL, True)
    p.text(49, 742, "oos.csv 看检验期汇总，matches.csv 看分段，stress.csv 看压力测试，hourly.csv 看逐小时收益。", 9.5)
    return p


def generate(root, name, run=None):
    folder = root / "results" / name
    out = folder / "live_trading" / run if run else folder
    log = root / "logs" / name / run if run else None
    perf = next(rows(out / "performance.csv"), None) if run else None
    if run and not perf:
        raise ValueError("尚无结束汇总，不能生成正式复盘")
    key, result, matches, stress, checks, returns = history(folder, log)
    if not perf and not result:
        raise ValueError("找不到匹配的历史检验结果，请先分析该场数据")
    target = out / ("quiz_report.pdf" if perf else "preview.pdf")
    font = next((f for f in ("Droid Sans Fallback", "Noto Sans CJK SC", "Microsoft YaHei", "PingFang SC", "SimHei",
                              "Noto Sans CJK JP", "WenQuanYi Zen Hei")
                 if f in font_manager.fontManager.get_font_names()), None)
    if not font:
        raise RuntimeError("缺少中文字体，请安装 Noto Sans CJK 后重新生成")
    with NamedTemporaryFile(dir=out, suffix=".pdf", delete=False) as f:
        temp = Path(f.name)
    try:
        with rc_context({"font.family": ["DejaVu Sans", font], "pdf.fonttype": 42, "axes.unicode_minus": False}), \
                PdfPages(temp, metadata={"Title": f"MuniQuant {name} · {'赛后复盘' if perf else '历史预览'}"}) as pdf:
            if perf:
                official = next((r for r in rows(root / "results" / "challenge_summary.csv")
                                 if r["challenge"] == name), {})
                review = reconstruction_pages(name, out, key, perf, matches, log, official)
                for sheet in review or [live_page(name, run, log, perf, matches, key, official)]:
                    pdf.savefig(sheet.fig)
            if result:
                def page(title):
                    return Page(pdf.get_pagecount()+1, name,
                                "历史回测   /   非比赛成绩" if perf else "历史预览   /   尚未纳入比赛成绩",
                                title, f"{key}     ·     检验期  {result['start']} 至 {result['end']}    /    {result['days']} 个交易日")

                alternatives = list(rows(folder / "backtesting" / "oos.csv"))
                pdf.savefig(review_page(page("这套策略在不同阶段表现如何？"),
                                        result, matches, stress, checks, alternatives).fig)
                pdf.savefig(metrics_page(page("怎样读懂收益曲线？"), result, returns).fig)
                pdf.savefig(costs_page(page("从毛盈亏算到净收益"), result).fig)
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
    return target


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--challenge", required=True, choices=["practice", *map(str, range(17, 31))])
    parser.add_argument("--run", help="指定日志目录名，默认选最近结束的运行")
    parser.add_argument("--wait", action="store_true", help="为已启动的旧版本等候结束汇总，最长两小时")
    args = parser.parse_args()
    name, run = args.challenge, args.run
    if run and (Path(run).name != run or run == ".."):
        parser.error("运行编号应为单个目录名")
    live = ROOT / "results" / name / "live_trading"
    if args.wait:
        if not run or not (ROOT / "logs" / name / run / "equity.csv").is_file():
            parser.error("--wait 需要指定已有的 --run")
        deadline = time.monotonic() + 7200
        while not next(rows(live / run / "performance.csv"), None):
            if time.monotonic() >= deadline:
                parser.error("未收到结束汇总，请检查本场日志")
            time.sleep(10)
    if not run:
        run = max((p.parent.name for p in live.glob("*/performance.csv") if next(rows(p), None)), default=None)
    print("赛后复盘" if run else "暂无结束汇总，仅生成历史预览", generate(ROOT, name, run))


if __name__ == "__main__":
    main()
