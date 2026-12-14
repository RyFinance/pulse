"""Rank recent news using observable evidence and attach public perpetual candles."""

from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
import re

from market import MarketError, get, universe

HOUR = 3600
REFERENCE_ACCOUNTS = {
    "@binanceannouncements",
    "@coinbaseassets",
    "@peckshieldalert",
    "@certikalert",
    "@coindesk",
    "@cointelegraph",
    "@lookonchain",
}


def markets():
    active = set(universe()) | {"BTCUSDT"}
    rows = {}
    for item in get("ticker/24hr"):
        contract = item["symbol"]
        if contract not in active:
            continue
        coin = re.sub(r"^100(?:0000|0)(?=[A-Z])", "", contract[:-4])
        if coin not in rows or contract == coin + "USDT":
            rows[coin] = dict(
                contract=contract,
                move=float(item["priceChangePercent"]),
                price=float(item["lastPrice"]),
                volume=float(item["quoteVolume"]),
            )
    return rows


def chart(contract, now):
    rows = get(
        "klines", symbol=contract, interval="1h", endTime=int(now * 1000), limit=169
    )
    return [
        [r[0] // 1000, *map(float, r[1:5]), float(r[7])]
        for r in rows
        if r[6] < now * 1000
    ]


def build_desk(posts, market, now):
    groups = defaultdict(list)
    for post in posts:
        if (
            post["bias"] not in ("Bullish", "Bearish")
            or not 0 <= now - post["posted"] <= 36 * HOUR
        ):
            continue
        mentioned = [c for c in post["coins"] if c in market]
        if len(mentioned) != 1 or market[mentioned[0]]["volume"] < 2_000_000:
            continue
        # Group by the first matched phrase so similarly timed unrelated events stay apart.
        terms = post["terms"]
        event = next(
            (
                label
                for pattern, label in (
                    ("hack|exploit|drain|breach", "Security incident"),
                    ("delist", "Delisting"),
                    ("depeg|withdrawal|insolven|bankrupt", "Financial stress"),
                    ("listing|listed|^lists$", "Listing"),
                    ("unlock", "Token unlock"),
                    ("investigat|charter", "Regulatory action"),
                    ("outage", "Network outage"),
                    ("buyback|burn", "Supply reduction"),
                    ("mainnet", "Mainnet launch"),
                )
                if re.search(pattern, " ".join(terms))
            ),
            terms[0].capitalize(),
        )
        groups[mentioned[0], post["bias"], event].append(post)

    leads = []
    for (coin, bias, event), reports in groups.items():
        quote = market[coin]
        best = sorted(
            reports,
            key=lambda p: (p["author"].lower() not in REFERENCE_ACCOUNTS, -p["posted"]),
        )
        primary = best[0]
        age = (now - primary["posted"]) / HOUR
        newer_reports = [
            p for p in reports if abs(p["posted"] - primary["posted"]) <= 18 * HOUR
        ]
        authors = len({(p["source"], p["author"].lower()) for p in newer_reports})
        aligned = quote["move"] * (1 if bias == "Bullish" else -1)
        points = {
            "Event": 30
            if event
            in (
                "Security incident",
                "Delisting",
                "Financial stress",
                "Listing",
                "Regulatory action",
            )
            else 18,
            "Recency": round(max(0, 25 - age)),
            "Source": 18 if primary["author"].lower() in REFERENCE_ACCOUNTS else 0,
            "Additional accounts": min(12, 4 * (authors - 1)),
            "Liquidity": 10 if quote["volume"] >= 10_000_000 else 5,
            "Price agreement": 10
            if 3 <= aligned <= 15
            else 4
            if 0 < aligned <= 25
            else -10
            if aligned > 25 or aligned < -5
            else 0,
        }
        links = {}
        for post in best:
            if abs(post["posted"] - primary["posted"]) <= 18 * HOUR:
                links.setdefault((post["source"], post["author"].lower()), post)
        leads.append(
            dict(
                coin=coin,
                bias=bias,
                event=event,
                score=min(100, sum(points.values())),
                points=points,
                authors=authors,
                primary=primary,
                links=list(links.values())[:5],
                aligned=aligned,
                **quote,
            )
        )
    leads.sort(key=lambda row: (-row["score"], -row["primary"]["posted"], row["coin"]))
    leads = leads[:16]
    charts = {}

    def fetch(contract):
        try:
            return contract, chart(contract, now)
        except (MarketError, OSError, ValueError, KeyError):
            return contract, []

    with ThreadPoolExecutor(max_workers=5) as pool:
        charts.update(pool.map(fetch, dict.fromkeys(row["contract"] for row in leads)))

    for row in leads:
        bars = charts[row["contract"]]
        prior = [b for b in bars if b[0] + HOUR <= row["primary"]["posted"]]
        # Avoid implying an event reference price outside the observed candle coverage.
        ref = (
            prior[-1]
            if prior and row["primary"]["posted"] - prior[-1][0] <= 2 * HOUR
            else None
        )
        row["reaction"] = 100 * (row["price"] / ref[4] - 1) if ref else None
    return dict(leads=leads, charts=charts)
