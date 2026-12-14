"""Local Pulse routes for the Keyframe engines. Keep their workers isolated."""
import json
import subprocess
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent
CRYPTO = ROOT / "crypto"
OUT = CRYPTO / "output"
JOBS = {"crypto": ["news.py"], "swing": ["swing.py","scan"]}
lock = threading.Lock()
states = dict.fromkeys(JOBS, "idle")
slots = threading.BoundedSemaphore(4)


def read(name, default):
    path = OUT / (name + ".json")
    return json.loads(path.read_text()) if path.exists() else default


def payload(obj):
    return json.dumps(obj, allow_nan=False).replace("<", r"\u003c")


def page(route):
    html = template(route)
    if route in ("/equities","/swing","/crypto"):
        html=html.replace("</style>",'</style><link rel="stylesheet" href="/panels.css">',1)
    return html


def template(route):
    if route == "/equities":
        return (ROOT / "dashboard.html").read_text()
    if route == "/crypto":
        data = read("news", {"posts": [], "leads": [], "updated": 0, "status": {}})
        return ((CRYPTO / "news.html").read_text()
                .replace("/*TENOR_CSS*/", (CRYPTO / "still-tenor.css").read_text())
                .replace("/*CHART_ENGINE*/", (CRYPTO / "still-chart.js").read_text())
                .replace("/*PAYLOAD*/null", payload(data)))
    if route == "/swing":
        data = {k: read(k,None) for k in ("scan","examples","replay","performance")}
        return (CRYPTO / "dashboard.html").read_text().replace('type="application/json">null<',
                'type="application/json">' + payload(data) + '<', 1).replace('href="news.html"', 'href="/crypto"')
    return (ROOT / "desk.html").read_text()


def refresh(name):
    with lock:
        if states[name] == "running":
            return
        states[name] = "running"

    def execute():
        result = "failed"
        try:
            subprocess.run([sys.executable, *JOBS[name]], cwd=CRYPTO, timeout=900, check=True)
            result = "ready"
        except (OSError, subprocess.SubprocessError):
            pass
        finally:
            with lock:
                states[name] = result
    threading.Thread(target=execute, daemon=True).start()


def lookup(data):
    mode, ticker = data["mode"], data["ticker"]
    if mode not in ("market","news","cmc","historySpot","historyPerp","historyDex"):
        raise ValueError()
    args = [mode,ticker]
    if mode == "cmc":
        args.extend([data["contract"],data["price"]])
    if not all(isinstance(x,str) and 0<len(x)<=160 for x in args):
        raise ValueError()
    if not slots.acquire(False):
        return {"error":"Lookups busy. Retry shortly."}
    try:
        result = subprocess.run([sys.executable,"ticker_lookup.py",*args],cwd=CRYPTO,
            capture_output=True,check=True,timeout=65)
        return json.loads(result.stdout)
    finally:
        slots.release()


def highlights():
    """Keep scores in their own markets. A catalyst score isn't a company rating."""
    rows = []
    path = ROOT / "rankings.json"
    equities = json.loads(path.read_text()) if path.exists() else {}
    news = read("news", {})
    for market, feed, symbol, detail in (
        ("equities", equities.get("results", []), "ticker", "tier"),
        ("crypto", news.get("leads", []), "coin", "bias"),
    ):
        for row in feed[:5]:
            rows.append(dict(market=market, symbol=row[symbol], score=row.get("score"), detail=row.get(detail)))
    return rows
