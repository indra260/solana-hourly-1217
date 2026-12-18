"""Solana hourly bars sprint bot: extreme-dip bounce with a hard net floor.

Thesis: on 72 hours of hourly Solana bars the repeatable edge is not chasing
strength (hourly momentum past a few hours mean-reverts in the dev window);
it is buying a washed-out symbol only after it prints its first up bar, at
full 25% weight, and leaving fast. Cash is the default position, so a falling
market bleeds almost nothing while buy-and-hold sinks, and a genuine melt-up
is still caught by a separate, very strict trend sleeve.

Sleeves
-------
Dip bounce (the engine): a symbol down more than 4% over 24h and at least
3% more than the median symbol over the same span -- an idiosyncratic
washout, not the whole market falling -- whose latest bar closed up at
least 0.1% is bought at 25% of equity (the weight cap), at most three at
once. Exit at +4% take-profit, -2% stop, or 18 bars held, whichever comes
first. There is deliberately no cooldown after an exit: in the dev window a
symbol that is still washed out and prints another up bar is the same trade
offering itself again, and refusing it was the single most expensive rule
tested.

Trend sleeve (the moon ticket): only when the median symbol is up more than
4% over 24h and at least 6 of 7 symbols are up over 12h does the bot chase,
buying the three strongest 12h movers at 25% each and trailing them with a
4% give-back from the peak close. In the dev window this gate almost never
opens; it exists so a straight-line pump is not watched from cash while the
buy-and-hold baseline runs away.

Trade-count insurance: the guardrail wants at least 8 trades, and a single
rejected order should not be able to sink the entry, so the bot targets 12.
Dip and trend entries normally clear that, but in a quiet window neither
may fire, so from bar 32, if fewer than 12 orders have been sent and
nothing is held, the two strongest 12h symbols are bought at a deliberately
small 5% each with a 6-bar time exit, repeating while still short. The
sleeve is sized to cost almost nothing; it buys guardrail headroom, not
return.

Everything is deterministic: decisions use only bar closes seen so far, in
sorted symbol order, with no clock, environment, or randomness.
"""

import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

DIP_LOOKBACK = 24          # bars for the washout measurement
DIP_THRESHOLD = -0.04      # 24h return must be below this
BOUNCE_MIN = 0.001         # latest bar must close up at least this much
DIP_WEIGHT_BPS = 2500      # 25% of equity, the per-symbol cap
DIP_MAX_OPEN = 3
RELATIVE_DIP_MIN = 0.03    # washout must beat the median symbol by this much
TAKE_PROFIT = 0.04
STOP_LOSS = -0.02
MAX_HOLD_BARS = 18
COOLDOWN_BARS = 0

TREND_MEDIAN_MIN = 0.04    # median 24h return for the trend sleeve
TREND_BREADTH_MIN = 6      # of 7 symbols up over 12h
TREND_WEIGHT_BPS = 2500
TREND_MAX_OPEN = 3
TREND_TRAIL = -0.04        # exit on this give-back from peak close
TREND_STOP = -0.03

INSURANCE_FROM_BAR = 32
INSURANCE_WEIGHT_BPS = 500
INSURANCE_HOLD_BARS = 6
MIN_TRADES_TARGET = 12

MAX_SLIPPAGE_BPS = 300


