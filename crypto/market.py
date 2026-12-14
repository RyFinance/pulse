"""Public Binance USD-M four-hour contract candles. All times are milliseconds UTC."""

import json
import math
import socket
from http.client import IncompleteRead, RemoteDisconnected
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen

BAR = 4 * 60 * 60 * 1000
DAY = 6 * BAR
ROOT = "https://fapi.binance.com/fapi/v1/"


def utc(stamp):
    return datetime.fromtimestamp(stamp / 1000, timezone.utc).strftime("%Y-%m-%d %H:%M UTC")


class MarketError(Exception):
    pass


class RateLimited(MarketError):
    pass


def get(path, **params):
    url = ROOT + path + ("?" + urlencode(params) if params else "")
    request = Request(url, headers={"User-Agent": "CryptoSwing/1.0"})
    for attempt in range(3):
        try:
            with urlopen(request, timeout=15) as res:
                return json.load(res)
        except HTTPError as exc:
            if exc.code in (418, 429):
                raise RateLimited(f"Exchange rate limit (HTTP {exc.code}). Retry later.") from exc
            if exc.code < 500 or attempt == 2:
                raise MarketError(f"{params.get('symbol', path)}: HTTP {exc.code}") from exc
        except (URLError, TimeoutError, socket.timeout, IncompleteRead, RemoteDisconnected, ValueError) as exc:
            if attempt == 2:
                raise MarketError(f"{path}: {exc}") from exc
        time.sleep(1 + attempt)


def universe():
    return sorted(s["symbol"] for s in get("exchangeInfo")["symbols"]
                  if s["contractType"] == "PERPETUAL" and s["quoteAsset"] == "USDT"
                  and s["status"] == "TRADING" and s["underlyingType"] == "COIN"
                  and s["symbol"] != "BTCUSDT")


@dataclass(frozen=True)
class Candle:
    t: int
    o: float
    h: float
    l: float
    c: float
    quote: float
    buy: float


def candles(symbol, start, end, fetch=None):
    """Fetch the half-open interval [start, end), dropping open/malformed bars."""
    fetch = fetch or get
    result = []
    cursor = start
    while cursor < end:
        limit = min(499, (end - cursor + BAR - 1) // BAR)
        rows = fetch("klines", symbol=symbol, interval="4h", startTime=cursor,
                   endTime=end - 1, limit=limit)
        if not rows:
            break
        for row in rows:
            t = int(row[0])
            if not cursor <= t < end or t % BAR or int(row[6]) != t + BAR - 1 or t + BAR > end:
                continue
            b = Candle(t, *(float(row[i]) for i in (1, 2, 3, 4, 7, 10)))
            if (all(math.isfinite(n) for n in (b.o, b.h, b.l, b.c, b.quote, b.buy))
                    and 0 < b.l <= min(b.o, b.c) <= max(b.o, b.c) <= b.h
                    and 0 <= b.buy <= b.quote and (not result or t > result[-1].t)):
                result.append(b)
        following = int(rows[-1][0]) + BAR
        if following <= cursor:
            raise MarketError(f"{symbol}: candle pagination did not advance")
        cursor = following
        if len(rows) < limit:
            break
    return result
