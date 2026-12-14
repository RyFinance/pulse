"""Monthly rank membership using the last Sunday snapshot before each month."""

import json
import re
from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta, datetime, timezone
from urllib.parse import urlencode
from xml.etree import ElementTree

from research_data import CACHE, PREFIX, S3, request
from replay import midnight


def snapshot(month):
    # Last Sunday strictly before the first day of the month.
    sunday = month - timedelta(days=month.weekday() + 1)
    folder = CACHE / "ranks"
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / (str(sunday) + ".json")
    if path.exists():
        return json.loads(path.read_text())
    html = request(
        "https://coinmarketcap.com/historical/" + sunday.strftime("%Y%m%d") + "/"
    )
    raw = re.search(rb'<script[^>]*id="__NEXT_DATA__"[^>]*>(.*?)</script>', html, re.S)
    props = json.loads(raw[1])["props"]
    if props["pageProps"]["dateWithHyphens"] != str(sunday):
        raise ValueError(f"Wrong snapshot for {sunday}")
    coins = json.loads(props["initialState"])["cryptocurrency"]["listingHistorical"][
        "data"
    ]
    rows = [
        dict(
            id=c["id"],
            name=c["name"],
            symbol=c["symbol"],
            rank=c["cmcRank"],
            price=(c.get("quote") or c.get("quotes")),
            stable="stablecoin" in (c.get("tags") or []),
        )
        for c in coins
        if 1 <= c["cmcRank"] <= 100
    ]
    for row in rows:
        quotes = row.pop("price")
        row["price"] = (
            next((q["price"] for q in quotes if q.get("name") == "USD"), None)
            if isinstance(quotes, list)
            else (quotes or {}).get("USD", {}).get("price")
        )
    if sorted(r["rank"] for r in rows) != list(range(1, 101)):
        raise ValueError(f"Incomplete ranks for {sunday}")
    path.write_text(json.dumps(rows))
    return rows


def all_contracts():
    prefixes, marker = set(), ""
    while True:
        params = dict(prefix=PREFIX, delimiter="/", marker=marker)
        root = ElementTree.fromstring(request(S3 + "?" + urlencode(params)))
        prefixes.update(
            e.text.rstrip("/").split("/")[-1]
            for e in root.findall("{*}CommonPrefixes/{*}Prefix")
        )
        if root.findtext("{*}IsTruncated") != "true":
            return {s[:-4] for s in prefixes if s.endswith("USDT") and "_" not in s}
        marker = root.findtext("{*}NextMarker")


def match(row, contracts):
    sym = row["symbol"].upper()
    if row["id"] == 1 or row["stable"]:
        return []
    # Terra Classic and Terra 2.0 used the same LUNA ticker in different eras.
    if row["id"] == 4172:
        names = ["LUNC", "1000LUNC"] if sym == "LUNC" else ["LUNA"]
    elif row["id"] == 20314:
        names = ["LUNA2"]
    elif row["id"] in {1720, 28298, 14101, 11156}:
        names = [
            {1720: "IOTA", 28298: "BEAMX", 14101: "RONIN", 11156: "DYDX"}[row["id"]]
        ]
    else:
        names = [sym, "1000" + sym, "1000000" + sym]
    return [s + "USDT" for s in names if s in contracts]


def build():
    path = CACHE / "pool-202201-202612-v2.json"
    if path.exists():
        return json.loads(path.read_text())
    months = [date(y, m, 1) for y in range(2022, 2027) for m in range(1, 13)]
    contracts = all_contracts()
    result = {}
    with ThreadPoolExecutor(max_workers=5) as pool:
        for month, rows in zip(months, pool.map(snapshot, months)):
            ranks = {}
            for row in rows:
                for sym in match(row, contracts):
                    if sym in ranks:
                        raise ValueError(f"Ambiguous ticker {sym} {month}")
                    units = 1
                    base = sym[:-4]
                    if base != row["symbol"].upper():
                        units = (
                            1_000_000
                            if base.startswith("1000000")
                            else 1000
                            if base.startswith("1000")
                            else 1
                        )
                    ranks[sym] = [row["rank"], row["id"], row["price"], units]
            result[str(month)] = ranks
    path.write_text(json.dumps(result))
    return result


def spans(pool):
    result = {}
    for month, rows in pool.items():
        start = midnight(month)
        following = (
            date.fromisoformat(month).replace(day=28) + timedelta(days=4)
        ).replace(day=1)
        for sym in rows:
            result.setdefault(sym, []).append((start, midnight(str(following))))
    return {
        sym: (min(x[0] for x in periods), max(x[1] for x in periods))
        for sym, periods in result.items()
    }


def live_pool(end, symbols):
    month = datetime.fromtimestamp(end / 1000, timezone.utc).date().replace(day=1)
    contracts = {s[:-4] for s in symbols}
    ranks = {}
    for row in snapshot(month):
        for sym in match(row, contracts):
            ranks[sym] = min(ranks.get(sym, 101), row["rank"])
    source = month - timedelta(days=month.weekday() + 1)
    return ranks, str(source)
