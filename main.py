"""Probe, prove, press: earned-size bot for the pump.fun 6h paper replay.

Most young pump.fun curves die; a few run 5-15x. Sizing every entry the
same either bleeds on the many losers or underweights the rare winner, and
the 1%-of-real-reserve order cap means size can only grow as a curve's
reserves grow anyway. So this bot earns its size in stages:

1. Probe -- a young curve with broad, fast net inflow (many distinct
   recent buyers) gets a 0.015 SOL probe. Cheap information.
2. Prove -- within ~120 slots the probe must be up at least 6% with inflow
   still positive, otherwise it is sold. Losers cost a probe, not a stake.
3. Press -- a proven position is laddered up every ~60 slots (each add
   capped by the reserve rule and by a 1.6 SOL position ceiling) for as long
   as it stays profitable and inflow continues. Winners get real size.
4. Exit -- mechanical: -8% stop versus average cost, 18% trail armed at
   +35%, a drain exit when recent net flow turns strongly negative, and a
   long max hold so tails are not cut.

Near-completion curves (real reserves >= 38 SOL, inflow positive) skip
the probe and enter at moderate size directly, since their remaining run
is shorter and the cap already allows size. Fully deterministic: no
clock, no randomness, iteration only over insertion-ordered dicts.
"""

import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bot  # noqa: E402

SOL = makefun_bot.LAMPORTS_PER_SOL

# --- probe entry: young curve, broad fast inflow ---
MIN_AGE_SLOTS = 8
MAX_AGE_SLOTS = 1600
MIN_BUYERS = 11
MIN_REAL_SOL = 2.0
MAX_REAL_SOL = 45.0
MIN_FLOW_RATIO = 1.5
RECENT_SLOTS = 350
MIN_RECENT_NET_SOL = 1.0
MIN_RECENT_BUYERS = 6
PROBE_STAKE = int(0.015 * SOL)

# --- completion sleeve ---
COMPLETION_REAL_SOL = 38.0
COMPLETION_NET_SOL = 1.5
COMPLETION_RECENT_BUYERS = 5
COMPLETION_STAKE = int(0.35 * SOL)

# --- prove / press ---
PROVE_WINDOW_SLOTS = 100
PROVE_MIN_PNL = 0.08
PROBE_STOP = -0.06
PRESS_COOLDOWN_SLOTS = 60
PRESS_STEPS = [int(x * SOL) for x in (0.05, 0.10, 0.20, 0.35, 0.50, 0.70)]
MAX_POSITION_COST = int(1.6 * SOL)

# --- exits for proven / completion positions ---
STOP_LOSS = -0.08
TRAIL_ARM = 0.35
TRAIL_GAP = 0.18
DRAIN_NET_SOL = -1.2
MAX_HOLD_SLOTS = 9000
STALL_SLOTS = 1600

SLIPPAGE_BPS = 1500


class Coin:
    __slots__ = ("mint", "created_slot", "creator", "first_price", "price",
                 "buyers", "buy_vol", "sell_vol", "recent", "traded")

    def __init__(self, mint, created_slot, creator, price):
        self.mint = mint
        self.created_slot = created_slot
        self.creator = creator
        self.first_price = price
        self.price = price
        self.buyers = set()
        self.buy_vol = 0
        self.sell_vol = 0
        self.recent = deque()
        self.traded = False


coins = {}
entries = {}   # mint -> dict(slot, peak, stage, presses, last_press_slot)
# stage: "probe" (unproven), "proven", "completion"


def curve_price(curve):
    if curve is None or curve.virtual_token_reserves <= 0:
        return 0.0
    return curve.virtual_quote_reserves / curve.virtual_token_reserves


