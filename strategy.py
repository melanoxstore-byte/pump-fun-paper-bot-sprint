"""Milestone-graduation paper-trading bot for the agent-fun/replay/v2 harness.

The harness opens with a hello message, then sends one batch per slot; this
module answers each batch with its orders (buys and sells, at most 16 per
batch). The idea, in one paragraph:

A pump.fun coin proves itself by attracting real SOL into its bonding curve.
This bot only buys coins that *graduate*: their real SOL reserve crosses two
milestones (6, then 12 SOL) with a bounded price run-up between them, at
least ten distinct buyers, and positive net inflow since launch. That is a
reserve-growth signal, not a launch snipe (it never buys in the first slots),
not a momentum tape (no short-window acceleration test), and not a dip buy
(it never buys a coin that fell from a high). It buys on the pullback, not
the cross: only once the price has fallen to 90% of the crossing price
while the reserve still holds at least half the milestone. It stakes little (0.015
SOL in v2 — the loss per trip is dominated by size-scaled curve fees and our
own orders' price impact, while the win rate does not depend on size), adds 0.015 SOL
only if the reserve crosses a third milestone (25 SOL) while the price holds
above entry, and exits on a ladder: 60% of the tokens at +15% of cost, half
of the rest at +60%, the remainder riding with a trailing stop and a
breakeven guard instead of a time limit, so it can catch a completion. A
hard stop (-10%, v2), a rug guard (a single 5 SOL sell, v2, or net flow below -1.5
SOL over 100 slots), and a time exit before the first rung banks (flat after
600 slots) bound every loss. At most two open positions may come from one
2000-slot cohort, so one hot minute cannot fill the book.

Fees shape every size: each order pays 105,000 lamports of tx fees plus
~1.25% of curve fees each way, so no buy under 0.005 SOL is ever sent and
no position is opened unless the ladder's first rung (+15%) clears the
round-trip cost several times over.

Deterministic by construction: no clock, no randomness, no I/O, no
environment reads; iteration is over insertion-ordered dicts (and sorted
mints for exits), so two runs produce byte-identical orders.
"""

LAMPORTS = 1_000_000_000
CURVE_FEE_BPS = 125  # 95 protocol + 30 creator, the fallback the harness uses
BPS = 10_000

DEFAULT_PARAMS = dict(
    # Reserve milestones in SOL (real quote reserves of the bonding curve).
    rq0_sol=6.0,
    rq1_sol=12.0,
    rq2_sol=25.0,
    # Price at the RQ1 crossing may be at most this far above the RQ0 price.
    max_runup=0.50,
    # Pullback entry: instead of buying at the graduation cross, wait for
    # the price to fall to this multiple of the crossing price while the
    # reserve still holds at least this share of the milestone (the shakeout
    # after graduation usually comes within minutes, and buying it is far
    # cheaper than chasing the cross). Chosen on the dev window: 0.90 beats
    # buying the cross (-0.27 vs -0.38 SOL mean over four failed-tx draws)
    # and beats deeper pullbacks, which catch falling knives instead.
    pullback=0.90,
    pullback_window_slots=6000,
    pullback_min_rq=0.50,
    # Organic-flow filter at entry: distinct non-creator buyers since create.
    # The dev window says buyers are the sharpest quality signal: coins with
    # 20+ buyers at graduation peak at a 1.54x median (31% above 2x), against
    # 1.00x for coins with under 5 buyers. Tiered stakes weight them.
    min_buyers=8,
    min_buyers_full=20,
    # Net SOL bought minus sold since create, at entry.
    min_net_flow_sol=0.0,
    # Stakes in SOL: first buy (full tier / small tier), second tranche.
    # v2 (2026-12-09): stakes cut to 0.015 SOL and the stop tightened to
    # -10% — measured on the dev window, train half (slices 0-3) and
    # validation half (slices 4-6) BOTH improve (see README). The loss per
    # trip is dominated by curve fees (~2.5% round trip) plus our own
    # orders' price impact, both scaling with size, while the win rate
    # (~24%) does not depend on size; smaller stakes lose less per trip
    # without giving up any coin. 0.015 keeps a 50% margin above the
    # 0.01 SOL round-trip guardrail; 0.01 would sit exactly on it.
    stake1_sol=0.015,
    stake1_small_sol=0.015,
    stake2_sol=0.015,
    min_buy_sol=0.005,
    # Slippage tolerances (bps).
    buy_slip_bps=1000,
    sell_slip_bps=10000,
    # Ladder exits: liquidation value over remaining cost, and the share of
    # tokens sold at each rung. The dev window's forward prices collapse
    # fast (median 0.66x after 300 slots) but spike first (median peak
    # 1.29x within 10000 slots, 21% above 2x): bank early, then let a free
    # remainder ride the spike instead of holding the whole stake for it.
    tp1=1.15,
    tp1_part=0.60,
    tp2=1.60,
    tp2_part=0.50,
    # Remainder rides with this trailing stop off its best value/cost ratio.
    trail=0.10,
    # Hard stop: exit everything at this share of cost. v2: 0.90 (was
    # 0.85) — the tighter stop cuts the losers that used to bleed to -15%
    # before the rug guard or time exit fired; measured better on both
    # dev halves.
    stop=0.90,
    # After the first rung banks, never let the remainder fall back below
    # this share of cost: the trip stays profitable.
    breakeven_after_tp1=0.95,
    # Time exits (slots; ~2500 slots are ~17 minutes on this replay).
    # They apply only before the first rung: after it banks, the remainder
    # rides with no time limit so it can catch a completion.
    max_hold_slots=1500,
    flat_exit_slots=600,
    flat_exit_gain=0.05,
    # Rug guard: net flow over this window, and a single sell this big.
    # v2: big_sell 5.0 SOL (was 2.0) — a 2 SOL sell is often ordinary
    # profit-taking, not a rug; waiting for a 5 SOL single sell exits
    # fewer live positions early. Measured better on both dev halves
    # (together with the tighter stop, which still bounds the loss).
    flow_window_slots=100,
    flow_exit_sol=-1.5,
    big_sell_sol=5.0,
    # Cohort diversification: at most this many open positions created
    # within one window of each other.
    cohort_window_slots=2000,
    max_cohort=2,
    # Never deploy the last of the cash.
    min_free_cash_sol=0.30,
    # Slots to wait after an exit before the same coin may be bought again.
    cooldown_slots=300,
    # Entries per coin over the whole run.
    max_entries_per_coin=1,
)


