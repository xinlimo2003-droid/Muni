import csv
from types import SimpleNamespace

import pytest

from main import FILES, ROUNDS, history, initialize, update_table


def test_setup_preserves_manual_results(tmp_path):
    initialize(tmp_path)
    for name in ROUNDS:
        for folder in ("data", "logs", "results"):
            assert (tmp_path / folder / name).is_dir()
        for sub in ("historical_analysis", "backtesting", "live_trading"):
            assert (tmp_path / "results" / name / sub).is_dir()
    results = tmp_path / "results"
    notes = results / "17/summary.md"
    notes.write_text("复盘")
    table = results / "challenge_summary.csv"
    with table.open() as f:
        rows = list(csv.DictReader(f))
    assert [r["challenge"] for r in rows] == ["practice", *map(str, range(17, 31))]
    rows[1].update(score="85", notes="原始,记录", live_strategy="partner")
    with table.open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=rows[0].keys())
        writer.writeheader()
        writer.writerows(rows)
    initialize(tmp_path)
    update_table(results, "17", SimpleNamespace(rule="test", sharpe=1.23456))
    rows[1].update(backtest_strategy="test", backtest_sharpe="1.2346")
    with table.open() as f:
        assert list(csv.DictReader(f)) == rows
    assert notes.read_text() == "复盘"


def test_history_never_falls_back_to_another_round(tmp_path):
    initialize(tmp_path)
    source = tmp_path / "data/17"
    nested = source / "download"
    nested.mkdir()
    for name in FILES:
        (nested / name).touch()
    assert history(source) == nested
    with pytest.raises(ValueError):
        history(tmp_path / "data/18")
    for name in FILES:
        (source / name).touch()
    with pytest.raises(ValueError):
        history(source)
