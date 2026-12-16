import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

from fractions import Fraction

MAX_POS = 4
MAX_ORDERS = 16
SLIPPAGE_BPS = 300

CAPITAL = 0
MIN_NOTIONAL = 0
SYMBOLS = []
_initialized = False

closes = {}
records = {}
pending = {}
filled_count = 0
cid_counter = 0
consec_losses = 0
throttle_until = -1


def _to_int(value, default=0):
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _sub(d, key):
    v = d.get(key) if isinstance(d, dict) else None
    return v if isinstance(v, dict) else {}


def _init(state):
    global CAPITAL, MIN_NOTIONAL, SYMBOLS, _initialized
    hello = getattr(state, "hello", None)
    if not isinstance(hello, dict) or not hello:
        return  # hello not delivered yet; retry on the next batch
    CAPITAL = _to_int(_sub(hello, "capital").get("quote_units"), 0)
    MIN_NOTIONAL = _to_int(_sub(hello, "fees").get("min_notional_quote_units"), 0)
    symbols = []
    for entry in hello.get("symbols") or []:
        if isinstance(entry, dict):
            entry = entry.get("symbol")
        if isinstance(entry, str) and entry:
            symbols.append(entry)
    SYMBOLS = sorted(symbols)
    _initialized = True


def _close(state, sym):
    try:
        value = state.close(sym)
    except Exception:
        return None
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _room(state, sym):
    try:
        return _to_int(state.weight_room(sym), 0)
    except Exception:
        return 0


def _qty(position):
    value = getattr(position, "qty", None)
    if value is None and isinstance(position, dict):
        value = position.get("qty")
    return _to_int(value, 0)


def _has_pending(sym, side):
    for p in pending.values():
        if p.get("symbol") == sym and p.get("side") == side:
            return True
    return False


