"""On-demand crypto market and news lookup for the Still window."""

import json
import re
import sys
import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import urlopen

from market import MarketError, get
from cmc import lookup as cmc_lookup
import dex
from news import ALIASES, OUT, classify, scraper


def spot(path, **params):
    url = "https://api.binance.com/api/v3/" + path + "?" + urlencode(params)
    with urlopen(url, timeout=8) as response:
        return json.load(response)


def lookup(ticker):
    if ":" in ticker:
        return dex.lookup(ticker)
    base = ticker
    for suffix in ("USDT", "USDC", "USD"):
        if ticker.endswith(suffix) and ticker != suffix:
            base = ticker[: -len(suffix)]
            break
    contracts = [
        ticker if ticker.endswith("USDT") and ticker != "USDT" else base + "USDT"
    ]
    if base.isalpha():
        contracts.extend(("1000" + base + "USDT", "1000000" + base + "USDT"))
    for contract, exchange, fetch in [
        *((c, "Binance perpetual", get) for c in contracts),
        (base + "USDT", "Binance spot", spot),
        (base + "USDC", "Binance spot", spot),
    ]:
        try:
            rows = fetch("klines", symbol=contract, interval="1h", limit=169)
            if not rows:
                continue
            quote = fetch("ticker/24hr", symbol=contract)
            stamp = time.time()
            bars = [
                [r[0] // 1000, *map(float, r[1:5]), float(r[7])]
                for r in rows
                if r[6] < stamp * 1000
            ]
            return dict(
                coin=base,
                contract=contract,
                exchange=exchange,
                bars=bars,
                price=float(quote["lastPrice"]),
                move=float(quote["priceChangePercent"]),
                volume=float(quote["quoteVolume"]),
                observed=stamp,
            )
        except HTTPError as exc:
            if exc.code not in (400, 404):
                raise
        except MarketError as exc:
            if "HTTP 400" not in str(exc) and "HTTP 404" not in str(exc):
                raise
    rows = (
        json.loads((OUT / "cmc.json").read_text()).get("listings", {}).get("data", [])
        if (OUT / "cmc.json").exists()
        else []
    )
    matches = [
        row for row in rows if row["symbol"].upper() == base and row.get("price")
    ]
    return dex.lookup(base, matches[0]["price"] if len(matches) == 1 else None)


def history(contract, fetch):
    stamp = int(time.time() * 1000)
    cursor = stamp - 1830 * 86400000
    bars = []
    while cursor < stamp:
        rows = fetch(
            "klines",
            symbol=contract,
            interval="1d",
            startTime=cursor,
            endTime=stamp - 1,
            limit=1000,
        )
        if not rows:
            break
        bars.extend(
            [r[0] // 1000, *map(float, r[1:5]), float(r[7])]
            for r in rows
            if r[6] < stamp
        )
        following = rows[-1][0] + 86400000
        if following <= cursor:
            break
        cursor = following
        if len(rows) < 1000:
            break
    return dict(bars=bars, observed=stamp // 1000)


def search(ticker):
    short = re.compile(
        r"(?<!\w)\$?" + re.escape(ticker) + r"(?!\w)", re.I if len(ticker) >= 4 else 0
    )
    aliases = [alias for alias, coin in ALIASES.items() if coin == ticker]
    alias_pattern = (
        re.compile(r"\b(?:" + "|".join(map(re.escape, aliases)) + r")\b", re.I)
        if aliases
        else None
    )
    path = OUT / "news.json"
    data = json.loads(path.read_text()) if path.exists() else {"posts": []}
    posts = [
        p
        for p in data["posts"]
        if ticker in p["coins"]
        or short.search(p["text"])
        or (alias_pattern and alias_pattern.search(p["text"]))
    ]
    if scraper is None:
        return dict(
            posts=sorted(posts, key=lambda p: -p["posted"])[:40], note="Collected posts"
        )
    scraper.X_CASHTAG_QUERIES = [
        "($"
        + ticker
        + ' OR "'
        + ticker
        + ' crypto"'
        + "".join(' OR "' + name + '"' for name in aliases)
        + ") lang:en -filter:retweets"
    ]
    scraper._hot_cashtag_queries = lambda: []
    # Pulse logs progress to stdout. Keep the native bridge response as a single JSON document.
    from contextlib import redirect_stdout

    with redirect_stdout(sys.stderr):
        found, status = scraper.scrape_x_cashtags()
    by_id = {p["key"]: p for p in posts}
    for p in found:
        if not p["id"].isdigit():
            continue
        key = "X" + p["id"]
        by_id.setdefault(
            key,
            dict(
                key=key,
                source="X",
                posted=((int(p["id"]) >> 22) + 1288834974657) / 1000,
                text=p["title"],
                bias=classify(p["title"])[0],
                author="@" + p["permalink"].split("/")[3] if p["permalink"] else "X",
                url="https://x.com/i/status/" + p["id"],
            ),
        )
    return dict(
        posts=sorted(by_id.values(), key=lambda p: -p["posted"])[:40],
        note="X ticker search and collected Reddit posts"
        if status == "x_browser"
        else "Collected posts · X ticker search unavailable",
    )


if __name__ == "__main__":
    mode, ticker = sys.argv[1:3]
    allowed = (mode == "historyDex" and re.fullmatch(dex.POOL_KEY, ticker)) or (
        mode == "market"
        and re.fullmatch(r"[a-z0-9-]{1,40}:[A-Za-z0-9]{20,100}", ticker)
    )
    if not allowed and not re.fullmatch(r"[A-Z0-9]{1,24}", ticker):
        raise SystemExit("Invalid ticker")

    def metadata():
        contract, price = sys.argv[3:]
        return dict(cmc=cmc_lookup(ticker, contract, float(price)))

    operations = {
        "market": lambda: lookup(ticker),
        "news": lambda: search(ticker),
        "cmc": metadata,
        "historyPerp": lambda: history(ticker, get),
        "historySpot": lambda: history(ticker, spot),
        "historyDex": lambda: dict(bars=dex.candles(ticker, "day", pages=8)),
    }
    try:
        print(json.dumps(operations[mode](), allow_nan=False))
    except (ValueError, KeyError, OSError, MarketError) as exc:
        print(
            json.dumps(
                dict(
                    error="Market data temporarily unavailable."
                    if mode == "market"
                    else "Exchange history temporarily unavailable."
                    if mode.startswith("history")
                    else "Ticker news search temporarily unavailable."
                )
            )
        )
        print(type(exc).__name__, file=sys.stderr)