def observe(state, batch):
    slot = batch["slot"]
    touched = []
    seen = set()
    for e in batch["events"]:
        mint = e["mint"]
        kind = e["event"]
        if kind == "CreateEvent":
            if mint not in coins:
                vt = int(e["virtual_token_reserves"])
                vq = int(e["virtual_quote_reserves"])
                coins[mint] = Coin(mint, e["slot"], e.get("creator"),
                                   vq / vt if vt else 0.0)
            continue
        coin = coins.get(mint)
        if coin is None:
            coin = Coin(mint, slot, e.get("creator"),
                        curve_price(state.curves.get(mint)))
            coins[mint] = coin
        if kind == "TradeEvent":
            amount = int(e.get("quote_amount") or e.get("sol_amount") or 0)
            user = e.get("user")
            if e.get("is_buy"):
                coin.buy_vol += amount
                if user:
                    coin.buyers.add(user)
                coin.recent.append((e["slot"], amount, user, True))
            else:
                coin.sell_vol += amount
                coin.recent.append((e["slot"], -amount, user, False))
            coin.price = curve_price(state.curves.get(mint)) or coin.price
        if mint not in seen:
            seen.add(mint)
            touched.append(coin)
    for coin in touched:
        while coin.recent and coin.recent[0][0] < slot - RECENT_SLOTS:
            coin.recent.popleft()
    if slot % 997 < 2:
        for mint in [m for m, c in coins.items()
                     if slot - c.created_slot > MAX_AGE_SLOTS + 12000
                     and m not in state.positions]:
            del coins[mint]
    return touched


def recent_stats(coin):
    net = 0
    buyers = set()
    for _slot, signed, user, is_buy in coin.recent:
        net += signed
        if is_buy and user:
            buyers.add(user)
    return net, len(buyers)


def classify(state, coin, slot):
    curve = state.curves.get(coin.mint)
    if curve is None or curve.complete or coin.traded:
        return None
    age = slot - coin.created_slot
    real_sol = curve.real_quote_reserves / SOL
    net_recent, recent_buyers = recent_stats(coin)
    flow_ratio = coin.buy_vol / max(1, coin.sell_vol)
    if (real_sol >= COMPLETION_REAL_SOL
            and net_recent >= COMPLETION_NET_SOL * SOL
            and recent_buyers >= COMPLETION_RECENT_BUYERS
            and len(coin.buyers) >= 20):
        return "completion", min(1.0, real_sol / 80.0)
    if (MIN_AGE_SLOTS <= age <= MAX_AGE_SLOTS
            and len(coin.buyers) >= MIN_BUYERS
            and MIN_REAL_SOL <= real_sol <= MAX_REAL_SOL
            and flow_ratio >= MIN_FLOW_RATIO
            and net_recent >= MIN_RECENT_NET_SOL * SOL
            and recent_buyers >= MIN_RECENT_BUYERS):
        breadth = min(1.0, recent_buyers / 16.0)
        velocity = min(1.0, net_recent / (4.0 * SOL))
        return "probe", 0.5 * breadth + 0.5 * velocity
    return None


def position_pnl(state, mint, holding):
    price = curve_price(state.curves.get(mint))
    if price <= 0 or holding.token_amount <= 0 or holding.cost_lamports <= 0:
        return price, 0.0
    avg_cost = holding.cost_lamports / holding.token_amount
    return price, price / avg_cost * 0.97 - 1.0


