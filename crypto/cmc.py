"""CoinMarketCap keyless metadata with independent refresh and stale fallback."""

import json
import math
import re
import time
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from swing import OUT, save

ROOT = "https://pro-api.coinmarketcap.com/public-api/"
REFRESH = 15 * 60
READ_RETRY = 5 * 60


def get_data(path, **params):
    url = ROOT + path + ("?" + urlencode(params) if params else "")
    request = Request(
        url, headers={"Accept": "application/json", "User-Agent": "Still/1.0"}
    )
    with urlopen(request, timeout=12) as response:
        envelope = json.load(response)
    if str(envelope["status"].get("error_code", 0)) != "0":
        raise ValueError("CoinMarketCap request failed")
    return envelope["data"]


def usd(row):
    quote = row["quote"]
    return (
        quote["USD"]
        if isinstance(quote, dict)
        else next(q for q in quote if q["symbol"] == "USD")
    )


def compact(row):
    quote = usd(row)
    circ, total = (
        row.get("circulating_supply"),
        row.get("max_supply") or row.get("total_supply"),
    )
    return dict(
        id=row["id"],
        symbol=row["symbol"],
        name=row["name"],
        slug=row["slug"],
        rank=row.get("cmc_rank"),
        cap=quote.get("market_cap"),
        fdv=quote.get("fully_diluted_market_cap"),
        move=quote.get("percent_change_24h"),
        week=quote.get("percent_change_7d"),
        volume=quote.get("volume_24h"),
        price=quote.get("price"),
        float_pct=100 * circ / total if circ and total and 0 < circ <= total else None,
        updated=quote.get("last_updated"),
    )


def context():
    globals_ = get_data("v1/global-metrics/quotes/latest", convert="USD")
    quote = usd(globals_)
    return dict(
        cap=quote.get("total_market_cap"),
        volume=quote.get("total_volume_24h"),
        change=quote.get("total_market_cap_yesterday_percentage_change"),
        btc=globals_.get("btc_dominance"),
        updated=globals_.get("last_updated"),
    )


def ranked():
    return [
        compact(r)
        for r in get_data(
            "v3/cryptocurrency/listings/latest", limit=1000, convert="USD"
        )
    ]


def website_page(page):
    request = Request(
        f"https://coinmarketcap.com/?page={page}", headers={"User-Agent": "Still/1.0"}
    )
    with urlopen(request, timeout=10) as response:
        html = response.read()
    match = re.search(
        rb'<script[^>]*id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S
    )
    if not match:
        raise ValueError("Listing page layout changed")
    props = json.loads(match[1])["props"]
    query = next(
        q
        for q in props["dehydratedState"]["queries"]
        if q["queryKey"][:2] == ["homepage-data", page]
    )
    rows = query["state"]["data"]["data"]["listing"]["cryptoCurrencyList"]
    result = []
    for row in rows:
        quote = next((q for q in row.get("quotes", []) if q.get("name") == "USD"), None)
        if not quote:
            continue
        record = dict(
            row,
            cmc_rank=row.get("cmcRank"),
            circulating_supply=row.get("circulatingSupply"),
            total_supply=row.get("totalSupply"),
            max_supply=row.get("maxSupply"),
            quote={
                "USD": dict(
                    price=quote.get("price"),
                    market_cap=quote.get("marketCap"),
                    fully_diluted_market_cap=quote.get("fullyDilluttedMarketCap"),
                    volume_24h=quote.get("volume24h"),
                    percent_change_24h=quote.get("percentChange24h"),
                    percent_change_7d=quote.get("percentChange7d"),
                    last_updated=quote.get("lastUpdated"),
                )
            },
        )
        result.append(compact(record))
    return result


def website_listings():
    rows = []
    for page in range(1, 11):
        try:
            rows.extend(website_page(page))
        except (OSError, ValueError, KeyError, StopIteration):
            break
    if not rows:
        raise ValueError("Website listings unavailable")
    return list({row["id"]: row for row in rows}.values())


def refresh(force=False):
    path = OUT / "cmc.json"
    try:
        state = json.loads(path.read_text()) if path.exists() else {}
    except (OSError, ValueError):
        state = {}
    now = time.time()
    jobs = dict(
        listings=ranked,
        market=context,
        mood=lambda: get_data("v3/fear-and-greed/latest"),
    )
    with ThreadPoolExecutor(max_workers=3) as pool:
        pending = {
            key: pool.submit(func)
            for key, func in jobs.items()
            if force
            or now - state.get(key, {}).get("checked", 0)
            >= (READ_RETRY if state.get(key, {}).get("error") else REFRESH)
        }
        for key, task in pending.items():
            previous = state.get(key, {})
            try:
                result = task.result()
                if not result:
                    raise ValueError("Empty response")
                state[key] = dict(checked=now, fetched=now, data=result)
            except (OSError, ValueError, KeyError, TypeError, StopIteration):
                if key == "listings" and not previous.get("data"):
                    try:
                        state[key] = dict(
                            checked=now,
                            fetched=now,
                            data=website_listings(),
                            source="website fallback",
                        )
                        continue
                    except (OSError, ValueError):
                        pass
                state[key] = dict(
                    previous,
                    checked=now,
                    error="Refresh unavailable; showing last successful data if available",
                )
    if pending:
        save(path, state)
    return state


def resolve(rows, symbol, contract, price):
    """Confirm a single plausible CMC record against the exchange's unit-adjusted price."""
    prefix = re.fullmatch(r"(1000000|1000)(.+)", contract.removesuffix("USDT"))
    multiplier = int(prefix[1]) if prefix and prefix[2] == symbol else 1
    if not price or price <= 0:
        return None
    candidates = sorted(
        (abs(math.log(row["price"] * multiplier / price)), row["id"], row)
        for row in rows
        if row["symbol"].upper() == symbol and row.get("price") and row["price"] > 0
    )
    if not candidates or candidates[0][0] > math.log(1.18):
        return None
    if len(candidates) > 1 and candidates[1][0] - candidates[0][0] < math.log(1.12):
        return None
    return candidates[0][2]


def lookup(symbol, contract, price):
    path = OUT / "cmc.json"
    rows = []
    try:
        state = json.loads(path.read_text()) if path.exists() else {}
        rows = state.get("listings", {}).get("data", [])
        match = resolve(rows, symbol, contract, price)
        if match:
            return match
        # Direct quotes expose alternative projects sharing the ticker.
        live = [
            compact(r)
            for r in get_data(
                "v3/cryptocurrency/quotes/latest", symbol=symbol, convert="USD"
            )
        ]
        return resolve(live, symbol, contract, price)
    except (OSError, ValueError, KeyError, TypeError, StopIteration):
        return resolve(rows, symbol, contract, price)
