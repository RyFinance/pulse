"""Reproducible research basket and cached public contract/funding histories."""

import csv
import gzip
import io
import zipfile
from datetime import datetime, timezone, timedelta
from urllib.parse import quote
import threading
import json
import math
import os
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from urllib.error import HTTPError, URLError

from urllib.request import Request, urlopen


from market import BAR, DAY, Candle, candles, get, MarketError
from bisect import bisect_left
from urllib.parse import urlencode
from xml.etree import ElementTree
from replay import midnight


CACHE = Path(__file__).resolve().parent / "output" / "research-cache"
START = midnight("2021-12-27")
END = midnight("2026-12-02")
S3 = "https://s3-ap-northeast-1.amazonaws.com/data.binance.vision"
PREFIX = "data/futures/um/monthly/klines/"


def request(url, method="GET"):
    for i in range(4):
        try:
            with urlopen(Request(url, method=method), timeout=20) as response:
                return response.read()
        except HTTPError as exc:
            if exc.code == 404:
                return None
            if exc.code < 500 or i == 3:
                raise
        except (OSError, URLError):
            if i == 3:
                raise
        time.sleep(i + 1)


_lock = threading.Lock()
_next = {}


def paced_get(path, **params):
    with _lock:
        now = time.monotonic()
        slot = max(now, _next.get(path, now))
        _next[path] = slot + (0.75 if path == "fundingRate" else 0.12)
    time.sleep(max(0, slot - time.monotonic()))
    return get(path, **params)


