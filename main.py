#!/usr/bin/env python3
"""Selective second-wave momentum bot for the pump.fun 6h paper replay.

Protocol: newline JSON on stdin. First a hello line, then batch lines
(each with seq, slot, events, marks, fills, account). We answer every
batch with one reply line echoing seq and carrying our orders.

Idea: most fresh coins die. We only buy coins that already proved real
demand (several distinct buyers, real SOL in the curve, buy flow well
ahead of sell flow, price up but not yet vertical), size small against
the curve, and leave fast: take profit, stop loss, trailing stop, or a
hard time stop. Small probe buys late in the window keep the distinct
coin count above the guardrail without risking much.
"""
import json
import sys

SOL = 1_000_000_000


class Coin:
    __slots__ = ("mint", "born_slot", "first_price", "price", "peak_price",
                 "real_sol", "buyers", "buy_sol", "sell_sol", "trades",
                 "last_slot", "recent", "creator", "creator_bought")

    def __init__(self, mint, slot):
        self.mint = mint
        self.born_slot = slot
        self.first_price = 0.0
        self.price = 0.0
        self.peak_price = 0.0
        self.real_sol = 0.0
        self.buyers = set()
        self.buy_sol = 0.0
        self.sell_sol = 0.0
        self.trades = 0
        self.last_slot = slot
        self.recent = []          # (slot, signed_sol) flow window
        self.creator = None
        self.creator_bought = False


