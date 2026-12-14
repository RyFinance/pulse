"""Daily discovery replay and local observation journal."""

import json, time, threading, statistics
from pathlib import Path
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import quote
import requests
import desk, discovery

ROOT = Path(__file__).resolve().parent
CACHE = ROOT / "cache" / "research"
CACHE.mkdir(parents=True, exist_ok=True)


def read(path, default):
    try:
        return json.loads(path.read_text())
    except (ValueError, OSError):
        return default


def save(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, allow_nan=False))
    tmp.replace(path)


def universe():
    s = read(ROOT / "rankings.json", {})
    n = desk.read("news", {})
    c = desk.read("scan", {})
    rows = discovery.discover(s, n, c)
    return {r["market"] + ":" + r["symbol"] for r in rows} | {"Stock:SPY", "Crypto:BTC"}


def date(t):
    return datetime.fromtimestamp(t, timezone.utc).date().isoformat()


def bars(k):
    market, s = k.split(":", 1)
    if not s.replace(".", "").replace("-", "").isalnum():
        return {}
    path = CACHE / (k + ".json")
    today = date(time.time())
    if path.exists() and date(path.stat().st_mtime) == today:
        return read(path, {})
    try:
        if market == "Stock":
            d = requests.get(
                "https://query1.finance.yahoo.com/v8/finance/chart/"
                + quote(s.replace(".", "-"))
                + "?interval=1d&range=2y",
                headers={"User-Agent": "Mozilla/5.0"},
                timeout=12,
            ).json()["chart"]["result"][0]
            q = d["indicators"]["quote"][0]
            data = {
                date(t): [o, c, v]
                for t, o, c, v in zip(
                    d["timestamp"], q["open"], q["close"], q["volume"]
                )
                if o and c and v is not None and date(t) < today
            }
        else:
            d = requests.get(
                "https://fapi.binance.com/fapi/v1/klines",
                params=dict(symbol=s + "USDT", interval="1d", limit=730),
                timeout=12,
            ).json()
            data = {
                date(x[0] / 1000): [float(x[1]), float(x[4]), float(x[5])]
                for x in d
                if date(x[0] / 1000) < today
            }
        if data:
            save(path, data)
        return data
    except (ValueError, IndexError, KeyError, TypeError, requests.RequestException):
        return {}


def load(keys):
    with ThreadPoolExecutor(5) as pool:
        return dict(zip(keys, pool.map(bars, keys)))


from collections import defaultdict
import re, traceback

SIGNALS = ["Volume spike", "Relative strength", "Early momentum", "Confluence"]
FAST = "Fast catalyst"
BASE = "All sessions"
REPORT = CACHE / "report.json"
JOURNAL = ROOT / "history" / "research" / "observations.json"


def detect(window, benchmark):
    closes = [x[1] for x in window]
    v = statistics.mean(x[2] for x in window[:-1])
    c = closes[-1]
    flags = []
    if v and window[-1][2] >= 2 * v:
        flags.append(SIGNALS[0])
    if benchmark is not None and c / closes[-6] - 1 >= benchmark + 0.04:
        flags.append(SIGNALS[1])
    if (
        c < max(closes[:-1])
        and c / closes[-3] > 1.02
        and c / closes[-3] > closes[-3] / closes[-5]
    ):
        flags.append(SIGNALS[2])
    if len(flags) >= 2:
        flags.append(SIGNALS[3])
    return flags


def outcome(data, i, target):
    if i >= len(data):
        return [None] * 4
    entry = data[i][0]
    ret = [
        round(100 * (data[i + n - 1][1] / entry - 1), 3) if i + n <= len(data) else None
        for n in (1, 7, 30)
    ]
    lead = next(
        (
            j
            for j in range(1, 8)
            if i + j <= len(data) and data[i + j - 1][1] / entry >= 1 + target
        ),
        None,
    )
    return ret + [lead]


def summary(name, events):
    def avg(a):
        return round(statistics.mean(a), 2) if a else None

    cols = [[x[j] for x in events if x[j] != None] for j in range(4)]
    return dict(
        signal=name,
        n=len(events),
        means=[avg(c) for c in cols[:3]],
        win=avg([100 * (v > 0) for v in cols[1]]),
        hit=avg([100 * (x[3] != None) for x in events if x[1] != None]),
        lead=statistics.median(cols[3]) if cols[3] else None,
        mature=len(cols[1]),
    )


def velocity(items, now):
    # Require two matching topic terms across distinct publisher IDs.
    topics = defaultdict(set)
    for source, stamp, text in items:
        if not source or not stamp or not 0 <= now - stamp <= 3600:
            continue
        terms = sorted(
            set(re.findall("[a-z]{5,}", text.lower()))
            - set(
                "about after stock stocks price today their could would shares market these".split()
            )
        )[:32]
        for i, a in enumerate(terms):
            for b in terms[:i]:
                topics[a, b].add(source.lower())
    return max(map(len, topics.values()), default=0)


