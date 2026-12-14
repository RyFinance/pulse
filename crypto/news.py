"""Collect public posts via Pulse's configured read-only search adapters."""

import html
import os
from urllib.request import Request, urlopen
from urllib.error import HTTPError
import json
import re
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from news_desk import build_desk, markets
from cmc import refresh, resolve
from swing import OUT, atomic, save

ROOT = Path(__file__).resolve().parent
pulse = Path(os.environ.get("KEYFRAME_PULSE_DIR", ROOT.parent / "pulse"))
if (pulse / "scraper.py").is_file():
    sys.path.insert(0, str(pulse))
    import scraper
else:
    scraper = None

SUBS = "CryptoCurrency+CryptoMarkets+altcoin+defi+ethereum+solana+Bitcoin+CryptoCurrencyTrading+binance+ethfinance+SatoshiStreetBets"
RULES = {
    "Bearish": r"\b(?:hacked|hack|exploit(?:ed)?|drained|rug pull|delist(?:ing|ed|s)?|withdrawals? (?:paused|halted|frozen)|insolven\w*|bankruptcy|depeg\w*|token unlocks?|security breach|network outage|regulatory investigation|calls? for an investigation|revoke (?:its |the )?(?:conditional )?(?:bank )?charter)\b",
    "Bullish": r"\b(?:lists|listing|listed on|buybacks?|token burns?|mainnet launch(?:es)?|mainnet (?:is )?live|etf approv\w*|withdrawals? resumed|partnership announced)\b",
}
CAUTION = r"\b(?:rumou?r\w*|unconfirmed|denies|denied|fake|false|no|not|could|might|would|if|potential|possible|speculation)\b|\?"
ALIASES = {
    "bitcoin": "BTC",
    "ethereum": "ETH",
    "solana": "SOL",
    "world liberty financial": "WLFI",
    "mubarak": "MUBARAK",
    "dogecoin": "DOGE",
    "cardano": "ADA",
    "avalanche": "AVAX",
    "chainlink": "LINK",
    "hyperliquid": "HYPE",
    "sui": "SUI",
    "xrp": "XRP",
    "apecoin": "APE",
    "apechain": "APE",
}


def classify(text):
    matches = {k: re.findall(v, text, re.I) for k, v in RULES.items()}
    sides = [k for k, v in matches.items() if v]
    terms = sorted({t.lower() for items in matches.values() for t in items})
    bias = "Discussion"
    if sides:
        bias = (
            sides[0]
            if len(sides) == 1 and not re.search(CAUTION, text, re.I)
            else "Review"
        )
    return bias, terms


def symbols(text):
    found = {
        s.upper() for s in re.findall(r"(?<!\w)\$([a-zA-Z][a-zA-Z0-9]{1,17})\b", text)
    }
    found.update(
        sym
        for alias, sym in ALIASES.items()
        if re.search(r"\b" + alias + r"\b", text, re.I)
    )
    found.update(
        re.findall(
            r"\b(?:BTC|ETH|WLFI|SOL|BNB|DOGE|AVAX|ADA|XRP|SHIB|PEPE|LTC)\b", text
        )
    )
    return sorted(found)


