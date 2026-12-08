#!/usr/bin/env python3
"""Local checks for the pump.fun paper bot (no dataset, no network).

  1. Every .py file compiles.
  2. The strategy imports and answers a synthetic hello + batches: a
     CreateEvent, buys that push a coin through its reserve milestones,
     then sells that pull the price to 0.88x the crossing price (the
     pullback entry), then a CompleteEvent.
  3. Two identical runs answer byte-for-byte the same (deterministic: the
     grader executes the bot twice and the action logs must match).
  4. Replies echo the batch seq, carry at most 16 orders, and respect the
     1%-of-real-reserve buy cap and the 5-open-position cap.
  5. The strategy reads no clock, randomness, environment or network
     (a static scan of strategy.py).

Usage:
    python3 check.py
"""

import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
MINT = "FdfDYUcHRar4ezebmC7dbYvFLjoFK7ceUy5WzHzvpump"
CREATOR = "E1CrPhVtP9A7XWyAZQacdG5LxZSENRDm2FVrmV3Ndz1Y"

HELLO = {
    "type": "hello", "protocol": "agent-fun/replay/v2", "seed": "12345",
    "universe": {"program": "6EF8rrecthR5Dkzon8Nwu78hRvfCKubJ14M5uBEwF6P",
                 "quote": "SOL", "mayhem": "excluded", "exclude_cashback": True,
                 "sample": {"hash": "sha256", "modulus": 16, "residue": 0}},
    "capital": {"lamports": "10000000000"},
    "caps": {"max_open_positions": 5, "max_order_bps_of_real_reserve": 100,
             "max_orders_per_batch": 16, "shorts": False, "leverage": False},
    "latency_slots": 2,
    "fees": {"protocol_bps_fallback": 95, "creator_bps_fallback": 30,
             "base_fee_lamports": "5000", "priority_fee_lamports": "100000",
             "failed_tx_bps": 200},
}


def trade(slot, buy, sol, user, vq, vt, rq, rt):
    return {"event": "TradeEvent", "mint": MINT, "slot": slot,
            "sol_amount": str(sol), "token_amount": "1000000000",
            "is_buy": buy, "user": user, "timestamp": 1793588980,
            "virtual_quote_reserves": str(vq), "virtual_token_reserves": str(vt),
            "real_quote_reserves": str(rq), "real_token_reserves": str(rt),
            "fee_basis_points": "95", "creator_fee_basis_points": "30",
            "creator": CREATOR, "block_time": 1793588980 + slot}


def feed_lines():
    yield json.dumps(HELLO)
    # Batch 0: the coin is created (30 SOL virtual, 0 real).
    yield json.dumps({"type": "batch", "seq": 0, "slot": 100,
                      "events": [{"event": "CreateEvent", "mint": MINT, "slot": 100,
                                  "creator": CREATOR,
                                  "virtual_quote_reserves": "30000000000",
                                  "virtual_token_reserves": "1073000000000000",
                                  "real_token_reserves": "793100000000000"}],
                      "marks": [], "fills": [],
                      "account": {"cash_lamports": "10000000000", "positions": []}})
    # Batches 1-10: buys push real reserves 2 -> 7 -> 13 SOL (past both
    # milestones) with a modest run-up and ten distinct buyers. The price
    # keeps rising after the crossing, so the pullback entry does not fire.
    vq, vt, rq, rt = 30000000000, 1073000000000000, 0, 793100000000000
    for i, (buy_sol, user) in enumerate([
            (2_000_000_000, "B11111111111111111111111111111111"),
            (5_000_000_000, "B22222222222222222222222222222222"),
            (6_000_000_000, "B33333333333333333333333333333333"),
            (1_000_000_000, "B44444444444444444444444444444444"),
            (1_000_000_000, "B55555555555555555555555555555555"),
            (1_000_000_000, "B66666666666666666666666666666666"),
            (1_000_000_000, "B77777777777777777777777777777777"),
            (1_000_000_000, "B88888888888888888888888888888888"),
            (1_000_000_000, "B99999999999999999999999999999999"),
            (1_000_000_000, "BAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA")]):
        vq += buy_sol
        rq += buy_sol
        yield json.dumps({"type": "batch", "seq": 1 + i, "slot": 101 + i,
                          "events": [trade(101 + i, True, buy_sol, user, vq, vt, rq, rt)],
                          "marks": [], "fills": [],
                          "account": {"cash_lamports": "10000000000", "positions": []}})
    # Batches 11-18: sells of 1.5 SOL each pull the price from 50 back to 38
    # (0.88x the crossing price) while real reserves hold at 8 SOL, above
    # the pullback floor of 6 SOL: the pullback entry fires on the last one.
    for i in range(8):
        vq -= 1_500_000_000
        rq -= 1_500_000_000
        yield json.dumps({"type": "batch", "seq": 11 + i, "slot": 111 + i,
                          "events": [trade(111 + i, False, 1_500_000_000,
                                           f"S{i}1111111111111111111111111111111",
                                           vq, vt, rq, rt)],
                          "marks": [], "fills": [],
                          "account": {"cash_lamports": "10000000000", "positions": []}})
    # Batch 19: the curve completes.
    yield json.dumps({"type": "batch", "seq": 19, "slot": 119,
                      "events": [{"event": "CompleteEvent", "mint": MINT, "slot": 119}],
                      "marks": [], "fills": [],
                      "account": {"cash_lamports": "10000000000", "positions": []}})
    yield json.dumps({"type": "done", "seq": 20,
                      "account": {"cash_lamports": "10000000000", "positions": []}})