def sources():
    out = {}
    for x in read(ROOT / "rankings.json", {}).get("results", []):
        items = []
        for h in x.get("headlines", []):
            try:
                items.append(
                    (
                        h.get("publisher"),
                        datetime.fromisoformat(h["published"]).timestamp(),
                        h["title"],
                    )
                )
            except (TypeError, KeyError, ValueError):
                pass
        out["Stock:" + x["ticker"]] = items
    for x in desk.read("news", {}).get("leads", []):
        out.setdefault("Crypto:" + x["coin"], []).extend(
            (h.get("author"), h.get("posted"), h.get("text", ""))
            for h in x.get("links", [])
        )
    return out


def observe(current, now):
    journal = read(JOURNAL, {})
    for key, items in sources().items():
        n = velocity(items, now)
        if n >= 2:
            current.setdefault(key, []).append(FAST)
    for key, flags in current.items():
        for flag in flags:
            ident = "|".join([date(now), key, flag])
            journal.setdefault(ident, [key, flag, now])
    JOURNAL.parent.mkdir(parents=True, exist_ok=True)
    save(JOURNAL, journal)
    return journal


def moves(values, signals, target, caught):
    # Start another episode only after the previous target close.
    floor = 20
    for i in range(21, len(values)):
        low = min(range(max(floor, i - 7), i), key=lambda j: values[j][1])
        if values[i][1] < values[low][1] * (1 + target):
            continue
        caught[BASE].append(0)
        first = {}
        for j in range(low, i):
            for f in signals.get(j, []):
                first.setdefault(f, i - j)
        if first:
            caught["Any"].append(max(first.values()))
        for f, n in first.items():
            caught[f].append(n)
        floor = i


def build():
    now = time.time()
    keys = universe()
    data = load(sorted(keys | {x[0] for x in read(JOURNAL, {}).values()}))
    current = {}
    report = {}
    history = []
    for market, bench, target in [
        ("Stock", "Stock:SPY", 0.05),
        ("Crypto", "Crypto:BTC", 0.1),
    ]:
        pool = defaultdict(list)
        caught = defaultdict(list)
        ref = data[bench]
        if not ref:
            raise ValueError("Missing benchmark " + bench)
        start = max(ref)
        count = 0
        missing = []
        for k in sorted(keys):
            if not k.startswith(market + ":") or k == bench:
                continue
            d = data[k]
            dates = sorted(d)
            values = [d[t] for t in dates]
            if len(dates) < 21 or dates[-1] != max(ref):
                missing.append(k)
                continue
            count += 1
            start = min(start, dates[20])
            signals = {}
            for i in range(20, len(dates)):
                t = dates[i]
                prev = dates[i - 5]
                if t not in ref or prev not in ref:
                    continue
                flags = detect(values[i - 20 : i + 1], ref[t][1] / ref[prev][1] - 1)
                signals[i] = flags
                if i == len(dates) - 1:
                    current[k] = flags
                result = outcome(values, i + 1, target)
                if flags:
                    history.append([t, k, ", ".join(flags), *result])
                if result[2] is None:
                    continue
                for flag in [BASE] + flags:
                    pool[flag].append(result)
            moves(values, signals, target, caught)
        report[market] = dict(
            episodes=len(caught[BASE]),
            catches={
                f: [len(caught[f]), statistics.median(caught[f]) if caught[f] else None]
                for f in ["Any"] + SIGNALS
            },
            start=start,
            end=max(ref),
            symbols=count,
            missing=missing,
            replay=[summary(f, pool[f]) for f in [BASE] + SIGNALS],
        )
    journal = observe(current, time.time())
    save(REPORT, dict(markets=report, current=current, updated=now))
    save(CACHE / "events.json", sorted(history, reverse=True))
    update_live(journal, data)


from bisect import bisect_right


def update_live(journal, data):
    pools = defaultdict(list)
    events = []
    for k, flag, stamp in journal.values():
        market = k.split(":")[0]
        d = data.get(k, {})
        days = sorted(d)
        i = bisect_right(days, date(stamp))
        result = outcome([d[t] for t in days], i, 0.05 if market == "Stock" else 0.1)
        pools[market, flag].append(result)
        events.append([date(stamp), k, flag, *result])
    save(
        CACHE / "live.json",
        dict(
            events=sorted(events, reverse=True),
            stats={
                m: [summary(f, pools[m, f]) for f in SIGNALS + [FAST]]
                for m in ["Stock", "Crypto"]
            },
        ),
    )


def enrich(rows):
    report = read(REPORT, {})
    for row in rows:
        k = row["market"] + ":" + row["symbol"]
        flags = report.get("current", {}).get(k, [])
        row["tags"].extend(flags)
        if flags:
            row["reasons"].insert(
                0,
                report["markets"][row["market"]]["end"]
                + " daily · "
                + ", ".join(flags),
            )
    return rows


def worker():
    while True:
        try:
            members = universe()
            build()
            for _ in range(11):
                time.sleep(300)
                if members != universe():
                    break
                report = read(REPORT, {})
                current = report["current"]
                for tags in current.values():
                    if FAST in tags:
                        tags.remove(FAST)
                journal = observe(current, time.time())
                save(REPORT, report)
                update_live(
                    journal,
                    {
                        k: read(CACHE / (k + ".json"), {})
                        for k in set(x[0] for x in journal.values())
                    },
                )
        except Exception:
            traceback.print_exc()
        time.sleep(300)


if __name__ == "__main__":
    build()
