# 17 离线报告

历史区间 2021-12-16 至 2026-12-16，共 1,305 个交易日、11,982 条新闻。

## 标的行情

首日开盘 2,500.0 美元/吨，末日收盘 2,457.5 美元/吨，区间涨跌 -1.70%。回撤按每日收盘价相对截至当日最高收盘价计算，波动率按最近 20 个交易日的日收益率标准差乘以 √252 计算。

![历史收盘价、60 日均线、标的回撤与波动率](historical_analysis/market_overview.png)

新闻按首次可交易日归类。历史区间内可交易的新闻共 11,981 条，另有 1 条的可交易时间在区间结束后。[查看每日数据](historical_analysis/market_daily.csv)

![近 60 日 K 线、成交量与新闻数](historical_analysis/recent_market.png)

[星期与小时效应](historical_analysis/calendar_risk.png) · [动量与反转](historical_analysis/momentum.png) · [逐年库存信号](historical_analysis/inventory_years.png)

![新闻效应](historical_analysis/news_gaps.png)

## 策略回测

训练首选 `reversal_10_12h_30%`。本场人工选择 `reversal_20_12h_30%`，下表按人工选择统计。选取时已参考检验数据，表现可能偏乐观。稳定性检查通过。样本外区间为 2024-12-16 至 2026-12-16，单边成本 2.5 bp。

| 样本外夏普 | 净收益率 | 最大回撤 | 完成交易 |
|---:|---:|---:|---:|
| 1.5832 | 18.89% | 4.35% | 89 |

[训练排名](backtesting/ranking.csv) · [样本外比较](backtesting/oos.csv) · [170 天分场结果](backtesting/matches.csv) · [压力测试](backtesting/stress.csv)

![收益与回撤](backtesting/equity.png)

![滚动夏普](backtesting/rolling.png)
