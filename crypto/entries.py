"""Entry conditions shared by historical fills and forward observations."""

from market import BAR, DAY


ENTRIES = ("Next open", "Continuation", "Pullback")
WAIT = {"Next open": 0, "Continuation": 1, "Pullback": 3}


def qualifies(mode, side, anchor, close, age):
    change = (1 if side == "Long" else -1) * (close / anchor - 1)
    if mode == "Next open":
        return age == 0
    if mode == "Continuation":
        return age == 1 and change > 0
    return 1 <= age <= 3 and -0.04 <= change <= -0.01


def entry_index(bars, signal_i, side, mode):
    anchor = bars[signal_i]
    for offset in range(WAIT[mode] + 1):
        i = signal_i + offset
        if i + 1 >= len(bars) or bars[i + 1].t != anchor.t + (offset + 1) * BAR:
            return None
        if qualifies(mode, side, anchor.c, bars[i].c, offset):
            return i + 1
    return None


def advance(book, scan, picks, closes):
    """Advance once per observed close. Missed closes invalidate pending confirmations."""
    end = scan["as_of"]
    if end <= book.get("last", 0):
        return
    book.setdefault("since", scan["observed"])
    alerts = book.setdefault("alerts", [])
    pending = book.get("pending", []) if book.get("last") == end - BAR else []

    def key(e):
        return (e["pool"], e["symbol"], e["side"])

    taken = {key(e) for e in alerts if e["exit_due"] > end}
    plans = {(p["pool"], p["side"]): p for p in picks}
    waiting = []

    def confirm(e):
        alerts.append(
            dict(
                e,
                confirmed=end,
                observed=scan["observed"],
                exit_due=end + e["days"] * DAY,
            )
        )
        taken.add(key(e))

    for e in pending:
        s = closes.get(e["symbol"])
        plan = plans.get((e["pool"], e["side"]))
        if (
            not s
            or s[1] > e["pool"]
            or not plan
            or (e["entry"], e["days"]) != (plan["entry"], plan["days"])
        ):
            continue
        age = (end - e["signal"]) // BAR
        if qualifies(e["entry"], e["side"], e["anchor"], s[0], age):
            confirm(e)
        elif age < WAIT[e["entry"]]:
            waiting.append(e)
            taken.add(key(e))
    for r in scan["rows"]:
        if r["stage"] != "Fresh":
            continue
        for cap in (50, 100):
            if r["rank"] > cap or (cap, r["symbol"], r["side"]) in taken:
                continue
            p = plans[cap, r["side"]]
            e = dict(
                pool=cap,
                symbol=r["symbol"],
                side=r["side"],
                signal=end,
                anchor=r["close"],
                first_seen=scan["observed"],
                score=r["score"],
                entry=p["entry"],
                days=p["days"],
            )
            if p["entry"] == "Next open":
                confirm(e)
            else:
                waiting.append(e)
    book.update(last=end, pending=waiting)
