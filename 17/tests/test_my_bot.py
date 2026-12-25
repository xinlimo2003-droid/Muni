"""离线验证初赛机器人。无需连接交易服务器或提供密钥。"""
import csv
import json
import math
import statistics
from datetime import date, datetime
from pathlib import Path

import httpx
import pytest

from execution import my_bot
from execution.replay_bot import PRACTICE, ReplayClient, replay


DAY = "2026-12-16"
SEED = [(date(2026, 12, d), p) for d, p in zip([8, 9, 10, 11, 14, 15],
                                             [100., 80., 102., 95., 93., 90.])]


def news(day=DAY, category="INVENTORIES", sentiment="negative"):
    return dict(tradable_from_bar=day+" 08:00", window="pre_open", category=category,
                sentiment=sentiment, step=-1)


def tick(step=0, bar=DAY+" 08:00", next_bar=DAY+" 09:00", mid=120., headlines=()):
    return dict(type="tick", step=step, mid=mid, news=headlines,
                qualifier=dict(bar=bar, next_bar=next_bar))


@pytest.mark.parametrize("price, present, target", [
    (90, True, .5), (110, True, .25), (100, True, .375),
    (90, False, -.25), (110, False, -.5), (100, False, -.375),
])
def test_five_completed_days_and_whole_news_batch(price, present, target):
    s = my_bot.Strategy(SEED[:-1] + [(SEED[-1][0], price)])
    if present:
        s.on_headline(news())
    s.on_headline(news(category="ENERGY_COSTS"))
    s.on_headline(news(sentiment="positive"))
    assert s.on_bar(tick(mid=1000)) == target
    assert s.on_bar(tick()) is None
    assert s.on_bar(tick(1, DAY+" 09:00", DAY+" 10:00", mid=10)) == target


def test_absent_feed_invalid_fields_and_wrong_window():
    s = my_bot.Strategy(SEED)
    for msg in [{}, None, news("2026-12-15"), dict(news(), window="intraday"),
                dict(news(), tradable_from_bar=DAY+" 10:00")]:
        s.on_headline(msg)
    assert s.on_bar(tick()) == 0
    s = my_bot.Strategy(SEED)
    s.on_headline(news(category="MACRO"))
    s.on_headline(news(sentiment=None))
    assert s.on_bar(tick()) == 0
    assert my_bot.Strategy(SEED).on_bar({"step": 0}) is None
    assert my_bot.Strategy(SEED).on_bar(tick(mid=float("nan"))) is None


def test_recovery_rebuilds_close_once_and_never_orders_on_old_ticks():
    s = my_bot.Strategy(SEED)
    assert s.on_bar(tick(10, DAY+" 18:00", DAY+" 19:00")) == 0
    tomorrow = "2026-12-17"
    recovered = dict(type="tick", step=11, mid=85., news=[news(tomorrow)], recovered=True)
    assert s.on_bar(recovered) is None
    assert s.on_bar(recovered) is None
    assert s.closes[-1] == (date.fromisoformat(DAY), 85.)
    # 85 高于五日前的 80，负面库存信号减半。当前价格不参与判断。
    assert s.on_bar(tick(12, tomorrow+" 08:00", tomorrow+" 09:00", mid=50)) == .25
    assert s.on_bar(tick(23, tomorrow+" 19:00", None)) is None


def test_missing_day_cannot_use_stale_prices():
    s = my_bot.Strategy(SEED)
    s.on_headline(news("2026-12-18"))
    assert s.on_bar(tick(23, "2026-12-17 19:00", "2026-12-18 08:00")) == 0.
    assert len(s.closes) == 1


def test_snapshot_rate_limit_retry_and_unchanged_target():
    # 单价 1000 下目标为 19 手多仓，现有 20 手空仓。第一秒只发五单。
    bars = [(DAY + f" {h:02d}:00", 1000.) for h in range(8, 14)]
    client = ReplayClient(bars, {DAY+" 08:00": [news()]})
    client.lots = -20
    client.cash += 500_000
    my_bot.trade(client, SEED, log=lambda _: None)
    assert [r["lots_next"] for r in client.trace] == [5, 5, 19, 19, 19, 0]
    assert client.pending_lots is None
    assert len(client.actions) == 3


