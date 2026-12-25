"""只使用本地构造的账户和回测表，不接入比赛平台。"""
import json

import pytest

from execution import quiz_report as report
from execution.monitor import Monitor


def test_index_and_drawdown():
    curve = report.index_curve([.10, -.10, .20, -.05])
    assert curve == pytest.approx([100, 110, 99, 118.8, 112.86])
    assert report.drawdown_example(curve) == pytest.approx((110, 99))
    assert report.drawdown_example([100, 101]) == (100, 100)


def test_partial_fills_and_no_double_count(tmp_path):
    mon = Monitor(tmp_path, "17")
    mon.account(dict(equity=100, bot=dict(position=0)))
    mon.row("signals", 1, None, 1, .30, "test")
    mon.row("signals", 2, None, None, None, "test")
    for status, filled in [("request", ""), ("response", 3), ("request", ""), (429, "")]:
        mon.row("orders", 1, "sell", 5, filled, status)
    assert report.execution_stats(mon.folder) == ([100.], 2, 1, 3, 1)
    with pytest.raises(ValueError, match="尚无结束汇总"):
        report.generate(tmp_path, "17", mon.folder.name)
    assert not mon.out.exists()


def test_preserve_rule_and_reject_mismatched_history(tmp_path):
    mon = Monitor(tmp_path, "17", {"rule": "chosen", "history_sha256": "same", "other": "private"})
    folder = tmp_path / "results/17"
    (folder / "backtesting").mkdir(parents=True)
    (folder / "backtesting/oos.csv").write_text("rule,hours\nfirst,1\nchosen,2\n")
    (folder / "backtesting/hourly.csv").write_text("rule,net_return\nfirst,.3\nchosen,.1\nchosen,-.1\n")
    assert "private" not in (mon.folder / "strategy.json").read_text()
    for fingerprint in ("same", "different"):
        (folder / "strategy_config.json").write_text(json.dumps({"rule": "first", "history_sha256": fingerprint}))
        key, result, *_, returns = report.history(folder, mon.folder)
        assert key == "chosen"
        if fingerprint == "same":
            assert result["rule"] == "chosen" and returns == [.1, -.1]
        else:
            assert not result and not returns


def test_render_failure_preserves_original_report(tmp_path, monkeypatch):
    def fail(*args):
        raise RuntimeError("no font")
    monkeypatch.setattr(report, "generate", fail)
    mon = Monitor(tmp_path, "17")
    mon.account(dict(equity=100, bot=dict(position=0)))
    mon.finish()
    assert (mon.out / "performance.csv").exists()
    assert "quiz_report.pdf" not in (mon.out / "live_report.md").read_text()
    assert "PDF 生成失败" in (mon.folder / "errors.log").read_text()


def test_suspected_reset_is_not_a_terminal_drawdown(tmp_path):
    mon = Monitor(tmp_path, "17")
    for value in (100, 120, 114, 100):
        mon.account(dict(equity=value, bot=dict(position=0)))
    mon.finish()
    perf = next(report.rows(mon.out / "performance.csv"))
    assert perf["possible_reset"] == "True"
    assert float(perf["end_equity"]) == 100
    assert float(perf["sampled_drawdown"]) == pytest.approx(.05)
    assert "疑似重置" in (mon.out / "live_report.md").read_text()
    page = report.live_page("17", mon.folder.name, mon.folder, perf, [], "", {})
    assert list(page.fig.axes[0].lines[0].get_ydata()) == [100, 120, 114]
    assert sum(t.get_text() == "待核对" for t in page.fig.texts) == 2


def test_reversal_cost_split():
    import pandas as pd
    from research.review_17 import trades
    t = pd.DataFrame([
        (0, "a", 0, 4, 4, 4, 0), (1, "b", 4, -5, -1, 5, 100),
        (2, "c", -1, -3, -4, 3, 10), (3, "d", -4, 4, 0, 4, -30),
    ], columns=["step", "bar", "held", "change", "after", "cost", "gross"])
    t["net"] = t.gross - t.cost
    closed = trades(t)
    assert closed.side.tolist() == ["long", "short"]
    assert closed.net.tolist() == [92., -28.]