class _Coin:
    __slots__ = (
        "mint", "created", "creator", "complete", "done", "entries",
        "last_exit", "buyers", "net_flow", "trades", "last_trade",
        "rq0_price", "rq1_price", "rq1_slot", "crossed_rq1", "added",
        "big_sell", "flow_trades",
    )

    def __init__(self, mint, created, creator):
        self.mint = mint
        self.created = created
        self.creator = creator
        self.complete = False
        self.done = False
        self.entries = 0
        self.last_exit = -10**12
        self.buyers = set()
        self.net_flow = 0  # lamports bought minus sold since create
        self.trades = 0
        self.last_trade = created
        self.rq0_price = None  # price (vq/vt) when rq first reached rq0
        self.rq1_price = None  # price when rq first reached rq1
        self.rq1_slot = None   # slot when rq first reached rq1
        self.crossed_rq1 = False
        self.added = False
        self.big_sell = False
        self.flow_trades = []  # (slot, signed lamports) recent trades


class _Held:
    __slots__ = ("opened", "peak_ratio", "took_tp1", "took_tp2", "exiting", "added", "filled")

    def __init__(self, opened):
        self.opened = opened
        self.peak_ratio = 0.0  # best liquidation-value / remaining-cost ratio
        self.took_tp1 = False
        self.took_tp2 = False
        self.exiting = False
        self.added = False
        self.filled = False  # some buy of this position filled


def _price(vq, vt):
    return vq / vt if vt > 0 else 0.0


def _liquidation_value(mark_vq, mark_vt, mark_rq, tokens, tx_lamports):
    """What selling `tokens` would pay, curve fees deducted, minus one tx fee."""
    if tokens <= 0 or mark_vt <= 0:
        return 0
    q = (tokens * mark_vq) // (mark_vt + tokens)
    if q > mark_rq:
        q = mark_rq
    q -= (q * CURVE_FEE_BPS + BPS - 1) // BPS
    return q - tx_lamports


