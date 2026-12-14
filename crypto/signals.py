"""Fixed research rules shared by discovery and chronological replay."""

from statistics import median

from market import BAR

LOOKBACK = 19                      # current close plus three days of history
HORIZON = 42                        # seven days at four hours per bar
MIN_TURNOVER = 5_000_000
THRESHOLD = 65
HISTORY_WEEKS = 8


def clamp(value):
    return max(0, min(1, value))


def pct(value, reference):
    return 100 * (value / reference - 1)


def tail_history(bars, side):
    """Completed, non-overlapping weeks ending before the signal candle opens."""
    by_time = {b.t: b for b in bars[:-1]}
    stop = bars[-1].t
    best_moves = []
    for _ in range(HISTORY_WEEKS):
        start = stop - HORIZON * BAR
        week = [by_time.get(t) for t in range(start, stop, BAR)]
        if all(week):
            entry = week[0].o
            if side == "Long":
                best_moves.append(pct(max(b.h for b in week), entry))
            else:
                best_moves.append(-pct(min(b.l for b in week), entry))
        stop = start
    return dict(weeks=len(best_moves), hit50=sum(m >= 50 for m in best_moves),
                hit80=sum(m >= 80 for m in best_moves), best=max(best_moves, default=None))


def evaluate(bars, btc):
    """btc maps candle open times to BTC closes. Caller supplies only closed bars."""
    if len(bars) < LOOKBACK:
        return None
    bars = bars[-LOOKBACK:]
    if bars[-1].t - bars[0].t != (LOOKBACK - 1) * BAR:
        return None
    b = bars[-1]
    btc_now, btc_then = btc.get(b.t), btc.get(bars[-7].t)
    turnover = sum(x.quote for x in bars[-6:])
    typical = median(x.quote for x in bars[:-1])
    if not btc_now or not btc_then or turnover < MIN_TURNOVER or typical <= 0 or b.quote <= 0:
        return None
    prior = bars[-13:-1]
    upper, lower = max(x.h for x in prior), min(x.l for x in prior)
    if upper <= lower:
        return None
    atr = median(max(x.h - x.l, abs(x.h - prev.c), abs(x.l - prev.c))
                 for prev, x in zip(bars[:-2], bars[1:-1]))
    if atr <= 0:
        return None
    day = pct(b.c, bars[-7].c)
    three_day = pct(b.c, bars[0].c)
    relative = day - pct(btc_now, btc_then)
    volume = b.quote / typical
    buy_share = sum(x.buy for x in bars[-2:]) / sum(x.quote for x in bars[-2:])
    position = (b.c - lower) / (upper - lower)

    def grade(sign):
        edge = position if sign == 1 else 1 - position
        impulse = sign * (b.c - bars[-4].c) / atr
        parts = {
            "48h range position": round(30 * clamp((edge - 0.5) / 0.5)),
            "24h strength vs BTC": round(25 * clamp(sign * relative / 8)),
            "12h price impulse": round(20 * clamp(impulse / 2.5)),
            "4h relative volume": round(15 * clamp((volume - 0.75) / 1.75)),
            "8h taker pressure": round(10 * clamp(sign * (buy_share - 0.5) / 0.10)),
        }
        score = sum(parts.values())
        qualified = score >= THRESHOLD and edge >= 0.75 and sign * relative > 0 and impulse > 0
        extended = sign * day >= 25 or sign * three_day >= 40
        return score, qualified, extended, parts

    long, short = grade(1), grade(-1)
    side, (score, qualified, extended, parts) = max(
        (("Long", long), ("Short", short)), key=lambda x: (x[1][1], x[1][0]))
    stage = "Watching"
    if qualified:
        stage = "Extended" if extended else "Fresh"
    return dict(side=side, score=score, stage=stage, parts=parts, close=b.c,
                day=day, three_day=three_day, relative=relative, volume=volume,
                turnover=turnover, buy_share=buy_share, upper=upper, lower=lower,
                beyond=b.c > upper if side == "Long" else b.c < lower)