def collect(source, movers):
    if source == "Reddit":
        # Public Reddit archive. Rotate communities without a Reddit login.
        subs = SUBS.split("+")
        group = [
            "CryptoCurrency",
            "CryptoMarkets",
            "altcoin",
            "defi",
            subs[4 + int(time.time() // 300) % (len(subs) - 4)],
        ]
        posts = []
        failed = []
        for sub in group:
            url = (
                "https://arctic-shift.photon-reddit.com/api/posts/search?subreddit="
                + sub
                + "&limit=35&sort=desc"
            )
            try:
                with urlopen(
                    Request(url, headers={"User-Agent": "CryptoSwing-news/1.0"}),
                    timeout=12,
                ) as response:
                    items = json.load(response)["data"]
                for row in items:
                    if row.get("removed_by_category") or row.get("selftext") in (
                        "[removed]",
                        "[deleted]",
                    ):
                        continue
                    post = (
                        dict(
                            id=str(row["id"]),
                            title=row.get("title", ""),
                            selftext=row.get("selftext") or "",
                            subreddit=row.get("subreddit", ""),
                            created_utc=float(row["created_utc"]),
                        )
                        if row.get("id")
                        else None
                    )
                    if post:
                        posts.append(post)
            except (OSError, ValueError, KeyError, TypeError):
                failed.append(sub)
            time.sleep(0.35)
        return posts, ("Partial coverage: " + ", ".join(failed) if failed else "")
    if scraper is None:
        return [], "Optional Pulse X adapter is not configured"
    scraper.X_CASHTAG_QUERIES = [
        "(crypto OR token OR protocol OR defi) (exploit OR hacked OR delisting OR unlock OR depeg OR outage) lang:en -filter:retweets",
        "(crypto OR token OR mainnet OR Binance OR Coinbase) (listing OR buyback OR launch OR approval OR burn) lang:en -filter:retweets",
        "(from:BinanceAnnouncements OR from:CoinbaseAssets OR from:PeckShieldAlert OR from:CertiKAlert OR from:CoinDesk) -filter:retweets",
        "($WLFI OR $MUBARAK"
        + "".join(" OR $" + s for s in movers[:8])
        + ") lang:en -filter:retweets",
    ]
    scraper._hot_cashtag_queries = lambda: []
    posts, status = scraper.scrape_x_cashtags()
    return posts, (
        "Pulse X login expired"
        if status == "expired"
        else "X search unavailable or empty"
    )


def render(data):
    template = (
        (ROOT / "news.html")
        .read_text()
        .replace("/*TENOR_CSS*/", (ROOT / "still-tenor.css").read_text())
        .replace("/*CHART_ENGINE*/", (ROOT / "still-chart.js").read_text())
    )
    atomic(
        OUT / "news.html",
        template.replace("/*PAYLOAD*/null", json.dumps(data).replace("<", "\\u003c")),
    )


def main():
    path = OUT / "news.json"
    old = json.loads(path.read_text()) if path.exists() else {}
    now = time.time()
    records = {
        e["key"]: e for e in old.get("posts", []) if e["posted"] >= now - 7 * 86400
    }
    status = old.get("status", {})
    try:
        market = markets()
    except Exception:
        market = {}
    moves = {coin: row["move"] for coin, row in market.items()}
    movers = sorted(
        (s for s in moves if abs(moves[s]) >= 10 and re.fullmatch("[A-Z0-9]+", s)),
        key=lambda s: -abs(moves[s]),
    )
    with ThreadPoolExecutor(2) as pool:
        tasks = {s: pool.submit(collect, s, movers) for s in ("Reddit", "X")}
        for source, task in tasks.items():
            try:
                posts, error = task.result()
            except Exception as exc:
                posts, error = (
                    [],
                    (
                        "HTTP " + str(exc.code)
                        if isinstance(exc, HTTPError)
                        else type(exc).__name__
                    ),
                )
            seen = 0
            for p in posts:
                pid = p["id"].removeprefix("t3_")
                if not re.fullmatch("[a-zA-Z0-9]+", pid):
                    continue
                stamp = p["created_utc"]
                if source == "X" and pid.isdigit():
                    stamp = ((int(pid) >> 22) + 1288834974657) / 1000
                if not now - 7 * 86400 <= stamp <= time.time() + 30:
                    continue
                seen += 1
                key = source + pid
                title = html.unescape(p["title"])
                body = html.unescape(p["selftext"]) if source == "Reddit" else ""
                text = (title + " " + body).strip()[:1500]
                bias, terms = classify(text)
                author = (
                    ("r/" + p["subreddit"])
                    if source == "Reddit"
                    else ("@" + p["permalink"].split("/")[3] if p["permalink"] else "X")
                )
                url = (
                    "https://www.reddit.com/comments/"
                    if source == "Reddit"
                    else "https://x.com/i/status/"
                ) + pid
                records[key] = dict(
                    key=key,
                    source=source,
                    author=author,
                    url=url,
                    posted=stamp,
                    first=records.get(key, {}).get("first", time.time()),
                    text=text,
                    bias=bias,
                    terms=terms,
                    coins=symbols(text),
                )
            status[source] = dict(
                count=seen,
                error=(error if source == "Reddit" else "")
                if seen
                else error or "No recent posts",
                last=time.time() if seen else status.get(source, {}).get("last"),
            )
            print(source, status[source], flush=True)
    news_posts = sorted(records.values(), key=lambda e: -e["posted"])[:6000]
    for post in news_posts:
        post["bias"], post["terms"] = classify(post["text"])
        post["coins"] = symbols(post["text"])
    cmc = refresh()
    desk = build_desk(news_posts, market, time.time())
    cmc_rows = cmc.get("listings", {}).get("data", [])
    for row in desk["leads"]:
        row["cmc"] = resolve(cmc_rows, row["coin"], row["contract"], row["price"])
    data = dict(
        updated=time.time(),
        market_at=now,
        status=status,
        moves=moves,
        posts=news_posts,
        cmc=cmc,
        **desk,
    )
    save(path, data)
    if (ROOT / "news.html").exists():
        render(data)


if __name__ == "__main__":
    main()
