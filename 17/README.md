# Challenge 17 · 2026 年 12 月 25 日

[阅读五页复盘 PDF](quiz_report.pdf) · [查看交易复算与异常解释](results/live_trading/20261225-123513-373048/live_report.md) · [赛前选择依据](results/summary.md) · [历史分析与图表](results/report.md)

本场采用 **20 日纯反转，目标仓位 30%**。每天比较最近收盘价与 20 个交易日前的收盘价。上涨时做空，下跌时做多，持平时空仓。目标不变时保留原手数。

| 口径 | 净收益率 | 年化夏普 | 最大回撤 | 完成交易 |
|---|---:|---:|---:|---:|
| 170 日比赛，本地复算 | +13.20% | 3.16 | 2.17% | 33 |
| 同一段比赛行情，按模型模拟 | +13.32% | 3.18 | 2.16% | 33 |
| 赛前 523 日历史检验 | +18.89% | 1.58 | 4.35% | 89 |

**没有取得官方结算成绩。** 结束后账户读数疑似重置，原始 performance.csv 及两张账户采样图保留了异常末点。请以复盘中的估算口径分析策略。最后一次平仓成本和一次跨小时拆单均为估计。模拟日期范围为 2026-12-17 至 2027-08-11。

## 查找资料

| 内容 | 文件 |
|---|---|
| 官方材料 | [初赛指南](docs/muniQuant_Qualifier_Onboarding_EN.pdf) · [第 17 场下载包](data/muniquant_qualifier_history/) · [接口说明](data/muniquant_qualifier_history/AI_BOT_GUIDE.md) |
| 赛前分析 | [价格与回撤](results/historical_analysis/market_overview.png) · [日历效应](results/historical_analysis/calendar_risk.png) · [新闻效应](results/historical_analysis/news_gaps.png) |
| 选策略 | [训练排名](results/backtesting/ranking.csv) · [样本外检验](results/backtesting/oos.csv) · [稳定性](results/backtesting/stability.csv) · [压力测试](results/backtesting/stress.csv) |
| 机器人 | [策略参数](results/strategy_config.json) · [策略选择](results/strategy_choice.txt) · [机器人](execution/my_bot.py) · [实际使用的客户端](execution/muniquant_client.py) |
| 比赛记录 | [行情](logs/market_ticks.csv) · [信号](logs/signals.csv) · [订单](logs/orders.csv) · [账户采样](logs/equity.csv) · [连接日志](logs/connection.log) · [错误日志](logs/errors.log) |
| 赛后分析 | [逐小时账本](results/live_trading/20261225-123513-373048/hourly_reconstruction.csv) · [逐笔盈亏](results/live_trading/20261225-123513-373048/completed_trades.csv) · [同场策略对比](results/live_trading/20261225-123513-373048/same_market.csv) |
| 代码与文件校验 | [历史分析](research/) · [回测](backtesting/) · [测试](tests/) · [SHA-256 清单](SHA256SUMS) |

2,040 条行情、2,040 条信号、303 次账户采样。65 个下单请求和 65 条回执各占一行。统计成交时，只对 response 行求和。共 279 手，不含平台强平。错误日志为空。连接日志中的两处本机绝对路径已改成档案相对路径。

## 离线复现

先下载仓库，进入本目录。以下命令使用项目根目录已安装依赖的虚拟环境。另一台电脑可先创建虚拟环境，用本目录的 [requirements.txt](requirements.txt) 安装依赖，并准备中文字体，例如 Noto Sans CJK。完整复算无需 Bot Key，也不会连接比赛平台。输出目录须为尚不存在的新路径。

```bash
cd 17
../.venv/bin/python reproduce.py ../replay-17 --full
```

[reproduce.py](reproduce.py) 将本场资料复制到新工作目录，恢复程序需要的 data/17、logs/17/运行编号、results/17 等路径。省略 `--full` 可以使用存档回测结果，直接离线回放并重建复盘。新生成的 PDF 在输出目录的 `results/17/live_trading/20261225-123513-373048/`。需要核验文件时，可在本目录运行 `sha256sum -c SHA256SUMS`。

## 版本说明

- 本档案保留本场下载包和项目实际调用的客户端，两者的排行榜说明文字存在差别。
- [execution/](execution/) 是当日赛后代码，包含 PDF 生成和余额重置提示。[at_start/](at_start/) 的两个文件按当日修改记录还原了启动时的监控接口，供比对。没有独立的开赛时 Git 提交可供校验。两版交易规则相同。
- [研究笔记](research/STEP_1.md) 和 [回测方法](research/STEP_2.md) 包含此前练习场示例。第 17 场数据请看 [results/](results/)。涉及独立练习数据的测试在本场档案中会跳过。
- [赛前预览](results/preview.pdf) 仅含历史数据。根目录的 [quiz_report.pdf](quiz_report.pdf) 为比赛结束后完成的五页报告。
