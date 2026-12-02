"""Dip Hunter: a tokenized-stock trading bot for stocks-race-24h-20261202-0400.

Idea, in one paragraph: one-minute noise in these pools is a few basis points
while a full round trip costs about 40 bps, so every fast signal the house
bots use (momentum rebalances, EMA crosses, RSI bands) loses money on the dev
window - momentum -36, EMA cross -65, RSI -32, while buy-and-hold made only
+1.96. This bot does the opposite of chasing: it waits for a real pullback
(a close at least 60 bps under the trailing 120-bar median), buys a fixed
$250 lot, and lets the recovery run under a 100 bps trailing stop. A second
$250 lot scales in if the pullback deepens to 100 bps. The 60 bps tier is
what clears the race's 20-trade bar: at 80 bps the bot made only 16 trades
on the dev window, below the bar, while 60 bps makes 30 for $0.13 less PnL.
No re-entry chasing, no leverage, no clock, no randomness: every decision
is integer arithmetic on closes the harness already sent, so two runs agree
byte for byte.

Money rules: at most two lots per symbol, $250 each, so no symbol ever
breaches the 50% weight cap; buys are sized down by the cash on hand and by
the weight room the shim reports. A lot exits only on its own trailing stop,
which sells that lot alone, so a deep dip can hold two lots with different
peaks and different exits.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SYMBOLS = ("NVDAX", "QQQX", "SPYX", "TSLAX")
MEDIAN_BARS = 120
# (dip below the trailing median in bps, lot size in quote units)
# Tuned on the dev window: the 60 bps tier fires on TSLAx pullbacks the
# 80 bps tier never sees, and the 100 bps tier scales into deep dips.
# Offline replay: +$4.78, 30 trades (vs +$4.86 / 16 trades at 80/120).
TIERS = ((60, 250_000_000), (100, 250_000_000))
TRAIL_BPS = 100
MAX_SLIPPAGE_BPS = 100
MIN_NOTIONAL = 1_000_000
MAX_ORDERS = 16


class Lot(object):
    """One filled buy: its symbol, raw qty, fill price, running peak, tier."""

    __slots__ = ("symbol", "qty", "entry", "peak", "tier", "sell_id", "exiting")

    def __init__(self, symbol, qty, entry, tier):
        self.symbol = symbol
        self.qty = qty
        self.entry = entry
        self.peak = entry
        self.tier = tier
        self.sell_id = None
        self.exiting = False


class DipHunter(object):
    def __init__(self):
        self.hist = {s: [] for s in SYMBOLS}
        self.last_t = {s: -1 for s in SYMBOLS}
        self.pending = {}  # client_id -> (symbol, tier) for buys not yet filled
        self.lots = []  # open Lot objects
        self.counter = 0

    def _next_id(self, prefix):
        self.counter += 1
        return "%s-%d" % (prefix, self.counter)

    def _median(self, closes):
        ordered = sorted(closes)
        return ordered[(len(ordered) - 1) // 2]

    def on_batch(self, state, batch):
        # 1. Reconcile the fills of the orders sent on the previous batch.
        # One pass: a filled buy opens its lot, a filled sell closes its lot,
        # a rejected sell re-arms its lot, a rejected buy drops its pending slot.
        for fill in batch.get("fills", []):
            cid = fill["client_id"]
            if fill["status"] == "filled":
                if fill["side"] == "buy":
                    wanted = self.pending.pop(cid, None)
                    if wanted is not None:
                        symbol, tier = wanted
                        price = int(fill["price"])
                        self.lots.append(Lot(symbol, int(fill["qty"]), price, tier))
                else:
                    for lot in list(self.lots):
                        if lot.sell_id == cid:
                            self.lots.remove(lot)
                            break
            else:
                self.pending.pop(cid, None)
                if fill["side"] == "sell":
                    for lot in self.lots:
                        if lot.sell_id == cid:
                            lot.exiting = False
                            lot.sell_id = None
                            break

        # 2. Record the fresh closes, one per symbol at most.
        for bar in batch.get("bars", []):
            symbol = bar["symbol"]
            if symbol in self.hist and int(bar["t"]) > self.last_t[symbol]:
                self.last_t[symbol] = int(bar["t"])
                self.hist[symbol].append(int(bar["c"]))
                if len(self.hist[symbol]) > MEDIAN_BARS:
                    del self.hist[symbol][:-MEDIAN_BARS]

        if state.warming_up:
            return []

        orders = []
        cash_left = state.cash
        room_left = {}

        # 3. Exits first: a lot whose close trails its peak by TRAIL_BPS sells.
        for lot in list(self.lots):
            if lot.exiting:
                continue
            close = state.close(lot.symbol)
            if close is None:
                continue
            if close > lot.peak:
                lot.peak = close
            if (lot.peak - close) * 10000 // lot.peak >= TRAIL_BPS:
                cid = self._next_id("sell")
                lot.sell_id = cid
                lot.exiting = True
                orders.append(
                    {
                        "side": "sell",
                        "client_id": cid,
                        "symbol": lot.symbol,
                        "qty": lot.qty,
                        "max_slippage_bps": MAX_SLIPPAGE_BPS,
                    }
                )

        # 4. Entries: one lot per tier per symbol, only on a real dip.
        for symbol in SYMBOLS:
            closes = self.hist[symbol]
            if len(closes) < MEDIAN_BARS:
                continue
            close = state.close(symbol)
            if close is None:
                continue
            median = self._median(closes)
            if median <= 0:
                continue
            dip_bps = (median - close) * 10000 // median
            if dip_bps <= 0:
                continue
            held = {lot.tier for lot in self.lots if lot.symbol == symbol}
            held |= {tier for (sym, tier) in self.pending.values() if sym == symbol}
            if symbol not in room_left:
                room_left[symbol] = state.weight_room(symbol)
            for tier, lot_size in TIERS:
                if dip_bps < tier or tier in held:
                    continue
                spend = lot_size
                if spend > cash_left:
                    spend = cash_left
                if spend > room_left[symbol]:
                    spend = room_left[symbol]
                if spend < MIN_NOTIONAL:
                    continue
                cid = self._next_id("buy")
                self.pending[cid] = (symbol, tier)
                cash_left -= spend
                room_left[symbol] -= spend
                orders.append(
                    {
                        "side": "buy",
                        "client_id": cid,
                        "symbol": symbol,
                        "notional_quote_units": spend,
                        "max_slippage_bps": MAX_SLIPPAGE_BPS,
                    }
                )
                if len(orders) >= MAX_ORDERS:
                    return orders

        return orders


BOT = DipHunter()


def on_batch(state, batch):
    return BOT.on_batch(state, batch)


makefun_bars.run(on_batch)
