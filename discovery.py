"""Cross-market discovery over completed local snapshots."""

from datetime import datetime
from math import isfinite
from bisect import bisect_left, bisect_right


def number(x):
    return x if isinstance(x, (int, float)) and isfinite(x) else None


def discover(stocks, news, scan):
    try:
        stock_time = datetime.fromisoformat(
            stocks["generated_at"].replace("Z", "+00:00")
        ).timestamp()
    except (KeyError, ValueError, AttributeError):
        stock_time = None
    rows = []
    for x in stocks.get("results", []):
        d = x.get("discovery") or {}
        reasons = [f"{s['label']} {s['value']}" for s in x.get("strengths", [])[:4]]
        change = number(x.get("rank_change"))
        if change and change > 0:
            reasons.insert(0, f"Up {change} ranking places")
        tags = [
            k
            for k, v in [
                ("New", x.get("new")),
                ("Rising", change and change > 0),
                ("Catalyst", d.get("news") or d.get("social")),
                ("Diamond", x.get("diamond")),
            ]
            if v
        ]
        move = number((x.get("perf") or {}).get("r1d"))
        rows.append(
            dict(
                market="Stock",
                symbol=x["ticker"],
                name=x.get("name"),
                group=x.get("sector"),
                score=number(x.get("score")),
                price=number(x.get("price")),
                move=move * 100 if move is not None else None,
                signal=x.get("tier"),
                tags=tags,
                reasons=reasons,
                risks=x.get("cautions", [])[:4],
                stamp=stock_time,
            )
        )
    coins = {}
    for x in scan.get("rows", []):
        symbol = x["symbol"].removesuffix("USDT")
        coins[symbol] = dict(
            market="Crypto",
            symbol=symbol,
            name=x["symbol"],
            group="Perpetual",
            price=number(x.get("close")),
            move=number(x.get("day")),
            score=number(x.get("score")),
            stamp=(scan.get("as_of") or 0) / 1000,
            signal=x.get("side"),
            tags=["Swing", x["stage"]],
            reasons=[f"{k} · {v} pts" for k, v in x.get("parts", {}).items()],
            risks=[] if x["stage"] == "Fresh" else [x["stage"] + " setup"],
            contract=x["symbol"],
        )
    for x in sorted(
        news.get("leads", []), key=lambda x: x.get("score", 0), reverse=True
    ):
        symbol = x["coin"]
        r = coins.setdefault(
            symbol,
            dict(
                market="Crypto",
                symbol=symbol,
                name=(x.get("cmc") or {}).get("name") or symbol,
                group="Catalyst",
                price=number(x.get("price")),
                move=number(x.get("move")),
                score=number(x.get("score")),
                stamp=news.get("updated"),
                signal=x.get("bias"),
                tags=[],
                reasons=[],
                risks=[],
            ),
        )
        if "Catalyst" in r["tags"]:
            continue
        r["tags"].append("Catalyst")
        r["eventTime"] = (x.get("primary") or {}).get("posted") or news.get("updated")
        r["reasons"].insert(
            0, f"{x.get('event')} · {x.get('bias')} · {x.get('score')} pts"
        )
        if x.get("authors", 0) < 2:
            r["risks"].append("Single source")
        if "Swing" in r["tags"]:
            match = (r["signal"], x.get("bias")) in [
                ("Long", "Bullish"),
                ("Short", "Bearish"),
            ]
            r["tags"].append("Aligned" if match else "Conflict")
            if not match:
                r["risks"].append("Catalyst opposes swing")
    rows.extend(coins.values())
    for market in ("Stock", "Crypto"):
        group = [r for r in rows if r["market"] == market and r["score"] is not None]
        scores = sorted(r["score"] for r in group)
        for r in group:
            mid = (
                bisect_left(scores, r["score"]) + bisect_right(scores, r["score"]) - 1
            ) / 2
            r["percentile"] = (
                round(100 * mid / (len(scores) - 1), 1) if len(scores) > 1 else None
            )
    return rows
