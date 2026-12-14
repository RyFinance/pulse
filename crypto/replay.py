"""Event study on a specified symbol list using the same rules as the live scan."""

from datetime import date, datetime, timezone

from market import BAR, DAY, candles, utc
from signals import HORIZON, LOOKBACK, evaluate, pct


def midnight(day):
    return int(datetime.combine(date.fromisoformat(day), datetime.min.time(),
                                tzinfo=timezone.utc).timestamp() * 1000)


def outcome(side, future, start):
    valid = []
    for index, bar in enumerate(future[:HORIZON]):
        if bar.t != start + index * BAR:
            break
        valid.append(bar)
    result = {"bars": len(valid), "complete": len(valid) == HORIZON}
    if not valid:
        return result
    entry = valid[0].o
    sign = 1 if side == "Long" else -1
    best = max(sign * pct(x.h if sign == 1 else x.l, entry) for x in valid)
    adverse = max(-sign * pct(x.l if sign == 1 else x.h, entry) for x in valid)
    return dict(result, entry=entry, best=best, adverse=adverse,
                end=sign * pct(valid[-1].c, entry))


def replay_symbol(symbol, bars, btc, start, stop):
    alerts, controls = [], []
    next_alert = {"Long": 0, "Short": 0}
    next_control = 0
    eligible = 0
    for i, bar in enumerate(bars):
        decision = bar.t + BAR
        if not start <= decision < stop:
            continue
        signal = evaluate(bars[max(0, i + 1 - LOOKBACK):i + 1], btc)
        if signal is None:
            continue
        eligible += 1
        future = bars[i + 1:i + HORIZON + 1]
        if decision >= next_control:
            for side in ("Long", "Short"):
                controls.append(dict(symbol=symbol, side=side, time=decision,
                                     **outcome(side, future, decision)))
            next_control = decision + HORIZON * BAR
        side = signal["side"]
        if signal["stage"] != "Fresh" or decision < next_alert[side]:
            continue
        alerts.append(dict(symbol=symbol, side=side, time=decision, score=signal["score"],
                           day=signal["day"], **outcome(side, future, decision)))
        next_alert[side] = decision + HORIZON * BAR
    return eligible, alerts, controls


def study(symbols, start_date, last_date, now):
    start = midnight(start_date)
    stop = midnight(last_date) + DAY
    if start >= stop or start > now:
        raise ValueError("Choose an ordered UTC date range starting in the past.")
    floor = start - LOOKBACK * BAR
    end = min(stop + HORIZON * BAR, now // BAR * BAR)
    history = candles("BTCUSDT", floor, end)
    if not history:
        raise ValueError("BTC benchmark history unavailable for this window.")
    btc = {b.t: b.c for b in history}
    alerts, controls, coverage = [], [], {}
    for symbol in symbols:
        bars = candles(symbol, floor, end)
        eligible, events, base = replay_symbol(symbol, bars, btc, start, stop)
        coverage[symbol] = eligible
        alerts.extend(events)
        controls.extend(base)
    return dict(symbols=symbols, start=start_date, last=last_date, coverage=coverage,
                alerts=sorted(alerts, key=lambda x: (x["time"], x["symbol"])), controls=controls,
                measured_through=utc(end))


def totals(events):
    completed = [e for e in events if e["complete"]]
    return {"total": len(events), "complete": len(completed),
            "hit50": sum(e["best"] >= 50 for e in completed),
            "hit80": sum(e["best"] >= 80 for e in completed)}