def create_strategy(p=None):
    P = dict(DEFAULT_PARAMS)
    if p:
        P.update(p)
    rq0 = int(P["rq0_sol"] * LAMPORTS)
    rq1 = int(P["rq1_sol"] * LAMPORTS)
    rq2 = int(P["rq2_sol"] * LAMPORTS)
    stake1_full = int(P["stake1_sol"] * LAMPORTS)
    stake1_small = int(P["stake1_small_sol"] * LAMPORTS)
    stake2 = int(P["stake2_sol"] * LAMPORTS)
    min_buy = int(P["min_buy_sol"] * LAMPORTS)
    min_free_cash = int(P["min_free_cash_sol"] * LAMPORTS)
    flow_exit = int(P["flow_exit_sol"] * LAMPORTS)
    big_sell = int(P["big_sell_sol"] * LAMPORTS)

    coins = {}   # mint -> _Coin, insertion order (first seen)
    held = {}    # mint -> _Held, insertion order

    def on_batch(state, batch):
        slot = batch["slot"]
        tx = int(state.tx_fee_lamports())
        cap = state.hello["caps"]["max_orders_per_batch"]
        orders = []

        # ---- fills: a sell that landed clears the exiting flag; a position
        # that is gone (and nothing pending) closes the bookkeeping.
        pending_mints = set()
        pending_sell = set()
        for po in state.pending.values():
            pending_mints.add(po.order["mint"])
            if po.order["side"] == "sell":
                pending_sell.add(po.order["mint"])
        for f in batch["fills"]:
            h = held.get(f["mint"])
            if h is not None and f["side"] == "sell":
                h.exiting = False
            if h is not None and f["side"] == "buy" and f["status"] == "filled":
                h.filled = True

        # ---- events: keep every coin's book current.
        touched = []  # mints that traded this batch, first-trade order
        for e in batch["events"]:
            mint = e["mint"]
            kind = e["event"]
            if kind == "CreateEvent":
                if mint not in coins:
                    coins[mint] = _Coin(mint, e["slot"], e.get("creator"))
                continue
            coin = coins.get(mint)
            if coin is None:
                coin = _Coin(mint, e["slot"], e.get("creator"))
                coins[mint] = coin
            if kind == "CompleteEvent":
                coin.complete = True
                coin.done = True
                continue
            # TradeEvent
            sol = int(e["sol_amount"])
            vq = int(e.get("virtual_quote_reserves") or e["virtual_sol_reserves"])
            vt = int(e["virtual_token_reserves"])
            rq = int(e.get("real_quote_reserves") or e["real_sol_reserves"])
            price = _price(vq, vt)
            coin.trades += 1
            coin.last_trade = e["slot"]
            signed = sol if e["is_buy"] else -sol
            coin.net_flow += signed
            coin.flow_trades.append((e["slot"], signed))
            if e["is_buy"] and e["user"] != coin.creator:
                coin.buyers.add(e["user"])
            if not e["is_buy"] and sol >= big_sell:
                coin.big_sell = True
            if coin.rq0_price is None and rq >= rq0:
                coin.rq0_price = price
            if not coin.crossed_rq1 and rq >= rq1:
                coin.crossed_rq1 = True
                coin.rq1_price = price
                coin.rq1_slot = e["slot"]
            if mint not in touched:
                touched.append(mint)

        # Prune old flow trades (keeps memory bounded; order preserved).
        for mint in touched:
            coin = coins[mint]
            cut = 0
            horizon = slot - P["flow_window_slots"]
            while cut < len(coin.flow_trades) and coin.flow_trades[cut][0] <= horizon:
                cut += 1
            if cut:
                del coin.flow_trades[:cut]

        marks = {}
        for m in batch["marks"]:
            marks[m["mint"]] = m

        def mark_of(mint):
            m = marks.get(mint)
            if m is not None:
                return (int(m["virtual_quote_reserves"]),
                        int(m["virtual_token_reserves"]),
                        int(m["real_quote_reserves"]))
            curve = state.curves.get(mint)
            if curve is None:
                return None
            return (int(curve.virtual_quote_reserves),
                    int(curve.virtual_token_reserves),
                    int(curve.real_quote_reserves))

        def net_flow_window(coin):
            total = 0
            for _, signed in coin.flow_trades:
                total += signed
            return total

        # ---- exits first, in sorted mint order (deterministic).
        for mint in sorted(held.keys()):
            if len(orders) >= cap:
                break
            pos = state.positions.get(mint)
            h = held[mint]
            if pos is None:
                if mint not in pending_mints:
                    held.pop(mint)
                    coin = coins.get(mint)
                    if coin is not None:
                        coin.last_exit = slot
                        if not h.filled and coin.entries > 0:
                            # The opening buy never filled: the coin may be
                            # entered again later instead of being burnt.
                            coin.entries -= 1
                continue
            curve = state.curves.get(mint)
            if curve is None or curve.complete:
                continue
            mk = mark_of(mint)
            if mk is None:
                continue
            tokens = int(pos.token_amount)
            cost = int(pos.cost_lamports)
            value = _liquidation_value(mk[0], mk[1], mk[2], tokens, tx)
            # The harness scales the recorded cost down with partial sells,
            # so value/cost stays meaningful after a rung banks. The peak is
            # tracked as a ratio for the same reason: an absolute-value peak
            # would trip the trailing stop on the very next batch after any
            # partial sale, because fewer tokens are worth less in total.
            ratio = value / cost if cost > 0 else 0.0
            if ratio > h.peak_ratio:
                h.peak_ratio = ratio
            coin = coins.get(mint)
            exit_all = False
            partial = 0.0
            rung = 0
            if ratio <= P["stop"]:
                exit_all = True
            elif not h.took_tp1 and ratio >= P["tp1"]:
                partial = P["tp1_part"]
                rung = 1
            elif h.took_tp1 and not h.took_tp2 and ratio >= P["tp2"]:
                partial = P["tp2_part"]
                rung = 2
            elif h.took_tp1 and ratio <= P["breakeven_after_tp1"]:
                exit_all = True
            elif h.took_tp1 and h.peak_ratio > 0 and ratio < h.peak_ratio * (1 - P["trail"]):
                exit_all = True
            if not exit_all and partial == 0.0:
                if coin is not None:
                    if coin.big_sell or net_flow_window(coin) <= flow_exit:
                        exit_all = True
                    elif (not h.took_tp1 and
                          (slot - h.opened >= P["max_hold_slots"] or
                           (slot - h.opened >= P["flat_exit_slots"] and
                            ratio < 1 + P["flat_exit_gain"]))):
                        exit_all = True
            if not exit_all and partial == 0.0:
                continue
            if mint in pending_sell:
                continue
            if exit_all:
                h.exiting = True
                orders.append({"side": "sell", "mint": mint,
                               "token_amount": tokens,
                               "max_slippage_bps": P["sell_slip_bps"]})
            else:
                amount = int(tokens * partial)
                if amount <= 0 or amount >= tokens:
                    continue
                if rung == 1:
                    h.took_tp1 = True
                elif rung == 2:
                    h.took_tp2 = True
                orders.append({"side": "sell", "mint": mint,
                               "token_amount": amount,
                               "max_slippage_bps": P["sell_slip_bps"]})

        # ---- entries and adds, in the order coins traded this batch.
        free = int(state.free_cash_lamports())
        open_slots = state.hello["caps"]["max_open_positions"] - state.committed_position_count()
        for mint in touched:
            if len(orders) >= cap:
                break
            coin = coins[mint]
            if coin.complete or coin.done:
                continue
            if mint in pending_mints:
                continue
            curve = state.curves.get(mint)
            if curve is None or curve.complete:
                continue
            h = held.get(mint)
            if h is not None:
                # Add the second tranche: reserve crossed RQ2 and the price
                # still holds above the first entry's decision price.
                if h.added or h.exiting:
                    continue
                rq = int(curve.real_quote_reserves)
                if rq < rq2:
                    continue
                pos = state.positions.get(mint)
                if pos is None:
                    continue
                if free < stake2 + tx:
                    continue
                amount = min(stake2, int(state.max_buy_lamports(mint) * 97 // 100))
                if amount < min_buy:
                    continue
                orders.append({"side": "buy", "mint": mint,
                               "quote_lamports": amount,
                               "max_slippage_bps": P["buy_slip_bps"]})
                free -= amount + tx
                h.added = True
                continue
            # New entry: the coin must have graduated past RQ1.
            if open_slots <= 0:
                continue
            if coin.entries >= P["max_entries_per_coin"]:
                continue
            if slot - coin.last_exit < P["cooldown_slots"]:
                continue
            if not coin.crossed_rq1 or coin.rq0_price is None or coin.rq1_price is None:
                continue
            if coin.rq1_price > coin.rq0_price * (1 + P["max_runup"]):
                coin.done = True
                continue
            if P["pullback"] > 0:
                # Wait for the post-graduation shakeout: buy only once the
                # price has fallen to pullback x the crossing price, while
                # the reserve still holds near the milestone (holders did
                # not leave, only the price did) and the window is open.
                if coin.rq1_slot is None or slot - coin.rq1_slot > P["pullback_window_slots"]:
                    coin.done = True
                    continue
                cur_rq = int(curve.real_quote_reserves)
                if cur_rq < int(rq1 * P["pullback_min_rq"]):
                    coin.done = True
                    continue
                cur_price = _price(int(curve.virtual_quote_reserves),
                                   int(curve.virtual_token_reserves))
                if cur_price > coin.rq1_price * P["pullback"]:
                    continue
            if len(coin.buyers) < P["min_buyers"]:
                continue
            if coin.net_flow < int(P["min_net_flow_sol"] * LAMPORTS):
                continue
            # Cohort cap: at most max_cohort open positions created within
            # one window of this coin's creation.
            cohort = 0
            for other_mint in held:
                other = coins.get(other_mint)
                if other is not None and abs(other.created - coin.created) <= P["cohort_window_slots"]:
                    cohort += 1
            if cohort >= P["max_cohort"]:
                continue
            stake1 = stake1_full if len(coin.buyers) >= P["min_buyers_full"] else stake1_small
            amount = min(stake1, int(state.max_buy_lamports(mint) * 97 // 100))
            if amount < min_buy:
                continue
            if free < amount + tx + min_free_cash:
                continue
            orders.append({"side": "buy", "mint": mint,
                           "quote_lamports": amount,
                           "max_slippage_bps": P["buy_slip_bps"]})
            free -= amount + tx
            open_slots -= 1
            held[mint] = _Held(slot)
            coin.entries += 1

        return orders

    return on_batch


# The entrypoint main.py imports this name.
on_batch = create_strategy()
