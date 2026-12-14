"""Public GeckoTerminal spot candles keyed by pool and traded token."""

import json
import re
import time
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError

API = "https://api.geckoterminal.com/api/v2/"
DAY = 86400
POOL_KEY = r"[a-z0-9-]+:[A-Za-z0-9]{20,100}:(?:base|quote)"


def read(path, **params):
    url = API + path + ("?" + urlencode(params) if params else "")
    with urlopen(
        Request(url, headers={"Accept": "application/json"}), timeout=9
    ) as response:
        return json.load(response)["data"]


def candles(contract, resolution, pages=1):
    if not re.fullmatch(POOL_KEY, contract):
        raise ValueError("Invalid pool identifier")
    network, address, token = contract.split(":")
    interval = 3600 if resolution == "hour" else DAY
    now = int(time.time())
    cursor, rows = now, {}
    path = f"networks/{network}/pools/{address}/ohlcv/{resolution}"
    for i in range(pages):
        try:
            bars = read(
                path,
                currency="usd",
                token=token,
                limit=1000 if pages > 1 else 170,
                before_timestamp=cursor,
            )["attributes"]["ohlcv_list"]
        except HTTPError as exc:
            if rows and exc.code in (404, 429):
                break
            raise
        if not bars:
            break
        for bar in bars:
            if bar[0] + interval <= now:
                rows[bar[0]] = bar
        oldest = min(b[0] for b in bars)
        if oldest >= cursor or oldest <= now - DAY * 1830 or len(bars) < 2:
            break
        cursor = oldest - 1
        if i + 1 < pages:
            time.sleep(0.40)
    return [rows[t] for t in sorted(rows) if t >= now - DAY * 1830]


def lookup(query, reference_price=None):
    explicit = ":" in query
    network, _, address = query.partition(":")
    if explicit:
        if not re.fullmatch(r"[a-z0-9-]{1,40}:[A-Za-z0-9]{20,100}", query):
            return dict(error="Use network:token address, for example eth:0x…")
        rows = read(f"networks/{network}/tokens/{address}/pools")
    else:
        rows = read("search/pools", query=query)

    candidates = []
    for row in rows:
        attributes = row["attributes"]
        matched = []
        for token, symbol in zip(("base", "quote"), attributes["name"].split(" / ")):
            asset = row["relationships"][token + "_token"]["data"]["id"]
            symbol = symbol.split(" (")[0].upper()
            asset_address = asset.split("_", 1)[-1]
            same_address = (
                asset_address.lower() == address.lower()
                if address.startswith("0x")
                else asset_address == address
            )
            if (explicit and same_address) or (not explicit and symbol == query):
                matched.append((token, symbol, asset))
        if len(matched) != 1:
            continue
        token, symbol, asset = matched[0]
        pool_address = attributes["address"]
        chain = row["id"].removesuffix("_" + pool_address)
        price = float(attributes.get(token + "_token_price_usd") or 0)
        if price <= 0 or (
            reference_price and not 0.8 <= price / reference_price <= 1.2
        ):
            continue
        depth = float(attributes.get("reserve_in_usd") or 0)
        if depth <= 0:
            continue
        candidates.append(
            (depth, asset, symbol, token, chain, pool_address, price, attributes)
        )
    candidates.sort(key=lambda c: -c[0])
    if not candidates:
        return dict(
            error="No exchange or matching DEX pool found. Try network:token address."
        )
    depth, asset, symbol, token, chain, pool_address, price, attributes = candidates[0]
    if (
        not explicit
        and any(
            c[1].split("_", 1)[-1] != asset.split("_", 1)[-1] and c[0] >= depth * 0.25
            for c in candidates[1:]
        )
        and not reference_price
    ):
        return dict(
            error="Several tokens share this ticker. Enter its network:token address."
        )
    contract = f"{chain}:{pool_address}:{token}"
    bars = candles(contract, "hour")
    step = 3600
    if not bars:
        step = DAY
        bars = candles(contract, "day")[-7:]
    if not bars:
        return dict(error="This DEX pool has no closed candles yet.")
    move = attributes.get("price_change_percentage", {}).get("h24")
    if token == "quote" and move is not None:
        # The pool publishes base-token returns only; leave quote-token change unavailable.
        move = None
    return dict(
        coin=symbol,
        contract=contract,
        exchange="GeckoTerminal · " + chain,
        bars=bars,
        step=step,
        price=price,
        move=float(move) if move is not None else None,
        liquidity=depth,
        volume=float(attributes.get("volume_usd", {}).get("h24") or 0),
        observed=time.time(),
        market_link=f"https://www.geckoterminal.com/{chain}/pools/{quote(pool_address)}",
    )