class Bot:
    def __init__(self):
        self.coins = {}
        self.positions = {}       # mint -> dict(entry_price, slot, peak, tokens, cost)
        self.pending = {}         # client_id -> (side, mint, slot)
        self.pending_mints = set()
        self.traded = set()       # mints we have ever bought
        self.done = set()         # mints we exited; never rebuy
        self.counter = 0
        self.start_slot = None
        self.cash = 10.0 * SOL

    # ---------- bookkeeping ----------
    def coin(self, mint, slot):
        c = self.coins.get(mint)
        if c is None:
            c = Coin(mint, slot)
            self.coins[mint] = c
        return c

    def on_event(self, ev, slot):
        kind = ev.get("event")
        mint = ev.get("mint")
        if not mint:
            return
        c = self.coin(mint, slot)
        c.last_slot = slot
        if kind == "CreateEvent":
            c.creator = ev.get("creator") or ev.get("user")
            vs = int(ev.get("virtual_sol_reserves") or 0)
            vt = int(ev.get("virtual_token_reserves") or 0)
            if vt > 0 and vs > 0:
                c.price = vs / vt
                c.first_price = c.price
                c.peak_price = c.price
        elif kind == "TradeEvent":
            vs = int(ev.get("virtual_sol_reserves") or 0)
            vt = int(ev.get("virtual_token_reserves") or 0)
            if vt > 0 and vs > 0:
                c.price = vs / vt
                if c.first_price == 0.0:
                    c.first_price = c.price
                if c.price > c.peak_price:
                    c.peak_price = c.price
            c.real_sol = int(ev.get("real_sol_reserves") or 0) / SOL
            amount = int(ev.get("sol_amount") or 0) / SOL
            c.trades += 1
            if ev.get("is_buy"):
                c.buy_sol += amount
                user = ev.get("user")
                if user:
                    c.buyers.add(user)
                    if c.creator and user == c.creator:
                        c.creator_bought = True
                c.recent.append((slot, amount))
            else:
                c.sell_sol += amount
                c.recent.append((slot, -amount))
            # keep only the last ~600 slots of flow
            cutoff = slot - 600
            while c.recent and c.recent[0][0] < cutoff:
                c.recent.pop(0)
        elif kind == "CompleteEvent":
            c.real_sol = 0.0

    def on_fills(self, fills, slot):
        for f in fills:
            cid = f.get("client_id", "")
            info = self.pending.pop(cid, None)
            if info:
                self.pending_mints.discard(info[1])
            if f.get("status") != "filled":
                continue
            mint = f.get("mint")
            tokens = int(f.get("token_amount") or 0)
            quote = int(f.get("quote_lamports") or 0)
            if f.get("side") == "buy" and tokens > 0:
                self.positions[mint] = {
                    "entry_price": quote / tokens,
                    "slot": slot,
                    "peak": quote / tokens,
                    "tokens": tokens,
                    "cost": quote,
                }
                self.traded.add(mint)
            elif f.get("side") == "sell":
                self.positions.pop(mint, None)
                self.done.add(mint)

    def sync_account(self, account, slot):
        if not account:
            return
        self.cash = int(account.get("cash_lamports") or self.cash)
        held = {}
        for p in account.get("positions", []):
            held[p["mint"]] = p
        for mint in list(self.positions):
            if mint not in held and mint not in self.pending_mints:
                # flattened or completed by the harness
                self.positions.pop(mint, None)
                self.done.add(mint)
        for mint, p in held.items():
            tokens = int(p.get("token_amount") or 0)
            cost = int(p.get("cost_lamports") or 0)
            if mint not in self.positions and tokens > 0:
                price = cost / tokens if cost else 0.0
                self.positions[mint] = {
                    "entry_price": price, "slot": slot, "peak": price,
                    "tokens": tokens, "cost": cost,
                }
                self.traded.add(mint)
            elif mint in self.positions:
                self.positions[mint]["tokens"] = tokens

    # ---------- decisions ----------
    def flow(self, c, slot, span):
        buy = sell = 0.0
        for s, amt in c.recent:
            if slot - s <= span:
                if amt > 0:
                    buy += amt
                else:
                    sell -= amt
        return buy, sell

    def exit_orders(self, slot):
        orders = []
        for mint, pos in list(self.positions.items()):
            if mint in self.pending_mints:
                continue
            c = self.coins.get(mint)
            if c is None or c.price <= 0 or pos["entry_price"] <= 0:
                continue
            if c.price > pos["peak"]:
                pos["peak"] = c.price
            gain = c.price / pos["entry_price"] - 1.0
            from_peak = c.price / pos["peak"] - 1.0 if pos["peak"] else 0.0
            held = slot - pos["slot"]
            buy, sell = self.flow(c, slot, 150)
            reason = None
            if gain >= 0.22:
                reason = "take_profit"
            elif gain <= -0.09:
                reason = "stop_loss"
            elif gain >= 0.10 and from_peak <= -0.06:
                reason = "trailing"
            elif held >= 600:
                reason = "time_stop"
            elif held >= 180 and gain < 0.02 and sell > buy * 1.4 and sell > 0.3:
                reason = "flow_flip"
            elif held >= 350 and gain < 0.0:
                reason = "stale_loser"
            if reason and pos["tokens"] > 0:
                self.counter += 1
                cid = "s%d" % self.counter
                orders.append({
                    "side": "sell", "client_id": cid, "mint": mint,
                    "token_amount": str(pos["tokens"]),
                    "max_slippage_bps": 1500,
                })
                self.pending[cid] = ("sell", mint, slot)
                self.pending_mints.add(mint)
        return orders

    def entry_score(self, c, slot):
        """Return (score, size_sol) or None."""
        if c.price <= 0 or c.first_price <= 0:
            return None
        age = slot - c.born_slot
        if age < 200 or age > 3000:
            return None
        if c.real_sol < 10.0 or c.real_sol > 70.0:
            return None
        if len(c.buyers) < 18:
            return None
        runup = c.price / c.first_price
        if runup < 1.15 or runup > 2.2:
            return None
        dip = c.price / c.peak_price if c.peak_price else 1.0
        if dip < 0.55 or dip > 0.78:
            return None  # buy the washout of a proven coin, not the top
        buy, sell = self.flow(c, slot, 300)
        if buy < 1.0 or buy < sell * 2.0:
            return None
        if c.sell_sol > c.buy_sol * 0.6:
            return None
        score = (len(c.buyers) * 1.0 + buy * 2.0 + c.real_sol * 0.15
                 + (runup - 1.0) * 4.0)
        if c.creator_bought:
            score += 3.0
        size = min(0.16, max(0.05, c.real_sol * 0.006))
        return score, size

    def probe_candidate(self, c, slot):
        if c.price <= 0 or c.first_price <= 0:
            return None
        age = slot - c.born_slot
        if age < 8 or age > 4000:
            return None
        if c.real_sol < 2.0 or len(c.buyers) < 5:
            return None
        runup = c.price / c.first_price
        if runup < 1.1 or runup > 2.6:
            return None
        buy, sell = self.flow(c, slot, 300)
        if buy < sell * 1.5:
            return None
        return len(c.buyers) + buy, 0.025

    def entry_orders(self, slot, room):
        if room <= 0:
            return []
        elapsed = slot - (self.start_slot or slot)
        if len(self.traded) >= 70:
            return []
        need_probes = len(self.traded) < 24 and elapsed > 30000
        scored = []
        for mint, c in self.coins.items():
            if mint in self.positions or mint in self.pending_mints:
                continue
            if mint in self.done or mint in self.traded:
                continue
            if slot - c.last_slot > 400:
                continue
            got = self.entry_score(c, slot)
            if got:
                scored.append((got[0], mint, got[1]))
            elif need_probes:
                got = self.probe_candidate(c, slot)
                if got:
                    scored.append((got[0] - 100.0, mint, got[1]))
        scored.sort(reverse=True)
        orders = []
        for _score, mint, size_sol in scored[:room]:
            lamports = int(size_sol * SOL)
            if lamports > self.cash // 4:
                lamports = self.cash // 4
            if lamports < 15_000_000:  # keep round trips above 0.01 SOL
                continue
            self.counter += 1
            cid = "b%d" % self.counter
            orders.append({
                "side": "buy", "client_id": cid, "mint": mint,
                "quote_lamports": str(lamports),
                "max_slippage_bps": 1200,
            })
            self.pending[cid] = ("buy", mint, slot)
            self.pending_mints.add(mint)
            self.traded.add(mint)
        return orders

    def handle_batch(self, msg):
        slot = int(msg.get("slot") or 0)
        if self.start_slot is None:
            self.start_slot = slot
        for ev in msg.get("events", []):
            self.on_event(ev, slot)
        for mark in msg.get("marks", []):
            c = self.coin(mark["mint"], slot)
            vt = int(mark.get("virtual_token_reserves") or 0)
            vq = int(mark.get("virtual_quote_reserves") or 0)
            if vt > 0 and vq > 0:
                c.price = vq / vt
                if c.first_price == 0.0:
                    c.first_price = c.price
                if c.price > c.peak_price:
                    c.peak_price = c.price
            c.real_sol = int(mark.get("real_quote_reserves") or 0) / SOL
        self.on_fills(msg.get("fills", []), slot)
        self.sync_account(msg.get("account"), slot)
        # forget stale pending orders (latency is 2 slots; 80 is generous)
        for cid, (_side, mint, sent) in list(self.pending.items()):
            if slot - sent > 80:
                self.pending.pop(cid, None)
                self.pending_mints.discard(mint)
        orders = self.exit_orders(slot)
        open_count = len(self.positions) + sum(
            1 for s, _m, _t in self.pending.values() if s == "buy")
        room = max(0, 5 - open_count)
        if len(orders) < 16:
            orders.extend(self.entry_orders(slot, min(room, 16 - len(orders))))
        return {"type": "reply", "seq": msg.get("seq", 0), "orders": orders[:16]}


def main():
    bot = Bot()
    out = sys.stdout
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except ValueError:
            continue
        kind = msg.get("type")
        if kind == "hello":
            capital = (msg.get("capital") or {}).get("lamports")
            if capital:
                bot.cash = int(capital)
            continue
        if kind == "batch":
            reply = bot.handle_batch(msg)
            out.write(json.dumps(reply, separators=(",", ":")) + "\n")
            out.flush()
        elif kind == "done":
            break


if __name__ == "__main__":
    main()