def on_batch(state, batch):
    global filled_count, cid_counter, consec_losses, throttle_until
    if not _initialized:
        _init(state)
    if not isinstance(batch, dict):
        batch = {}
    positions = state.positions if isinstance(getattr(state, "positions", None), dict) else {}
    scored = _to_int(getattr(state, "seq", 0), 0) - _to_int(getattr(state, "warmup_bars", 0), 0)
    orders = []

    def new_cid():
        global cid_counter
        cid_counter += 1
        return "w%d" % cid_counter

    def issue_buy(sym, notional, kind, decision_close):
        cid = new_cid()
        orders.append(
            {
                "side": "buy",
                "symbol": sym,
                "notional_quote_units": int(notional),
                "max_slippage_bps": SLIPPAGE_BPS,
                "client_id": cid,
            }
        )
        pending[cid] = {
            "symbol": sym,
            "side": "buy",
            "kind": kind,
            "decision_close": decision_close,
            "decision_seq": scored,
            "notional": int(notional),
        }
        return cid

    def issue_sell(sym, qty, kind, decision_close):
        cid = new_cid()
        orders.append(
            {
                "side": "sell",
                "symbol": sym,
                "qty": int(qty),
                "max_slippage_bps": SLIPPAGE_BPS,
                "client_id": cid,
            }
        )
        pending[cid] = {
            "symbol": sym,
            "side": "sell",
            "kind": kind,
            "decision_close": decision_close,
            "decision_seq": scored,
            "notional": 0,
        }
        return cid

    # 1. Append closes.
    for bar in batch.get("bars") or []:
        if not isinstance(bar, dict):
            continue
        sym = bar.get("symbol")
        if sym is None:
            continue
        try:
            c = int(bar.get("c"))
        except (TypeError, ValueError):
            continue
        closes.setdefault(sym, []).append(c)

    # 2. Process fills.
    for fill in batch.get("fills") or []:
        if not isinstance(fill, dict):
            continue
        p = pending.pop(fill.get("client_id"), None)
        if fill.get("status") != "filled":
            continue
        filled_count += 1
        sym = fill.get("symbol")
        side = fill.get("side")
        if side == "buy" and p is not None:
            fqty = _to_int(fill.get("qty") or 0, 0)
            ref = p.get("decision_close")
            if ref is None:
                ref = _close(state, sym)
            ref = _to_int(ref, 0)
            if sym in records and p.get("kind") == "add":
                old = records[sym]
                total = old["qty"] + fqty
                old["entry"] = (
                    (old["entry"] * old["qty"] + ref * fqty) // total
                    if total > 0
                    else ref
                )
                old["qty"] = total
                old["adds"] += 1
                old["spent"] += p.get("notional", 0)
            elif sym not in records:
                records[sym] = {
                    "first_entry": ref,
                    "entry": ref,
                    "entry_seq": p.get("decision_seq", scored),
                    "peak": ref,
                    "adds": 1 if p.get("kind") == "add" else 0,
                    "kind": "dip" if p.get("kind") == "add" else p.get("kind"),
                    "qty": fqty,
                    "spent": p.get("notional", 0),
                }
        if side == "sell":
            if sym in records:
                proceeds = _to_int(fill.get("notional_quote_units") or 0, 0)
                if proceeds < records[sym]["spent"]:
                    consec_losses += 1
                    if consec_losses >= 2:
                        throttle_until = scored + 24
                        consec_losses = 0
                else:
                    consec_losses = 0
            records.pop(sym, None)

    # 3. Reconcile records with account positions.
    for sym in sorted(list(records.keys())):
        if sym not in positions and not _has_pending(sym, "sell"):
            del records[sym]
    for sym in sorted(positions.keys()):
        if sym in records:
            records[sym]["qty"] = _qty(positions[sym])
        elif not _has_pending(sym, "buy"):
            c = _close(state, sym)
            if c is not None:
                records[sym] = {
                    "first_entry": c,
                    "entry": c,
                    "entry_seq": scored,
                    "peak": c,
                    "adds": 0,
                    "kind": "dip",
                    "qty": _qty(positions[sym]),
                    "spent": 0,
                }

    # 4. Warmup gate.
    if getattr(state, "warming_up", False):
        return []

    # 5. Peaks.
    for sym in sorted(list(records.keys())):
        c = _close(state, sym)
        if c is not None and c > records[sym]["peak"]:
            records[sym]["peak"] = c

    # 6. Exits.
    sold = set()
    for sym in sorted(list(records.keys())):
        rec = records[sym]
        c = _close(state, sym)
        if c is None:
            continue
        if sym not in positions:
            continue
        if _has_pending(sym, "sell"):
            continue
        held = scored - rec["entry_seq"]
        e = rec["entry"]
        peak = rec["peak"]
        do_sell = False
        if rec["kind"] == "dip":
            if (
                c * 1000 <= e * 940
                or c * 1000 >= e * 1080
                or (c * 1000 >= e * 1025 and c * 1000 <= peak * 988)
                or held >= 32
            ):
                do_sell = True
        elif rec["kind"] == "filler":
            if c * 1000 >= e * 1020 or c * 1000 <= e * 975 or held >= 8:
                do_sell = True
        if do_sell:
            qty = _qty(positions[sym])
            if qty <= 0:
                continue
            issue_sell(sym, qty, rec["kind"], c)
            sold.add(sym)

    # 7. Cash / slot bookkeeping.
    cash_left = _to_int(getattr(state, "cash", 0), 0)
    held_after = len(positions) - len(sold)
    pending_buys = sum(1 for p in pending.values() if p.get("side") == "buy")
    buys_issued = 0
    bought = set()

    # 8. Adds (scale-in on dip positions).
    for sym in sorted(list(records.keys())):
        rec = records[sym]
        if rec["kind"] != "dip" or rec["adds"] >= 1:
            continue
        if sym in sold:
            continue
        if sym not in positions:
            continue
        if _has_pending(sym, "buy") or _has_pending(sym, "sell"):
            continue
        c = _close(state, sym)
        if c is None:
            continue
        if c * 1000 <= rec["first_entry"] * 985:
            notional = min(CAPITAL * 1500 // 10000, cash_left, _room(state, sym))
            if notional >= MIN_NOTIONAL and notional > 0:
                issue_buy(sym, notional, "add", c)
                cash_left -= notional
                buys_issued += 1
                bought.add(sym)

    # 9. Dip entries.
    candidates = []
    for sym in SYMBOLS:
        if sym in positions or sym in records:
            continue
        if _has_pending(sym, "buy"):
            continue
        h = closes.get(sym, [])
        if len(h) < 9:
            continue
        c = h[-1]
        dip = c * 1000 <= h[-7] * 970
        wash = c * 1000 * 8 >= sum(h[-8:]) * 880
        idxs = range(len(h) - 4, len(h))
        if not all(h[j - 6] > 0 for j in idxs):
            continue
        recent_deep = any(h[j] * 1000 <= h[j - 6] * 950 for j in idxs)
        r2_ok = c * 1000 >= h[-3] * 995
        exh = recent_deep and r2_ok
        if wash and (dip or exh):
            key = min(Fraction(h[j], h[j - 6]) for j in idxs)
            candidates.append((key, sym))
    candidates.sort(key=lambda x: (x[0], x[1]))
    slots = MAX_POS - held_after - pending_buys
    for key, sym in candidates[: max(0, slots)]:
        h = closes[sym]
        n = CAPITAL * 1250 // 10000
        if len(h) >= 13 and all(
            h[i - 1] > 0 for i in range(len(h) - 12, len(h))
        ):
            vol = (
                sum(
                    abs(h[i] - h[i - 1]) * 1000 // h[i - 1]
                    for i in range(len(h) - 12, len(h))
                )
                // 12
            )
            scale = 4000 // max(vol, 1)
            scale = min(1300, max(700, scale))
            n = n * scale // 1000
        if scored < throttle_until:
            n = n * 700 // 1000
        notional = min(n, cash_left, _room(state, sym))
        if notional >= MIN_NOTIONAL and notional > 0:
            issue_buy(sym, notional, "dip", h[-1])
            cash_left -= notional
            buys_issued += 1
            bought.add(sym)

    # 10. Filler sleeve for the minimum-trade guardrail.
    projected = filled_count + len(positions) + buys_issued
    if scored >= 14 and projected < 10 and held_after + buys_issued < MAX_POS:
        fcands = []
        for sym in SYMBOLS:
            if sym in positions or sym in records:
                continue
            if _has_pending(sym, "buy"):
                continue
            if sym in bought:
                continue
            h = closes.get(sym, [])
            if len(h) < 7:
                continue
            if h[-7] <= 0:
                continue
            if h[-1] * 1000 <= h[-7] * 985:
                fcands.append((Fraction(h[-1], h[-7]), sym))
        if fcands:
            fcands.sort(key=lambda x: (x[0], x[1]))
            sym = fcands[0][1]
            h = closes[sym]
            notional = min(CAPITAL * 1000 // 10000, cash_left, _room(state, sym))
            if notional >= MIN_NOTIONAL and notional > 0:
                issue_buy(sym, notional, "filler", h[-1])
                cash_left -= notional
                buys_issued += 1
                bought.add(sym)

    # 11. Truncate to the per-reply order cap; sells were appended first.
    if len(orders) > MAX_ORDERS:
        dropped = orders[MAX_ORDERS:]
        orders = orders[:MAX_ORDERS]
        for o in dropped:
            pending.pop(o["client_id"], None)
    return orders


makefun_bars.run(on_batch)
