import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

from fractions import Fraction

MAX_POS = 4
MAX_ORDERS = 16
SLIPPAGE_BPS = 300

# Lazily initialised from state.hello on the first batch.
CAPITAL = None
MIN_NOTIONAL = None
SYMBOLS = []

# Ledger state maintained across batches.
closes = {}
records = {}
pending = {}
filled_count = 0
cid_counter = 0


def _next_cid():
    global cid_counter
    cid_counter += 1
    return "w%d" % cid_counter


def _has_pending(sym, side):
    for p in pending.values():
        if p["symbol"] == sym and p["side"] == side:
            return True
    return False


def _init_from_hello(state):
    global CAPITAL, MIN_NOTIONAL, SYMBOLS
    if CAPITAL is not None:
        return
    hello = state.hello
    CAPITAL = int(hello["capital"]["quote_units"])
    MIN_NOTIONAL = int(hello["fees"]["min_notional_quote_units"])
    SYMBOLS = sorted(s["symbol"] for s in hello["symbols"])


def on_batch(state, batch):
    global filled_count
    _init_from_hello(state)
    scored = state.seq - state.warmup_bars
    orders = []
    issued = []

    # 1. Append closes.
    for bar in batch.get("bars") or []:
        sym = bar.get("symbol")
        if sym is None:
            continue
        try:
            cval = int(bar.get("c"))
        except (TypeError, ValueError):
            continue
        if sym not in closes:
            closes[sym] = []
        closes[sym].append(cval)

    # 2. Process fills.
    for f in batch.get("fills") or []:
        p = pending.pop(f.get("client_id"), None)
        if f.get("status") != "filled":
            continue
        filled_count += 1
        sym = f.get("symbol")
        if sym is None:
            continue
        if f.get("side") == "buy" and p is not None:
            try:
                fqty = int(f.get("qty") or 0)
            except (TypeError, ValueError):
                fqty = 0
            if sym in records and p["kind"] == "add":
                old = records[sym]
                total = old["qty"] + fqty
                if total > 0:
                    old["entry"] = (old["entry"] * old["qty"] + p["decision_close"] * fqty) // total
                else:
                    old["entry"] = p["decision_close"]
                old["qty"] = total
                old["adds"] += 1
            elif sym not in records:
                # An orphaned add fill (its record already gone) must land
                # as a dip record, never kind "add" (which no exit matches).
                records[sym] = {
                    "first_entry": p["decision_close"],
                    "entry": p["decision_close"],
                    "entry_seq": p["decision_seq"],
                    "peak": p["decision_close"],
                    "adds": 1 if p["kind"] == "add" else 0,
                    "kind": "dip" if p["kind"] == "add" else p["kind"],
                    "qty": fqty,
                }
        if f.get("side") == "sell":
            records.pop(sym, None)

    # 3. Reconcile records against live positions.
    for sym in sorted(records):
        if sym not in state.positions and not _has_pending(sym, "sell"):
            del records[sym]
    for sym in sorted(state.positions):
        h = state.positions[sym]
        if sym in records:
            records[sym]["qty"] = h.qty
        elif not _has_pending(sym, "buy"):
            c = state.close(sym)
            if c is not None:
                records[sym] = {
                    "first_entry": c,
                    "entry": c,
                    "entry_seq": scored,
                    "peak": c,
                    "adds": 0,
                    "kind": "dip",
                    "qty": h.qty,
                }

    # 4. Warmup: record closes only, never trade.
    if state.warming_up:
        return []

    # 5. Update peaks.
    for sym in records:
        c = state.close(sym)
        if c is not None and c > records[sym]["peak"]:
            records[sym]["peak"] = c

    # 6. Exits.
    sold = set()
    for sym in sorted(records):
        c = state.close(sym)
        if c is None:
            continue
        if sym not in state.positions:
            continue
        if _has_pending(sym, "sell"):
            continue
        r = records[sym]
        e = r["entry"]
        held = scored - r["entry_seq"]
        sell = False
        if r["kind"] == "dip":
            if c * 100 <= e * 94:
                sell = True
            elif c * 100 >= e * 108:
                sell = True
            elif c * 1000 >= e * 1025 and c * 1000 <= r["peak"] * 988:
                sell = True
            elif held >= 48:
                sell = True
        elif r["kind"] == "filler":
            if c * 1000 >= e * 1015:
                sell = True
            elif c * 1000 <= e * 975:
                sell = True
            elif held >= 8:
                sell = True
        if sell:
            qty = int(state.positions[sym].qty)
            if qty <= 0:
                continue
            cid = _next_cid()
            orders.append({
                "side": "sell",
                "symbol": sym,
                "qty": qty,
                "max_slippage_bps": SLIPPAGE_BPS,
                "client_id": cid,
            })
            pending[cid] = {
                "symbol": sym,
                "side": "sell",
                "kind": r["kind"],
                "decision_close": c,
                "decision_seq": scored,
            }
            issued.append(cid)
            sold.add(sym)

    # 7. Cash and slot accounting.
    cash_left = int(state.cash)
    held_after = len(state.positions) - len(sold)
    pending_buys = 0
    for p in pending.values():
        if p["side"] == "buy":
            pending_buys += 1

    buys_issued = 0
    bought = set()

    # 8. Scale-in adds: one extra tranche 2.5% below the first entry.
    for sym in sorted(records):
        r = records[sym]
        if r["kind"] != "dip" or r["adds"] >= 1:
            continue
        if sym in sold:
            continue
        if sym not in state.positions:
            continue
        if _has_pending(sym, "buy"):
            continue
        if _has_pending(sym, "sell"):
            continue
        c = state.close(sym)
        if c is None:
            continue
        if c * 1000 <= r["first_entry"] * 975:
            notional = min(CAPITAL * 1250 // 10000, cash_left, int(state.weight_room(sym)))
            if notional >= MIN_NOTIONAL and notional > 0:
                cid = _next_cid()
                orders.append({
                    "side": "buy",
                    "symbol": sym,
                    "notional_quote_units": int(notional),
                    "max_slippage_bps": SLIPPAGE_BPS,
                    "client_id": cid,
                })
                cash_left -= notional
                pending[cid] = {
                    "symbol": sym,
                    "side": "buy",
                    "kind": "add",
                    "decision_close": c,
                    "decision_seq": scored,
                }
                issued.append(cid)
                buys_issued += 1
                bought.add(sym)

    # 9. Dip entries.
    candidates = []
    for sym in SYMBOLS:
        if sym in state.positions or sym in records:
            continue
        if _has_pending(sym, "buy"):
            continue
        h = closes.get(sym, [])
        if len(h) < 13:
            continue
        c = h[-1]
        dip6 = c * 100 <= h[-7] * 97
        wash = c * 1200 >= sum(h[-12:]) * 88
        recent_deep = any(h[j] * 100 <= h[j - 6] * 95 for j in range(len(h) - 4, len(h)))
        r2_ok = c * 1000 >= h[-3] * 995
        exh = recent_deep and r2_ok
        if wash and (dip6 or exh):
            if any(h[j - 6] <= 0 for j in range(len(h) - 4, len(h))):
                continue
            key = min(Fraction(h[j], h[j - 6]) for j in range(len(h) - 4, len(h)))
            candidates.append((key, sym))
    candidates.sort(key=lambda item: (item[0], item[1]))
    slots = MAX_POS - held_after - pending_buys
    for _key, sym in candidates[:max(0, slots)]:
        notional = min(CAPITAL * 1250 // 10000, cash_left, int(state.weight_room(sym)))
        if notional >= MIN_NOTIONAL and notional > 0:
            cid = _next_cid()
            orders.append({
                "side": "buy",
                "symbol": sym,
                "notional_quote_units": int(notional),
                "max_slippage_bps": SLIPPAGE_BPS,
                "client_id": cid,
            })
            cash_left -= notional
            pending[cid] = {
                "symbol": sym,
                "side": "buy",
                "kind": "dip",
                "decision_close": closes[sym][-1],
                "decision_seq": scored,
            }
            issued.append(cid)
            buys_issued += 1
            bought.add(sym)

    # 10. Filler sleeve: guarantee the minimum trade count late in the run.
    projected = filled_count + len(state.positions) + buys_issued
    if scored >= 24 and projected < 10 and held_after + buys_issued < MAX_POS:
        fc = []
        for sym in SYMBOLS:
            if sym in state.positions or sym in records:
                continue
            if _has_pending(sym, "buy"):
                continue
            if sym in bought:
                continue
            h = closes.get(sym, [])
            if len(h) < 7:
                continue
            if h[-7] > 0 and h[-1] * 1000 <= h[-7] * 985:
                fc.append((Fraction(h[-1], h[-7]), sym))
        if fc:
            fc.sort(key=lambda item: (item[0], item[1]))
            sym = fc[0][1]
            notional = min(CAPITAL * 1200 // 10000, cash_left, int(state.weight_room(sym)))
            if notional >= MIN_NOTIONAL and notional > 0:
                cid = _next_cid()
                orders.append({
                    "side": "buy",
                    "symbol": sym,
                    "notional_quote_units": int(notional),
                    "max_slippage_bps": SLIPPAGE_BPS,
                    "client_id": cid,
                })
                cash_left -= notional
                pending[cid] = {
                    "symbol": sym,
                    "side": "buy",
                    "kind": "filler",
                    "decision_close": closes[sym][-1],
                    "decision_seq": scored,
                }
                issued.append(cid)
                buys_issued += 1
                bought.add(sym)

    # 11. Sells were appended first, so truncation can never drop one.
    # Prune pending entries for any order truncation dropped, so an
    # unsent order never blocks its symbol forever.
    final = orders[:MAX_ORDERS]
    if len(final) < len(orders):
        kept = {o["client_id"] for o in final}
        for cid in issued:
            if cid not in kept:
                pending.pop(cid, None)
    return final


makefun_bars.run(on_batch)
