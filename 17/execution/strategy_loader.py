"""只允许已经实现并通过历史回放的实时策略。"""
import hashlib
import json
from pathlib import Path

RULE = dict(strategy="blend", capital_fraction=.5, news_weight=.75,
            lookback_days=5, holding_hours=12, max_orders_per_second=5)
FILES = ("prices_daily.csv", "prices_hourly.csv", "news.csv")


def fingerprint(folder):
    digest = hashlib.sha256()
    for name in FILES:
        digest.update((Path(folder) / name).read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()


def export(folder, source, name, winner, passed):
    data = dict(challenge=name, rule=winner.rule, strategy=winner.family,
                capital_fraction=float(winner.fraction), lookback_days=int(winner.lookback),
                holding_hours=int(winner.hold), news_weight=.75 if winner.family.startswith("blend") else None,
                max_orders_per_second=5, stability_passed=bool(passed), history_sha256=fingerprint(source))
    (folder / "strategy_config.json").write_text(json.dumps(data, indent=2)+"\n", encoding="utf-8")


def load(folder, name):
    path = folder / "strategy_config.json"
    if not path.exists():
        raise ValueError(f"缺少配置，请先运行 main.py --challenge {name}")
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("challenge") != name or not data.get("history_sha256"):
        raise ValueError("配置不完整或场次不匹配")
    valid = any(
        data.get("rule") == f"blend_{days}_{hours}h_{size:.0%}"
        and all(data.get(k) == v for k, v in dict(RULE, lookback_days=days,
                holding_hours=hours, capital_fraction=size).items())
        for days in (5, 10, 20) for hours in (3, 6, 9, 12) for size in (.30, .50)
    )
    if data.get("rule") == "reversal_20_12h_30%":
        expected = dict(RULE, strategy="reversal", capital_fraction=.30,
                        lookback_days=20, news_weight=None)
        valid = all(k in data and data[k] == v for k, v in expected.items())
    if not valid:
        raise ValueError("候选参数尚未通过实时策略回放验证，已停止，未使用其他策略替代")
    return data
