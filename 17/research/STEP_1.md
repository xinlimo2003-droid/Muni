# Six years of qualifier history

**Step 1   /   Historical data analysis**   •   Synthetic market   •   15 Dec 2020 – 15 Dec 2026

**Volatility was the most consistent pattern.** The opening bar moved more than midday, and volatile weeks tended to precede larger moves. For price direction, one pattern merits another test. Sessions with a negative pre-open inventory headline tended to finish higher than sessions without one.

The inventory result averaged **+12.02 basis points (bp) net per session** in the final two years under a simple long/short calculation. It weakened with a later entry and failed a broad multiple-testing check. Treat it as a research hypothesis. One bp equals 0.01%.

## What held up over time?

Four comparisons passed the initial news screen. The chart shows the mean session return **with a matching headline minus the mean without one**, in bp. The lines show pointwise 95% confidence intervals. The + and − in the labels describe the headline sentiment.

![News return gaps in the first four and final two years](../results/historical_analysis/news_gaps.png)

The table below converts the four comparisons into separate one-day positions. Each one uses the direction suggested by the early gap when a headline is present and the opposite direction when absent. Figures include 2.5 bp per side.

| Headline and trading day | If present | Early net | Late net | Late sessions |
|:-----------------------------------------|:---------|---------:|---------:|------------:|
| Negative inventory, pre-open | Long | +12.28 | **+12.02** | 522 |
| Positive energy costs, pre-open | Long | +12.40 | −2.06 | 522 |
| Same energy headline, Fridays | Long | +117.03 | −15.27 | 104 |
| Positive supply disruption, prior evening, Thursdays | Short | +113.52 | −4.00 | 104 |

**Why split the sample?** The first period covers 1,044 sessions through 13 Dec 2024. The second covers 522 sessions from 16 Dec 2024. The Thursday and Friday effects look strong across all six years. Both lost money after costs in the final two. Pooling the periods hides that change. These comparisons overlap and their results cannot be added together.

**Next research priority.** Keep the inventory definition fixed for the next independent sample. Compare its two directions separately and confirm that the full pre-open news batch is available before interpreting an absence. Use the volatility results to design risk checks.

<!-- pagebreak -->

# News and the inventory effect

## The direction was counterintuitive

For each day, check for at least one negative `INVENTORIES` headline in the `pre_open` window tradable at 08:00. Measure the price change from that open to the 20:00 close. Days with other headlines still qualify. “Absent” means that this particular combination did not occur.

| Period | Present days | Mean bp | Absent days | Mean bp | Gap in bp |
|:------------------|-------:|--------:|-------:|-------:|-------:|
| First four years | 661 | +11.46 | 383 | −27.30 | +38.77 |
| Final two years | 332 | +14.94 | 190 | −20.66 | +35.59 |
| All six years | 993 | +12.63 | 573 | −25.10 | +37.72 |

The 35.59 bp gap compares two groups of days. Taking one side each day gives a smaller result. Long on the 332 matching days and short on the other 190 produced **+17.02 bp gross**, **+12.02 bp net** and **55.9%** positive sessions. Daily net standard deviation was **131.12 bp**.

Could the two groups simply have different weekday or month mixes? A regression allowing each weekday and each calendar month its own average still found a **+38.51 bp** late gap (95% interval +13.98 to +63.03). This additional check uses five-lag Newey–West errors. It cannot establish causation.

## Annual mean net return per session, bp

![Annual mean of the inventory comparison after costs](../results/historical_analysis/inventory_years.png)

\* The first and last years cover 13 and 249 sessions. The comparison lost 2.39 bp per session in 2022. A missing or delayed news feed must never be treated as evidence that the headline was absent.

## How sensitive was the result?

| Final two years, 522 sessions | Mean net bp | 95% interval, bp |
|:----------------------------------------|-----------:|-----------------:|
| 08:00 entry, 2.5 bp per side | +12.02 | +0.52 to +23.51 |
| 09:00 entry, 2.5 bp per side | +7.90 | −2.89 to +18.69 |
| 08:00 entry, 5 bp per side | +7.02 | −4.48 to +18.51 |

The ordinary 08:00 estimate barely cleared zero. Its two-sided p-value rose from 0.040 to 0.486 after correcting for the 12 position and cost checks. Both stress intervals include losses.

## Broad sentiment gave little direction

For each tradable bar, sum positive strengths and subtract negative strengths. Following the sign of that total averaged **−5.02, −5.25 and −5.52 bp net** over 1, 3 and 12 bars across all six years. None of the 39 sentiment tests passed correction in the later period. Multi-bar events can overlap.

<!-- pagebreak -->

# Calendar effects and volatility

**Timing helped explain the size of moves.** Across all six years, the mean absolute move was 38.32 bp at 08:00 and 22.77 bp at noon. The opening bar includes the overnight move. In the later period the paired difference was **14.16 bp** with a 95% interval of **11.17 to 17.15 bp**.

![Opening volatility and late-period weekday by hour returns](../results/historical_analysis/calendar_risk.png)

## Weekday direction changed

| Mean daily return, bp | Mon | Tue | Wed | Thu | Fri |
|:-------------------|------:|------:|------:|------:|------:|
| First four years | −0.66 | −3.26 | −16.98 | −17.62 | +24.74 |
| Final two years | −0.65 | +3.93 | +4.80 | +8.38 | −6.55 |

No directional mean passed correction among 5 weekdays, 12 hours and 60 weekday-by-hour cells in either period. The most positive cell in the later heatmap was Thursday at 17:00 (+7.13 bp). Its 95% interval includes zero.

## Volatility persisted

