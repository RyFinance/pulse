"""Chronological entry/hold comparison on lagged top-50 and top-100 ranks."""

import bisect
import csv
import gzip
import os
import tempfile
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED
from datetime import datetime, timedelta, timezone
from pathlib import Path
from statistics import mean, median

from market import BAR, DAY, utc
from market_pool import build
from replay import midnight
from research_data import CACHE, END, jobs, audited, archive_inventory
from signals import LOOKBACK, evaluate
from swing import OUT, publish

from entries import ENTRIES, entry_index

HOLDS = (1, 3, 7, 14)
PERIODS = (
    ("Training", midnight("2022-01-01"), midnight("2025-01-01")),
    ("Validation", midnight("2025-01-01"), midnight("2026-01-01")),
    ("Test", midnight("2026-01-01"), END),
)
FEE = 0.0005
SLIP = 0.0003
MAX_GAP = 8 * 3600 * 1000 + 60000
BASE = "Weekly baseline"


def trade_costs(sign, raw_entry, raw_exit, funding_cash):
    entry = raw_entry * (1 + sign * SLIP)
    exit_price = raw_exit * (1 - sign * SLIP)
    gross = sign * (raw_exit / raw_entry - 1) * 100
    funding = -sign * funding_cash / entry * 100
    net = (
        100 * (sign * (exit_price - entry) - FEE * (entry + exit_price)) / entry
        + funding
    )
    return gross, net, funding


