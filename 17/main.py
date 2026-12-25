"""初始化初赛目录，按场次离线分析和回测。"""
import argparse
import csv
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parent
ROUNDS = ["practice"] + [str(day) for day in range(17, 31)]
FILES = ("prices_hourly.csv", "prices_daily.csv", "news.csv")
FIELDS = ["challenge", "backtest_strategy", "backtest_sharpe", "live_strategy",
          "live_sharpe", "return_pct", "trades", "score", "notes"]


def initialize(root):
    results = root / "results"
    for name in ROUNDS:
        for folder in ("data", "logs", "results"):
            (root / folder / name).mkdir(parents=True, exist_ok=True)
        for folder in ("historical_analysis", "backtesting", "live_trading"):
            (results / name / folder).mkdir(exist_ok=True)
        notes = results / name / "summary.md"
        if not notes.exists():
            notes.write_text(f"# {name}\n\n[离线分析报告](report.md)（运行后生成）\n\n"
                             "## 实际使用的策略与参数\n\n## 比赛成绩\n\n## 异常与改进\n", encoding="utf-8")
    table = results / "challenge_summary.csv"
    if not table.exists():
        with table.open("x", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=FIELDS)
            writer.writeheader()
            writer.writerows({"challenge": name} for name in ROUNDS)


def update_table(results, name, winner):
    table = results / "challenge_summary.csv"
    with table.open(encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        rows = list(reader)
        fields = reader.fieldnames or []
    matches = [r for r in rows if r.get("challenge") == name]
    if len(matches) != 1 or not set(FIELDS).issubset(fields):
        raise ValueError(f"请检查 {table} 的表头和场次标识 {name}，已保留原表")
    matches[0].update(backtest_strategy=winner.rule, backtest_sharpe=f"{winner.sharpe:.4f}")
    with TemporaryDirectory(dir=results) as tmp:
        new = Path(tmp) / table.name
        with new.open("w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            writer.writerows(rows)
        new.replace(table)


def history(folder):
    candidates = [folder] + [p for p in folder.iterdir() if p.is_dir()]
    valid = [p for p in candidates if all((p / f).is_file() for f in FILES)]
    if len(valid) != 1:
        raise ValueError(f"请在 {folder} 或其一级子目录中放入唯一一套数据（{', '.join(FILES)}）。找到 {len(valid)} 套。")
    return valid[0]


def analyze(root, name):
    source = history(root / "data" / name)
    import pandas as pd
    from research import historical_analysis
    from backtesting import step2, step2_charts

    dest = root / "results" / name
    choice_file = dest / "strategy_choice.txt"
    choice = choice_file.read_text(encoding="utf-8").strip() if choice_file.exists() else None
    dates = pd.read_csv(source / "prices_daily.csv", usecols=["date"], parse_dates=["date"])
    split = dates.date.max() - pd.DateOffset(years=2)
    print(f"{name} 使用 {source}，样本外从 {split.date()} 起", flush=True)
    with TemporaryDirectory(dir=dest) as tmp:
        work = Path(tmp)
        analysis = work / "historical_analysis"
        backtest = work / "backtesting"
        tables = historical_analysis.study(source, split=split)
        historical_analysis.save_study(tables, analysis)
        print("历史分析已完成，开始回测。", flush=True)
        tests = step2.run(source, backtest, split=split, choice=choice)
        step2_charts.render(backtest, choice=choice)
        audit = tables["audit"].iloc[0]
        market = tables["market_daily"]
        trained = tests["oos"].loc[lambda t: t.training_winner].iloc[0]
        winner = tests["oos"].loc[lambda t: t.rule == choice].iloc[0] if choice else trained
        passed = tests["stability"].set_index("rule").loc[winner.rule, "pass_check"]
        from execution.strategy_loader import export, load
        export(work, source, name, winner, passed)
        if choice:
            load(work, name)
        selection = (f"训练首选 `{trained.rule}`。本场人工选择 `{winner.rule}`，下表按人工选择统计。"
                     "选取时已参考检验数据，表现可能偏乐观。" if choice else f"训练首选 `{winner.rule}`。")
        report = (f"# {name} 离线报告\n\n历史区间 {audit.start} 至 {audit.end}，"
                  f"共 {audit.days:,} 个交易日、{audit.headlines:,} 条新闻。\n\n"
                  "## 标的行情\n\n"
                  f"首日开盘 {market.open.iloc[0]:,.1f} 美元/吨，末日收盘 {market.close.iloc[-1]:,.1f} 美元/吨，"
                  f"区间涨跌 {market.close.iloc[-1]/market.open.iloc[0]-1:+.2%}。"
                  "回撤按每日收盘价相对截至当日最高收盘价计算，波动率按最近 20 个交易日的日收益率标准差乘以 √252 计算。\n\n"
                  "![历史收盘价、60 日均线、标的回撤与波动率](historical_analysis/market_overview.png)\n\n"
                  f"新闻按首次可交易日归类。历史区间内可交易的新闻共 {audit.matched:,} 条，"
                  f"另有 {audit.beyond_history:,} 条的可交易时间在区间结束后。"
                  "[查看每日数据](historical_analysis/market_daily.csv)\n\n"
                  "![近 60 日 K 线、成交量与新闻数](historical_analysis/recent_market.png)\n\n"
                  "[星期与小时效应](historical_analysis/calendar_risk.png) · "
                  "[动量与反转](historical_analysis/momentum.png) · "
                  "[逐年库存信号](historical_analysis/inventory_years.png)\n\n"
                  "![新闻效应](historical_analysis/news_gaps.png)\n\n"
                  "## 策略回测\n\n"
                  f"{selection}稳定性检查{'通过' if passed else '未通过'}。"
                  f"样本外区间为 {winner.start} 至 {winner.end}，单边成本 {winner.bps:g} bp。\n\n"
                  "| 样本外夏普 | 净收益率 | 最大回撤 | 完成交易 |\n|---:|---:|---:|---:|\n"
                  f"| {winner.sharpe:.4f} | {winner.net_return:.2%} | {winner.max_drawdown:.2%} | {winner.trades} |\n\n"
                  "[训练排名](backtesting/ranking.csv) · [样本外比较](backtesting/oos.csv) · "
                  "[170 天分场结果](backtesting/matches.csv) · [压力测试](backtesting/stress.csv)\n\n"
                  "![收益与回撤](backtesting/equity.png)\n\n![滚动夏普](backtesting/rolling.png)\n")
        (work / "report.md").write_text(report, encoding="utf-8")
        for file in work.rglob("*"):
            if file.is_file():
                file.replace(dest / file.relative_to(work))
        update_table(dest.parent, name, winner)
    print(f"报告已生成 {dest / 'report.md'}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--init", action="store_true", help="补齐目录和空白记录")
    mode.add_argument("--challenge", choices=ROUNDS, help="12 月的日期（17 至 30）或 practice")
    args = parser.parse_args()
    try:
        initialize(ROOT)
        if args.challenge:
            analyze(ROOT, args.challenge)
    except (OSError, ValueError, KeyError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