Daily realized volatility is the square root of the sum of the 12 squared bar returns. Its one-day autocorrelation was 0.70 early and 0.43 late. The average over the **previous 20 sessions** gave a useful indication of the next day's volatility.

The first period set the lower and upper thirds at 106.02 and 122.27 bp. With those thresholds fixed, later realized volatility averaged **96.82 bp** after quieter periods (73 days), **117.53 bp** in the middle (86) and **139.03 bp** after volatile periods (363). The high-minus-low gap was 42.21 bp (95% interval 30.55 to 53.87). Both volatility comparisons had adjusted p-values below 0.001.

The high group contained 70% of later days. The mix of conditions changed, so fixed thresholds need monitoring. These figures describe risk and give no direction for a position.

<!-- pagebreak -->

# Momentum and mean reversion

The test uses the price change over completed bars or days. **Momentum** takes the same direction for the next bar or day. **Mean reversion** takes the opposite side. Unchanged prices generate no signal. The price at the next open equals the last close throughout this history.

## Gross momentum return and 95% intervals

![Mean signed momentum returns by lookback and holding period](../results/historical_analysis/momentum.png)

The panels use different scales. Values above zero favor momentum and values below zero favor reversal. The strongest early hourly result, a six-bar lookback, earned **+1.77 bp gross** per signal. It fell short of the roughly 5 bp round trip even then. Its later gross mean turned negative at −0.55 bp.

## Final two years, net bp per separate round trip

| Lookback | Hold | Signals | Momentum | Reversal |
|:----------------|:-------------|-----------:|-----------:|-----------:|
| 1 bar | 1 bar | 6,054 | −3.75 | −6.25 |
| 3 bars | 1 bar | 6,162 | −4.92 | −5.08 |
| 6 bars | 1 bar | 6,177 | −5.55 | −4.45 |
| 12 bars | 1 bar | 6,206 | −5.43 | −4.57 |
| 24 bars | 1 bar | 6,222 | −5.52 | −4.48 |
| 60 bars | 1 bar | 6,234 | −4.94 | −5.06 |
| 1 day | 1 day | 520 | −5.23 | −4.77 |
| 2 days | 1 day | 514 | −6.56 | −3.44 |
| 5 days | 1 day | 520 | −2.62 | −7.38 |
| 10 days | 1 day | 521 | −4.44 | −5.56 |
| 20 days | 1 day | 522 | −14.53 | **+4.53** |

**The 20-day reversal warrants caution.** Its later gross mean was +9.53 bp with a 95% interval of −0.97 to +20.03 bp. None of the 11 gross direction tests passed correction in the later period. A strategy that holds through repeated signals would incur different turnover and needs a separate simulation.

<!-- pagebreak -->

# Evidence and reproducibility

## What the sample covers

The supplied synthetic qualifier history contains **1,566 sessions**, **18,792 hourly bars** and **23,200 headlines**. Every daily open, high, low, close and volume matched the hourly aggregation. No weekday, hourly slot or price link was missing. The first open was 2,500 and the final close was 1,736, a decline of 30.56%. Annualized daily volatility was 24.10% using 252 sessions per year.

The first 1,044 sessions run from 15 Dec 2020 through 13 Dec 2024. The last 522 run from 16 Dec 2024 through 15 Dec 2026. This is a retrospective split. The later data had already appeared in an earlier backtest. The full period overlaps both samples.

The study aligned 23,198 headlines with 8,643 distinct starts using `tradable_from_bar`. The two remaining items first became tradable on 16 Dec 2026. One pooled timestamp had zero net signed strength. Forward returns stop at each sample boundary. Earlier closes can warm up later indicators.

## How much evidence supports inventory?

The late **return gap** of +35.59 bp had a 95% interval of +12.28 to +58.91 bp. The two-sided Welch test gave p = 0.00286. The result depends on how many comparisons the question covers.

| Scope of correction | Adjusted p | Interpretation at 5% |
|:----------------------------------------|----------:|:--------------------|
| Four early findings checked again | 0.0114 | Passes |
| All 324 later news comparisons | 0.9256 | Inconclusive |

The narrower check is retrospective. The broad screen and the weaker net result make the inventory pattern a candidate for fresh data. A correlation in this simulation gives no assurance about another simulated session or a real market.

## Statistical details

- **Headline presence.** Nine categories × two sentiments × three publication windows × six weekday groupings. Compare presence with absence using unequal-variance Welch tests. Pre-open and prior-evening returns start at 08:00. Intraday checks use news tradable by 14:00 and returns from 14:00. All end at 20:00. The first day lacks a prior evening. Groups below 15 observations per side (10 late) get no test and still count toward 324.
- **Uncertainty.** Other tests use daily sums of centered observations with Newey–West standard errors, five lags or 20 for risk. Weekday-specific position checks use five eligible observations as lags. A second check resampled 10-session blocks 10,000 times. Its late inventory net interval was +1.01 to +23.04 bp. All intervals are pointwise. Holm adjustments apply within each table and period. Further exploratory choices remain a source of uncertainty.
- **Scale.** Each return uses entry notional and one isolated round trip. Costs apply to both entry and exit value. No extra spread, compounding, integer lots, account limits or execution delays enter the base estimates. The figures describe individual signals. An account-level test needs a separate sizing and execution model.

## Reproduce from the project root

```bash
.venv/bin/python research/historical_analysis.py
.venv/bin/python -m pytest -q -p no:cacheprovider tests/test_historical_analysis.py
```

The analysis writes 13 CSV tables and six figures to `results/historical_analysis/`. Run `.venv/bin/python research/history_charts.py` to redraw them from the saved tables. The report describes this December 2026 download. The scripts leave the source files and existing backtest untouched.