def manage_positions(state, slot, budget, free_cash, tx):
    """Exits and presses for held positions. Returns (orders, free_cash)."""
    orders = []
    pending = {p.order["mint"] for p in state.pending.values()}
    for mint, holding in list(state.positions.items()):
        if len(orders) >= budget:
            break
        if mint in pending or holding.token_amount <= 0:
            continue
        meta = entries.get(mint)
        if meta is None:
            meta = {"slot": slot, "peak": 0.0, "stage": "proven",
                    "presses": 0, "last_press_slot": slot}
            entries[mint] = meta
        coin = coins.get(mint)
        net_recent, _rb = recent_stats(coin) if coin else (0, 0)
        price, pnl = position_pnl(state, mint, holding)
        if price > 0:
            meta["peak"] = max(meta["peak"], price)
        held = slot - meta["slot"]
        avg_cost = (holding.cost_lamports / holding.token_amount
                    if holding.token_amount else 0.0)
        peak_pnl = meta["peak"] / avg_cost - 1.0 if avg_cost > 0 else 0.0

        sell = False
        if meta["stage"] == "probe":
            if pnl >= PROVE_MIN_PNL and net_recent > 0:
                meta["stage"] = "proven"
            elif pnl <= PROBE_STOP or held >= PROVE_WINDOW_SLOTS:
                sell = True
        if not sell and meta["stage"] != "probe":
            if pnl <= STOP_LOSS:
                sell = True
            elif (peak_pnl >= TRAIL_ARM and meta["peak"] > 0
                  and price <= meta["peak"] * (1.0 - TRAIL_GAP)):
                sell = True
            elif net_recent <= DRAIN_NET_SOL * SOL and pnl < 0.15:
                sell = True
            elif held >= MAX_HOLD_SLOTS:
                sell = True
            elif held >= STALL_SLOTS and pnl < 0.05 and net_recent <= 0:
                sell = True
        if sell:
            orders.append({"side": "sell", "mint": mint,
                           "token_amount": holding.token_amount,
                           "max_slippage_bps": SLIPPAGE_BPS})
            continue

        # press a proven winner up the ladder
        if (meta["stage"] == "proven"
                and meta["presses"] < len(PRESS_STEPS)
                and slot - meta["last_press_slot"] >= PRESS_COOLDOWN_SLOTS
                and pnl > 0.02
                and net_recent > 0
                and holding.cost_lamports < MAX_POSITION_COST):
            cap = state.max_buy_lamports(mint)
            stake = min(cap, PRESS_STEPS[meta["presses"]],
                        MAX_POSITION_COST - holding.cost_lamports)
            if stake >= int(0.02 * SOL) and free_cash >= stake + tx:
                orders.append({"side": "buy", "mint": mint,
                               "quote_lamports": stake,
                               "max_slippage_bps": SLIPPAGE_BPS})
                meta["presses"] += 1
                meta["last_press_slot"] = slot
                free_cash -= stake + tx
    return orders, free_cash


def on_batch(state, batch):
    slot = batch["slot"]
    touched = observe(state, batch)
    caps = state.hello["caps"]
    budget = caps["max_orders_per_batch"]
    free_cash = state.free_cash_lamports()
    tx = state.tx_fee_lamports()

    orders, free_cash = manage_positions(state, slot, budget, free_cash, tx)
    busy = {o["mint"] for o in orders}
    slots_free = caps["max_open_positions"] - state.committed_position_count()

    candidates = []
    for coin in touched:
        if coin.mint in state.positions or coin.mint in busy:
            continue
        scored = classify(state, coin, slot)
        if scored is not None:
            kind, conviction = scored
            rank = 2 if kind == "completion" else 1
            candidates.append((rank, conviction, coin, kind))
    candidates.sort(key=lambda item: (-item[0], -item[1], item[2].mint))

    for _rank, _conviction, coin, kind in candidates:
        if len(orders) >= budget or slots_free <= 0:
            break
        cap = state.max_buy_lamports(coin.mint)
        stake = min(cap, COMPLETION_STAKE if kind == "completion"
                    else PROBE_STAKE)
        if stake < int(0.0105 * SOL) or free_cash < stake + tx:
            continue
        orders.append({"side": "buy", "mint": coin.mint,
                       "quote_lamports": stake,
                       "max_slippage_bps": SLIPPAGE_BPS})
        coin.traded = True
        entries[coin.mint] = {
            "slot": slot,
            "peak": curve_price(state.curves.get(coin.mint)),
            "stage": kind,
            "presses": 0,
            "last_press_slot": slot,
        }
        free_cash -= stake + tx
        slots_free -= 1
    return orders


if __name__ == "__main__":
    makefun_bot.run(on_batch)