def test_reject_incomplete_warmup_and_ignore_future_prices(tmp_path):
    path = tmp_path / "prices_daily.csv"
    path.write_text("date,close\n" + "".join(f"{d},{p}\n" for d, p in SEED)
                    + DAY+",2000\n", encoding="utf-8")
    assert my_bot.read_closes(tmp_path, before=date.fromisoformat(DAY)) == SEED
    with pytest.raises(ValueError):
        my_bot.read_closes(path, before=SEED[-1][0])


@pytest.mark.parametrize("mode", ["legacy", "verified", "denied", "mismatch", "inactive", "pending", "reversal"])
def test_official_startup_and_stream_using_local_transports(monkeypatch, capsys, tmp_path, mode):
    """模拟首次连接、历史下载、行情、重复消息和结束事件，走官方 HTTP 与 WS 代码。"""
    position = 0
    orders = []
    daily = "date,close\n" + "".join(f"{d},{p}\n" for d, p in SEED)
    if mode == "reversal":
        import pandas as pd
        days = pd.bdate_range(end=SEED[-1][0], periods=21)
        daily = "date,close\n" + "".join(f"{d.date()},{100+i}\n" for i,d in enumerate(days))

    def handle(request):
        nonlocal position
        path = request.url.path
        if path.startswith("/data/history/"):
            return httpx.Response(200, text=daily if path.endswith("prices_daily.csv") else "")
        if path == "/account":
            return httpx.Response(200, json=dict(bot={"position": position, "active": mode != "inactive"}, equity=1_000_000,
                                                 max_clip=5, position_limit=20))
        if path == "/market":
            return httpx.Response(200, json=dict(mid=2000., bid=1999.5, ask=2000.5))
        assert path == "/orders"
        body = json.loads(request.content)
        assert body["type"] == "market"
        assert body["side"] == ("sell" if mode == "reversal" else "buy")
        orders.append(body["qty"])
        position += body["qty"] if body["side"] == "buy" else -body["qty"]
        return httpx.Response(200, json={"filled": body["qty"]})

    class Socket:
        messages = iter([
            dict(type="snapshot", seq=0, state="ready", news=[] if mode == "reversal" else [news()]),
            *([] if mode in ("pending","legacy") else [dict(type="auth", ok=mode!="denied", name="demo")]),
            dict(tick(), seq=1), dict(tick(), seq=1),
            dict(tick(1, DAY+" 09:00", DAY+" 10:00"), seq=2),
            dict(type="finished", seq=3),
        ])

        def send(self, raw):
            assert json.loads(raw)["type"] == "auth"

        def recv(self, timeout=None):
            return json.dumps(next(self.messages))

        def close(self):
            pass

    url = "https://offline.invalid"
    with httpx.Client(base_url=url, transport=httpx.MockTransport(handle)) as http:
        client = my_bot.QualifierClient(url, "test-only", http=http, connect=lambda _: Socket())
        monkeypatch.setattr(my_bot, "QualifierClient", lambda *args: client)
        if mode == "legacy":
            my_bot.run(url, "test-only")
        else:
            from types import SimpleNamespace
            folder = tmp_path / "results/17"
            folder.mkdir(parents=True)
            for name in my_bot.strategy_loader.FILES:
                (tmp_path / name).write_text(daily if name == "prices_daily.csv" else "")
            if mode == "mismatch":
                (tmp_path/"news.csv").write_text("different")
            winner = SimpleNamespace(rule="blend_5_12h_50%", family="blend", fraction=.5, lookback=5, hold=12)
            if mode == "reversal":
                winner = SimpleNamespace(rule="reversal_20_12h_30%", family="reversal",
                                         fraction=.3, lookback=20, hold=12)
            my_bot.strategy_loader.export(folder, tmp_path, "17", winner, True)
            monkeypatch.setattr("builtins.input", lambda _: "YES")
            monkeypatch.setenv("MUNIQUANT_BOT_KEY", "test-only")
            failures = {"denied": my_bot.APIError, "mismatch": ValueError, "inactive": PermissionError}
            if mode in failures:
                with pytest.raises(failures[mode]):
                    my_bot.challenge("17", tmp_path)
            else:
                my_bot.challenge("17", tmp_path)
                live = next((folder/"live_trading").iterdir())
                assert all((live / x).stat().st_size for x in ("performance.csv", "trade_history.csv",
                           "live_report.md", "equity_curve.png", "drawdown.png", "quiz_report.pdf"))
                assert (live / "quiz_report.pdf").read_bytes().startswith(b"%PDF")
                assert "quiz_report.pdf" in (live / "live_report.md").read_text()
                assert client.monitor.ticks == 2
            assert all(b"test-only" not in p.read_bytes() for p in tmp_path.rglob("*") if p.is_file())
    assert orders == {"verified": [5,4], "legacy": [5,4], "reversal": [5,1]}.get(mode, [])
    assert "test-only" not in capsys.readouterr().out