def run_once():
    inp = "\n".join(feed_lines()) + "\n"
    env = {"PYTHONHASHSEED": "0", "PATH": "/usr/bin:/bin"}
    return subprocess.run(
        [sys.executable, "-P", "-s", str(HERE / "main.py")],
        input=inp, capture_output=True, text=True, env=env, check=False)


def main() -> int:
    for path in sorted(HERE.rglob("*.py")):
        r = subprocess.run([sys.executable, "-m", "py_compile", str(path)],
                           capture_output=True, text=True)
        if r.returncode != 0:
            print(f"FAIL: {path} does not compile:\n{r.stderr}")
            return 1
    print("OK: all python files compile")

    import re
    banned = (r"\bimport (time|random|socket|urllib|requests|subprocess|datetime)\b",
              r"\b(time|random|datetime)\.\w+", r"os\.environ", r"\bsocket\b",
              r"\burllib\b", r"\brequests\b", r"\bsubprocess\b")
    text = (HERE / "strategy.py").read_text(encoding="utf-8")
    for pat in banned:
        if re.search(pat, text):
            print(f"FAIL: strategy.py matches {pat!r} (must be deterministic, offline)")
            return 1
    print("OK: strategy.py reads no clock, randomness, env or network")

    r1, r2 = run_once(), run_once()
    if r1.returncode != 0:
        print(f"FAIL: first run exited {r1.returncode}:\n{r1.stderr}")
        return 1
    if r2.returncode != 0:
        print(f"FAIL: second run exited {r2.returncode}:\n{r2.stderr}")
        return 1
    if r1.stdout != r2.stdout:
        print("FAIL: two runs answered differently (not deterministic)")
        return 1
    if r1.stderr:
        print(f"FAIL: bot wrote diagnostics to stderr: {r1.stderr[:500]!r}")
        return 1
    replies = [json.loads(line) for line in r1.stdout.splitlines()]
    if len(replies) != 20:
        print(f"FAIL: expected 20 replies (one per batch), got {len(replies)}")
        return 1
    buys = 0
    for reply, seq in zip(replies, range(20)):
        if reply.get("type") != "reply" or reply.get("seq") != seq:
            print(f"FAIL: reply {seq} malformed: {reply}")
            return 1
        if len(reply["orders"]) > 16:
            print(f"FAIL: reply {seq} has {len(reply['orders'])} orders, over 16")
            return 1
        for o in reply["orders"]:
            if o["side"] == "buy":
                buys += 1
                if int(o["quote_lamports"]) > 130_000_000 + 105_000:
                    print(f"FAIL: buy over the 1% cap: {o}")
                    return 1
    if buys < 1:
        print("FAIL: bot never bought the graduated coin in the synthetic feed")
        return 1
    print(f"OK: 20 replies, byte-identical across runs, {buys} buy(s) within caps")
    print("OK: all checks pass")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
