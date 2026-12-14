"""Launch with python3 swing.py scan, examples, replay, or watch."""

import argparse
import fcntl
import json
import os
import re
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Event

from entries import advance
from market_pool import live_pool
from market import BAR, MarketError, RateLimited, candles, get, universe, utc
from replay import study, totals
from signals import HISTORY_WEEKS, HORIZON, evaluate, tail_history

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "output"


def atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False) as f:
        f.write(data)
    try:
        os.replace(f.name, path)
    finally:
        Path(f.name).unlink(missing_ok=True)


def save(path, data):
    atomic(path, json.dumps(data, ensure_ascii=False, allow_nan=False, separators=(",", ":")))


def dashboard():
    content = {}
    for name in ("scan", "examples", "replay", "performance"):
        path = OUT / (name + ".json")
        if path.exists():
            content[name] = json.loads(path.read_text())
    data = json.dumps(content, allow_nan=False).replace("<", "\\u003c")
    template = (ROOT / "dashboard.html").read_text()
    atomic(OUT / "index.html", template.replace('id="payload" type="application/json">null<', 'id="payload" type="application/json">' + data + "<", 1))


def publish(name, result):
    OUT.mkdir(exist_ok=True)
    with (OUT / ".publish.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = OUT / (name + ".json")
        if name == "scan":
            if path.exists() and json.loads(path.read_text())["as_of"] > result["as_of"]:
                return
            closes = result.pop("contract_closes", {})
            perf = OUT / "performance.json"
            if perf.exists() and closes:
                book_path = OUT / "forward-entries.json"
                book = json.loads(book_path.read_text()) if book_path.exists() else {}
                advance(book, result, json.loads(perf.read_text())["picks"], closes)
                save(book_path, book)
                result["forward"] = dict(since=book["since"], pending=book["pending"],
                                         active=[e for e in book["alerts"] if e["exit_due"]>result["as_of"]])
            save(OUT / "history" / f"{result['as_of']}-{result['observed']}.json", result)
        save(path, result)
        dashboard()


def scan():
    now = int(get("time")["serverTime"])
    end = now // BAR * BAR
    start = end - (HISTORY_WEEKS * HORIZON + 1) * BAR
    btc = {b.t: b.c for b in candles("BTCUSDT", start, end)}
    if end - BAR not in btc or end - 7 * BAR not in btc:
        raise MarketError("Latest closed BTC benchmark is missing.")
    market = universe()
    ranks, rank_date = live_pool(end, market)
    symbols = sorted(ranks)
    if not symbols:
        raise MarketError("No active top-100 crypto contracts returned.")
    abort = Event()

    def inspect(symbol):
        if abort.is_set():
            raise RateLimited("Exchange rate limit.")
        try:
            bars = candles(symbol, start, end)
        except RateLimited:
            abort.set()
            raise
        except MarketError as exc:
            return symbol, None, None, str(exc)
        if not bars or bars[-1].t != end - BAR:
            return symbol, None, None, "Missing latest candle"
        signal = evaluate(bars, btc)
        if signal:
            signal.update(symbol=symbol, rank=ranks[symbol], chart=[[b.t + BAR, b.c] for b in bars[-HORIZON:]],
                          tails=tail_history(bars, signal["side"]))
        return symbol, signal, bars[-1].c, None

    signals, errors, closes = [], {}, {}
    print(f"Scanning {len(symbols)} perpetuals at {utc(end)} …", flush=True)
    with ThreadPoolExecutor(max_workers=6) as pool:
        for symbol, signal, close, error in pool.map(inspect, symbols):
            if close is not None:
                closes[symbol] = (close, ranks[symbol])
            if error:
                errors[symbol] = error
            elif signal:
                signals.append(signal)
    if len(errors) == len(symbols):
        raise MarketError("No contract histories available.")
    signals.sort(key=lambda s: (-s["score"], s["symbol"]))
    completed = int(time.time() * 1000)
    result = dict(as_of=end, observed=completed, contracts=len(symbols), eligible=len(signals),
                  contract_closes=closes, rank_date=rank_date, active_market=len(market), top50_contracts=sum(v<=50 for v in ranks.values()),
                  excluded=len(symbols) - len(signals) - len(errors), errors=errors, rows=signals)
    # A snapshot records when the scan actually observed the market.
    publish("scan", result)
    fresh = [s for s in signals if s["stage"] == "Fresh"]
    print(f"{len(signals)} eligible · {len(errors)} unavailable · {len(fresh)} fresh setups")
    for side in ("Long", "Short"):
        print(side, ", ".join(f"{s['symbol']} ({s['score']})" for s in fresh if s["side"] == side) or "—")
    print(OUT / "index.html", flush=True)
    return end


def show_study(result):
    print(f"{', '.join(result['symbols'])} | {result['start']} to {result['last']} UTC")
    for side in ("Long", "Short"):
        for group in ("alerts", "controls"):
            stat = totals([e for e in result[group] if e["side"] == side])
            print(f"  {side} {group}: {stat['complete']}/{stat['total']} complete, "
                  f"50% touched {stat['hit50']}, 80% touched {stat['hit80']}")
    for e in result["alerts"]:
        move = f"best {e['best']:.1f}%, adverse {e['adverse']:.1f}%" if e["bars"] else "awaiting next bar"
        print(f"  {utc(e['time'])}  {e['symbol']} {e['side']} {e['score']}: {move} ({e['bars']}/42 bars)")


def symbols_arg(text):
    symbols = list(dict.fromkeys(s.strip().upper() for s in text.split(",")))
    if not all(re.fullmatch(r"[\w]{1,35}USDT", s) and s != "BTCUSDT" for s in symbols):
        raise argparse.ArgumentTypeError("Use comma-separated USDT contract symbols. BTCUSDT is the benchmark.")
    return symbols


def main():
    parser = argparse.ArgumentParser(description="Scan crypto perpetuals for directional seven-day moves.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("scan", help="Refresh the local dashboard once")
    commands.add_parser("watch", help="Scan now and after each UTC four-hour close")
    commands.add_parser("backtest", help="Run the historical top-50 and top-100 entry/hold grid")
    commands.add_parser("examples", help="Replay the MUBARAK and WLFI case windows")
    run = commands.add_parser("replay", help="Study a specified universe and UTC dates")
    run.add_argument("--symbols", required=True, type=symbols_arg)
    run.add_argument("--from", dest="start", required=True, metavar="YYYY-MM-DD")
    run.add_argument("--through", required=True, metavar="YYYY-MM-DD")
    run.add_argument("--out", type=Path, help="Write the full event and baseline data as JSON")
    args = parser.parse_args()
    if args.command == "watch":
        last_close = None
        while True:
            boundary = (int(time.time()) - 30) * 1000 // BAR * BAR
            if last_close != boundary:
                try:
                    last_close = scan()
                except (MarketError, OSError) as exc:
                    print(f"Scan failed: {exc}. Retrying in five minutes.", file=sys.stderr, flush=True)
                    time.sleep(300)
                    continue
            time.sleep(30)
    elif args.command == "backtest":
        from backtest import main as run_backtest
        run_backtest()
    elif args.command == "scan":
        scan()
    else:
        now = int(get("time")["serverTime"])
        if args.command == "replay":
            report = study(args.symbols, args.start, args.through, now)
            show_study(report)
            if args.out:
                save(args.out, report)
            publish("replay", report)
        else:
            reports = [study(["MUBARAKUSDT"], "2025-03-24", "2025-03-31", now),
                       study(["WLFIUSDT"], "2026-11-24", "2026-11-30", now)]
            for report in reports:
                show_study(report)
            publish("examples", reports)


if __name__ == "__main__":
    try:
        main()
    except (MarketError, OSError, ValueError) as exc:
        sys.exit(str(exc))
    except KeyboardInterrupt:
        sys.exit(130)