def rates(sym, start, end):
    items = []
    cursor = start
    while cursor < end:
        rows = paced_get(
            "fundingRate", symbol=sym, startTime=cursor, endTime=end - 1, limit=1000
        )
        if not rows:
            break
        for r in rows:
            ts, rate = int(r["fundingTime"]), float(r["fundingRate"])
            mark = float(r.get("markPrice") or 0)
            if not math.isfinite(rate) or not math.isfinite(mark) or mark < 0:
                raise ValueError(f"Invalid funding row for {sym}")
            items.append((ts // 1000 * 1000, rate, mark))
        following = int(rows[-1]["fundingTime"]) + 1
        if following <= cursor:
            raise ValueError(f"Funding history did not advance for {sym}")
        cursor = following
        if len(rows) < 1000:
            break
    if any(a[0] >= b[0] for a, b in zip(items, items[1:])):
        raise ValueError(f"Funding history out of order for {sym}")
    return items


def archive(sym, start, end):
    """Recover retired contracts from immutable monthly UM klines and funding files."""
    month = datetime.fromtimestamp(start / 1000, timezone.utc).replace(
        day=1, hour=0, minute=0
    )
    months = []
    while month.timestamp() * 1000 < end:
        months.append(month.strftime("%Y-%m"))
        month = (month.replace(day=28) + timedelta(days=4)).replace(day=1)

    def rows(path):
        raw = request(
            "https://data.binance.vision/data/futures/um/monthly/" + quote(path)
        )
        if raw is None:
            return []
        with zipfile.ZipFile(io.BytesIO(raw)) as z:
            with z.open(z.namelist()[0]) as file:
                return [
                    r
                    for r in csv.reader(io.TextIOWrapper(file))
                    if r and r[0].isdigit()
                ]

    def read_month(m):
        bars, funding = [], []
        for r in rows(f"klines/{sym}/4h/{sym}-4h-{m}.zip"):
            t = int(r[0])
            if start <= t < end and t % BAR == 0 and int(r[6]) == t + BAR - 1:
                b = Candle(t, *(float(r[i]) for i in (1, 2, 3, 4, 7, 10)))
                if (
                    0 < b.l <= min(b.o, b.c) <= max(b.o, b.c) <= b.h
                    and 0 <= b.buy <= b.quote
                ):
                    bars.append(b)
        if bars:
            funding = [
                (int(r[0]) // 1000 * 1000, float(r[2]), 0.0)
                for r in rows(f"fundingRate/{sym}/{sym}-fundingRate-{m}.zip")
                if start <= int(r[0]) < end
            ]
        return bars, funding

    bars, funding = [], []
    with ThreadPoolExecutor(max_workers=3) as pool:
        for chunk, settled in pool.map(read_month, months):
            bars.extend(chunk)
            funding.extend(settled)
    return bars, funding


def load(sym, start=START, end=END):
    CACHE.mkdir(parents=True, exist_ok=True)
    path = CACHE / f"{sym}-{start}-{end}.json.gz"
    checked = path.with_suffix(".archive-checked")
    if path.exists():
        with gzip.open(path, "rt") as f:
            raw, funding = json.load(f)
        if raw or checked.exists():
            return [Candle(*b) for b in raw], funding
        bars = []
    else:
        try:
            bars = candles(sym, start, end, paced_get)
            funding = (
                rates(sym, bars[0].t, bars[-1].t + BAR)
                if bars and sym != "BTCUSDT"
                else []
            )
        except MarketError as exc:
            if "HTTP 400" not in str(exc):
                raise
            bars = []
    checked_archive = not bars
    if checked_archive:
        bars, funding = archive(sym, start, end)
    store_history(path, bars, funding)
    if checked_archive:
        checked.touch()
    return bars, funding


def store_history(path, bars, funding):
    fd, tmp = tempfile.mkstemp(dir=CACHE)
    os.close(fd)
    try:
        with gzip.open(tmp, "wt", compresslevel=3) as f:
            json.dump(
                ([list(vars(b).values()) for b in bars], funding),
                f,
                separators=(",", ":"),
            )
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def jobs(pool):
    from market_pool import spans

    result = {"BTCUSDT": (START, END)}
    for sym, (first, last) in spans(pool).items():
        if first < END:
            result[sym] = (max(START, first - 8 * DAY), min(END, last + 15 * DAY))
    return result


def archive_inventory(tasks):
    path = CACHE / "archive-coverage.json"
    if path.exists():
        saved = json.loads(path.read_text())
        if set(tasks) <= set(saved):
            return saved

    def get_months(item):
        sym, (a, b) = item
        query = urlencode({"prefix": f"{PREFIX}{sym}/4h/{sym}-4h-", "max-keys": 1000})
        root = ElementTree.fromstring(request(S3 + "?" + query))
        spans = []
        for node in root.findall("{*}Contents/{*}Key"):
            if not node.text.endswith(".zip"):
                continue
            month = node.text[-11:-4]
            start = datetime.fromisoformat(month + "-01").replace(tzinfo=timezone.utc)
            stop = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
            left, right = (
                max(a, int(start.timestamp() * 1000)),
                min(b, int(stop.timestamp() * 1000)),
            )
            if left < right:
                spans.append((month, left, right))
        return sym, spans

    with ThreadPoolExecutor(max_workers=6) as pool:
        inventory = dict(pool.map(get_months, tasks.items()))
    path.write_text(json.dumps(inventory))
    return inventory


def audited(sym, bounds, inventory):
    bars, funding = load(sym, *bounds)
    path = CACHE / f"{sym}-{bounds[0]}-{bounds[1]}.json.gz"
    marker = path.with_suffix(".audited")
    if marker.exists():
        return bars, funding
    stamps = [b.t for b in bars]
    pays = [r[0] for r in funding]
    bar_by_t = {b.t: b for b in bars}
    funding_by_t = {r[0]: r for r in funding}
    changed = False
    for month, left, right in inventory[sym]:
        a, b = bisect_left(stamps, left), bisect_left(stamps, right)
        f, g = bisect_left(pays, left), bisect_left(pays, right)
        missing_rates = (
            sym != "BTCUSDT"
            and b > a
            and (
                g == f
                or pays[f] - stamps[a] > 8 * 3600000 + 60000
                or stamps[b - 1] - pays[g - 1] > 8 * 3600000 + 60000
                or any(
                    y - x > 8 * 3600000 + 60000
                    for x, y in zip(pays[f : g - 1], pays[f + 1 : g])
                )
            )
        )
        if b - a >= (right - left) // BAR and not missing_rates:
            continue
        old_bars, old_rates = archive(sym, left, right)
        for bar in old_bars:
            if bar.t not in bar_by_t:
                bar_by_t[bar.t] = bar
                changed = True
        for row in old_rates:
            if row[0] not in funding_by_t:
                funding_by_t[row[0]] = row
                changed = True
    if changed:
        bars = [bar_by_t[t] for t in sorted(bar_by_t)]
        funding = [funding_by_t[t] for t in sorted(funding_by_t)]
        store_history(path, bars, funding)
    marker.touch()
    return bars, funding


if __name__ == "__main__":
    from market_pool import build

    pool = build()
    tasks = jobs(pool)
    print(
        f"{len(pool)} months, {len(tasks) - 1} distinct matching contract symbols",
        flush=True,
    )
    with ThreadPoolExecutor(max_workers=10) as workers:
        pending = {
            workers.submit(load, sym, *bounds): sym for sym, bounds in tasks.items()
        }
        for future in as_completed(pending):
            sym = pending[future]
            try:
                bars, funding = future.result()
                print(sym, len(bars), len(funding), flush=True)
            except Exception as exc:
                print("ERROR", sym, type(exc).__name__, exc, flush=True)