@pytest.mark.skipif(not (PRACTICE / "news.csv").exists(), reason="缺少练习历史")
@pytest.mark.parametrize("match, end, sr, trades", [
    (1, "2025-08-26", 1.420773132, 87),
    (2, "2026-04-21", .869567071, 84),
    (3, "2026-12-15", 2.579588628, 89),
])
def test_official_client_replay_against_step2(match, end, sr, trades):
    path = replay(end=end)
    assert len(path) == 2040
    assert path[0]["lots"] == path[-1]["lots_next"] == 0
    assert sum(r["closed"] for r in path) == trades
    x = [r["net_return"] for r in path]
    assert statistics.mean(x)/statistics.stdev(x)*math.sqrt(3024) == pytest.approx(sr)
    reference = Path(my_bot.__file__).resolve().parents[1] / f"results/step2/winner_match_{match}.csv"
    if reference.exists():
        with reference.open(newline="") as src:
            expected = list(csv.DictReader(src))
        assert len(expected) == len(path)
        for row, ref in zip(path, expected):
            assert datetime.fromisoformat(row["bar"]) == datetime.fromisoformat(ref["bar"])
            for name in ("lots", "lots_next", "equity", "net_return"):
                assert row[name] == pytest.approx(float(ref[name]), abs=1e-7)


@pytest.mark.parametrize("last,expected", [(90, .30), (100, 0), (110, -.30)])
def test_reversal_independent_of_news(last, expected):
    import pandas as pd
    days = pd.bdate_range(end=SEED[-1][0], periods=21)
    prices = [(d.date(), 100) for d in days[:-1]] + [(days[-1].date(), last)]
    config = dict(strategy="reversal", lookback_days=20, capital_fraction=.3, holding_hours=12)
    for batch in ([], [news()], [news(sentiment="positive")]):
        assert my_bot.Strategy(prices, config).on_bar(tick(headlines=batch)) == expected
    assert my_bot.Strategy(prices[1:], config).on_bar(tick()) == 0.


def test_disconnect_resets_auth_and_does_not_log_raw_errors(tmp_path):
    mon = my_bot.monitor.Monitor(tmp_path, "17")
    mon.auth = True
    mon.retry({"error": "secret-value"})
    assert not mon.auth and mon.reconnects == 1
    assert "secret-value" not in (mon.folder/"errors.log").read_text()


def test_reject_unsupported_candidate(tmp_path):
    from execution.strategy_loader import load, RULE
    path = tmp_path / "strategy_config.json"
    data = dict(RULE, rule="blend_5_12h_50%", challenge="17", history_sha256="hash")
    data["lookback_days"] = 20
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError):
        load(tmp_path, "17")


def test_all_supported_configurations_match_step2(tmp_path):
    import pandas as pd
    from backtesting.step2 import grid, target_path
    from execution.strategy_loader import export, load, FILES
    for name in FILES:
        (tmp_path / name).touch()
    closes = [(ts.date(), 100.-i) for i,ts in enumerate(pd.bdate_range(end="2026-12-15",periods=21))]
    features = pd.DataFrame([dict(inventory=1., rev5=1., rev10=1., rev20=1.)])
    for rule in grid():
        if rule.family != "blend":
            continue
        from types import SimpleNamespace
        winner = SimpleNamespace(rule=rule.key, family=rule.family, lookback=rule.lookback,
                                 hold=rule.hold, fraction=rule.fraction)
        export(tmp_path, tmp_path, "17", winner, True)
        strategy = my_bot.Strategy(closes[:-1], load(tmp_path, "17"))
        strategy.on_headline(news())
        actual = []
        for i in range(12):
            bar = "2026-12-15 19:00" if not i else f"{DAY} {7+i:02}:00"
            actual.append(strategy.on_bar(tick(i, bar, f"{DAY} {8+i:02}:00", 80.)))
        assert actual == target_path(features, rule)