class History:
    def __init__(self, bars, funding, ended=False):
        self.bars = bars
        self.ended = ended
        by_time = {b.t: b.o for b in bars}
        self.times, self.sums, self.proxies, self.bad = [], [0.0], [0], [0]
        for stamp, rate, mark in funding:
            # The exchange records settlements a few ms after the hour.
            rounded = round(stamp / 60000) * 60000
            proxy = not mark
            mark = mark or by_time.get(rounded // BAR * BAR, 0)
            self.times.append(rounded)
            self.sums.append(self.sums[-1] + rate * mark)
            self.proxies.append(self.proxies[-1] + int(proxy))
            self.bad.append(self.bad[-1] + int(mark <= 0))
        self.gaps = [b for a, b in zip(self.times, self.times[1:]) if b - a > MAX_GAP]
        self.breaks = [
            i for i in range(1, len(bars)) if bars[i].t != bars[i - 1].t + BAR
        ]

    def settle(self, idx, days, side):
        bars = self.bars
        if bars[idx].quote <= 0:
            return None
        target = idx + days * 6
        truncated = target >= len(bars)
        if truncated and not self.ended:
            return None
        last = min(target, len(bars) - 1)
        gap = bisect.bisect_right(self.breaks, idx)
        if gap < len(self.breaks) and self.breaks[gap] <= last:
            return None
        if bars[last].quote <= 0:
            return None
        start = bars[idx].t
        stop = bars[last].t + (BAR - 1 if truncated else 0)
        end_price = bars[last].c if truncated else bars[last].o
        a, b = (
            bisect.bisect_right(self.times, start),
            bisect.bisect_right(self.times, stop),
        )
        # Missing funding observations must never silently become zero cash flows.
        if b == a:
            if (
                stop - start > MAX_GAP
                or not self.times
                or start < self.times[0] - MAX_GAP
                or stop > self.times[-1] + MAX_GAP
            ):
                return None
        else:
            gap_i = bisect.bisect_right(self.gaps, self.times[a])
            if (
                self.times[a] - start > MAX_GAP
                or stop - self.times[b - 1] > MAX_GAP
                or self.bad[b] != self.bad[a]
                or (gap_i < len(self.gaps) and self.gaps[gap_i] <= self.times[b - 1])
            ):
                return None
        sign = 1 if side == "Long" else -1
        gross, net, funding = trade_costs(
            sign, bars[idx].o, end_price, self.sums[b] - self.sums[a]
        )
        return (stop, gross, net, funding, self.proxies[b] - self.proxies[a], truncated)


def checked_ranks(sym, bars, pool, issues):
    """Cross-check ticker identity against the contemporaneous Sunday quote."""
    prices = {b.t + BAR: b.c for b in bars}
    ranks = {}
    for month, members in pool.items():
        if sym not in members:
            continue
        rank, coin_id, price, units = members[sym]
        first = datetime.fromisoformat(month).replace(tzinfo=timezone.utc)
        quote_at = first - timedelta(days=first.weekday())
        observed = prices.get(int(quote_at.timestamp() * 1000))
        # Units on Binance's 1000-token contracts differ from CMC's quote.
        if price and observed and not 0.55 <= observed / (price * units) <= 1.8:
            issues.append([sym, month, coin_id, "contract/coin price mismatch"])
            continue
        ranks[month] = rank
    return ranks


def simulate(sym, history, btc, ranks, counts, writer, dropped):
    bars = history.bars
    month_cache = {}

    def rank_at(t):
        day = t // DAY
        if day not in month_cache:
            key = datetime.fromtimestamp(t / 1000, timezone.utc).strftime("%Y-%m-01")
            month_cache[day] = ranks.get(key, 101)
        return month_cache[day]

    for period, begin, end in PERIODS:
        busy = {}
        for i, bar in enumerate(bars):
            t = bar.t + BAR
            # All variants receive the same potential signal dates; positions mature inside each split.
            if t < begin or t > end - 14 * DAY - 3 * BAR or i + 1 >= len(bars):
                continue
            rank = rank_at(t)
            if rank > 100 or bars[i + 1].t != t:
                continue
            sig = evaluate(bars[max(0, i - LOOKBACK + 1) : i + 1], btc)
            if sig is None:
                continue
            fills = {}
            for cap in (50, 100):
                if rank > cap:
                    continue
                sides_modes = [(side, BASE) for side in ("Long", "Short")]
                if sig["stage"] == "Fresh":
                    sides_modes.extend((sig["side"], m) for m in ENTRIES)
                for side, mode in sides_modes:
                    for hold in HOLDS:
                        key = (cap, period, side, mode, hold)
                        if t < busy.get(key, 0):
                            continue
                        if (side, mode) not in fills:
                            fills[side, mode] = entry_index(
                                bars, i, side, "Next open" if mode == BASE else mode
                            )
                        idx = fills[side, mode]
                        if idx is None:
                            # Pending confirmations reserve this side until the decision expires.
                            busy[key] = t + (3 if mode == "Pullback" else 1) * BAR
                            continue
                        entry = bars[idx].t
                        if rank_at(entry) > cap:
                            busy[key] = entry
                            continue
                        busy[key] = entry + max(7 if mode == BASE else 0, hold) * DAY
                        cachekey = (idx, hold, side)
                        if cachekey not in fills:
                            fills[cachekey] = history.settle(idx, hold, side)
                        trade = fills[cachekey]
                        if trade is None:
                            dropped[key] += 1
                            continue
                        exit_at, gross, net, funding, proxies, truncated = trade
                        counts[key].append(net)
                        writer.writerow(
                            [
                                cap,
                                period,
                                sym,
                                rank,
                                side,
                                mode,
                                hold,
                                utc(t),
                                utc(entry),
                                utc(exit_at),
                                round(gross, 7),
                                round(funding, 7),
                                round(net, 7),
                                proxies,
                                int(truncated),
                            ]
                        )


def stats(values):
    if not values:
        return dict(
            n=0, avg=None, median=None, win=None, worst=None, hit50=0, loss100=0
        )
    return dict(
        n=len(values),
        avg=mean(values),
        median=median(values),
        win=100 * sum(v > 0 for v in values) / len(values),
        worst=min(values),
        hit50=sum(v >= 50 for v in values),
        loss100=sum(v <= -100 for v in values),
    )


def summarize(counts, dropped):
    board = []
    for cap in (50, 100):
        for side in ("Long", "Short"):
            for mode in (*ENTRIES, BASE):
                for days in HOLDS:
                    row = dict(pool=cap, side=side, entry=mode, days=days)
                    for period, _, _ in PERIODS:
                        key = (cap, period, side, mode, days)
                        row[period] = dict(stats(counts[key]), unpriced=dropped[key])
                    combined = [
                        v
                        for period, _, _ in PERIODS
                        for v in counts[cap, period, side, mode, days]
                    ]
                    row["All"] = dict(
                        stats(combined),
                        unpriced=sum(
                            row[period]["unpriced"] for period, _, _ in PERIODS
                        ),
                    )
                    board.append(row)
    picks = []
    for cap in (50, 100):
        for side in ("Long", "Short"):
            valid = [
                r
                for r in board
                if r["pool"] == cap
                and r["side"] == side
                and r["entry"] != BASE
                and r["Training"]["n"] >= 100
                and r["Validation"]["n"] >= 30
            ]
            top = sorted(valid, key=lambda r: r["Training"]["avg"], reverse=True)[:3]
            if top:
                picks.append(max(top, key=lambda r: r["Validation"]["avg"]))
    return board, picks


def histories(tasks, inventory):
    """Bound concurrent I/O and decoded history memory while running the grid."""

    def available(item):
        sym, (a, b) = item
        return not (CACHE / f"{sym}-{a}-{b}.json.gz").exists(), sym

    queue = iter(sorted(tasks.items(), key=available))
    with ThreadPoolExecutor(max_workers=7) as pool:
        pending = {}

        def submit():
            item = next(queue, None)
            if item:
                sym, bounds = item
                pending[pool.submit(audited, sym, bounds, inventory)] = item

        for _ in range(7):
            submit()
        while pending:
            ready, _ = wait(pending, return_when=FIRST_COMPLETED)
            for future in ready:
                sym, bounds = pending.pop(future)
                bars, funding = future.result()
                submit()
                yield sym, bounds, bars, funding


def main():
    pool = build()
    tasks = jobs(pool)
    inventory = archive_inventory(tasks)
    btc = {b.t: b.c for b in audited("BTCUSDT", tasks.pop("BTCUSDT"), inventory)[0]}
    counts, dropped, issues, coverage = defaultdict(list), Counter(), [], {}
    fd, tmp = tempfile.mkstemp(dir=OUT)
    os.close(fd)
    try:
        with gzip.open(tmp, "wt", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(
                "pool period symbol rank side entry_rule hold_days signal_utc entry_utc exit_utc gross_pct funding_pct net_pct mark_proxies early_end".split()
            )
            for number, (sym, bounds, bars, funding) in enumerate(
                histories(tasks, inventory), 1
            ):
                if number % 25 == 0:
                    print(
                        f"Evaluated {number}/{len(tasks)} contract histories",
                        flush=True,
                    )
                ranks = checked_ranks(sym, bars, pool, issues)
                coverage[sym] = dict(
                    bars=len(bars), funding=len(funding), rank_months=len(ranks)
                )
                if bars:
                    ended = bars[-1].t + BAR < bounds[1] - DAY
                    simulate(
                        sym,
                        History(bars, funding, ended),
                        btc,
                        ranks,
                        counts,
                        writer,
                        dropped,
                    )
        board, picks = summarize(counts, dropped)
        if len(picks) != 4:
            raise ValueError("Insufficient training or validation coverage")
        os.replace(tmp, OUT / "backtest-trades.csv.gz")
        report = dict(
            start="2022-01-01",
            through=utc(END),
            board=board,
            picks=picks,
            coverage=coverage,
            exclusions=issues,
            fee_bps=FEE * 10000,
            slippage_bps=SLIP * 10000,
            histories_with_data=sum(
                bool(c["bars"] and c["funding"]) for c in coverage.values()
            ),
        )
        publish("performance", report)
        for p in picks:
            print(p["pool"], p["side"], p["entry"], p["days"], p["Test"])
    finally:
        Path(tmp).unlink(missing_ok=True)


if __name__ == "__main__":
    main()