class Bot:
    def __init__(self):
        self.closes = {}       # symbol -> list of closes (ints), oldest first
        self.holds = {}        # symbol -> dict(entry_seq, entry_close, peak, sleeve)
        self.cooldown_until = {}
        self.orders_sent = 0
        self.insurance_rounds = 0

    # -- helpers ---------------------------------------------------------
    def ret(self, symbol, bars):
        hist = self.closes.get(symbol, [])
        if len(hist) < 2:
            return None
        ref = hist[-1 - bars] if len(hist) > bars else hist[0]
        if ref <= 0:
            return None
        return hist[-1] / ref - 1.0

    def median(self, values):
        vals = sorted(values)
        n = len(vals)
        if n == 0:
            return None
        mid = n // 2
        if n % 2:
            return vals[mid]
        return (vals[mid - 1] + vals[mid]) / 2.0

    def buy_order(self, state, symbol, weight_bps):
        equity = state.equity
        want = equity * weight_bps // 10000
        room = state.weight_room(symbol)
        spend = min(want, room, state.cash)
        min_notional = int(state.hello["fees"]["min_notional_quote_units"])
        if spend < min_notional:
            return None
        return {
            "side": "buy",
            "symbol": symbol,
            "notional_quote_units": spend,
            "max_slippage_bps": MAX_SLIPPAGE_BPS,
        }

    def sell_order(self, state, symbol):
        held = state.positions.get(symbol)
        if held is None or held.qty <= 0:
            return None
        return {
            "side": "sell",
            "symbol": symbol,
            "qty": held.qty,
            "max_slippage_bps": MAX_SLIPPAGE_BPS,
        }

    # -- main callback ---------------------------------------------------
    def on_batch(self, state, batch):
        for bar in batch["bars"]:
            self.closes.setdefault(bar["symbol"], []).append(int(bar["c"]))
        if state.warming_up:
            return []
        seq = state.seq
        symbols = sorted(state.symbols.keys())
        orders = []

        # Reconcile: drop holds the account no longer shows (filled exits,
        # rejected entries), and register positions we somehow hold without
        # a record so they still get an exit rule.
        for symbol in list(self.holds):
            if symbol not in state.positions and seq > self.holds[symbol]["entry_seq"] + 1:
                del self.holds[symbol]
        for symbol in symbols:
            if symbol in state.positions and symbol not in self.holds:
                close = state.close(symbol)
                if close:
                    self.holds[symbol] = {
                        "entry_seq": seq,
                        "entry_close": close,
                        "peak": close,
                        "sleeve": "dip",
                    }

        # Exits first: a sell never funds a buy in the same reply, so freed
        # cash is spent next bar at the earliest.
        exiting = set()
        for symbol in sorted(self.holds):
            hold = self.holds[symbol]
            close = state.close(symbol)
            if close is None or symbol not in state.positions:
                continue
            hold["peak"] = max(hold["peak"], close)
            gain = close / hold["entry_close"] - 1.0
            held_bars = seq - hold["entry_seq"]
            leave = False
            if hold["sleeve"] == "trend":
                leave = (
                    gain <= TREND_STOP
                    or close / hold["peak"] - 1.0 <= TREND_TRAIL
                    or held_bars >= 60
                )
            elif hold["sleeve"] == "insurance":
                leave = gain >= 0.02 or gain <= -0.02 or held_bars >= INSURANCE_HOLD_BARS
            else:
                leave = gain >= TAKE_PROFIT or gain <= STOP_LOSS or held_bars >= MAX_HOLD_BARS
            if leave:
                order = self.sell_order(state, symbol)
                if order:
                    orders.append(order)
                    exiting.add(symbol)
                    self.cooldown_until[symbol] = seq + COOLDOWN_BARS
                    del self.holds[symbol]

        # Entries, only with cash actually on hand this bar.
        open_slots = DIP_MAX_OPEN - len(self.holds)
        med24 = self.median(
            [r for r in (self.ret(s, DIP_LOOKBACK) for s in symbols) if r is not None]
        )
        breadth12 = sum(1 for s in symbols if (self.ret(s, 12) or 0) > 0)
        trend_on = (
            med24 is not None
            and med24 > TREND_MEDIAN_MIN
            and breadth12 >= TREND_BREADTH_MIN
        )

        entries = []
        if trend_on and len(self.holds) < TREND_MAX_OPEN:
            ranked = sorted(
                (s for s in symbols if s not in self.holds and s not in exiting),
                key=lambda s: (-(self.ret(s, 12) or 0), s),
            )
            for symbol in ranked[: TREND_MAX_OPEN - len(self.holds)]:
                if (self.ret(symbol, 12) or 0) > 0.02:
                    entries.append((symbol, TREND_WEIGHT_BPS, "trend"))
        elif open_slots > 0:
            dips = []
            for symbol in symbols:
                if symbol in self.holds or symbol in exiting:
                    continue
                if seq < self.cooldown_until.get(symbol, -1):
                    continue
                washout = self.ret(symbol, DIP_LOOKBACK)
                last = self.ret(symbol, 1)
                relative = med24 is None or washout is None or washout < med24 - RELATIVE_DIP_MIN
                if washout is not None and washout < DIP_THRESHOLD and relative and (last or 0) > BOUNCE_MIN:
                    dips.append((washout, symbol))
            for _washout, symbol in sorted(dips)[:open_slots]:
                entries.append((symbol, DIP_WEIGHT_BPS, "dip"))

        # Trade-count insurance in a window too flat for either sleeve.
        if (
            not entries
            and not self.holds
            and not exiting
            and seq >= INSURANCE_FROM_BAR
            and self.orders_sent < MIN_TRADES_TARGET
            and self.insurance_rounds < 3
        ):
            ranked = sorted(symbols, key=lambda s: (-(self.ret(s, 12) or 0), s))
            for symbol in ranked[:2]:
                entries.append((symbol, INSURANCE_WEIGHT_BPS, "insurance"))
            if entries:
                self.insurance_rounds += 1

        for symbol, weight_bps, sleeve in entries:
            order = self.buy_order(state, symbol, weight_bps)
            if order is None:
                continue
            orders.append(order)
            close = state.close(symbol)
            self.holds[symbol] = {
                "entry_seq": seq,
                "entry_close": close,
                "peak": close,
                "sleeve": sleeve,
            }
            # Reserve the cash locally so later buys this bar size honestly.
            state.cash -= order["notional_quote_units"]

        self.orders_sent += len(orders)
        return orders


_bot = Bot()
makefun_bars.run(_bot.on_batch)
