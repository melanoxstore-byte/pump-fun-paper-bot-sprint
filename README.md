# Pump.fun 6H Paper Bot Sprint — Milestone-Graduation Bot

[![make.fun · u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8/melanoxstore-byte/pump-fun-paper-bot-sprint/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8/melanoxstore-byte/pump-fun-paper-bot-sprint/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8)

Entry for the make.fun bounty
[Pump.fun 6H Paper Bot Sprint: Free Entry, Top 3 Win](https://make.fun/bounty/u-bryanphan-pump-fun-6h-paper-bot-sprint-free-ac241ad8)
($2, 3 places paid, free entry; ends Wed 9 Dec 2026 05:45 UTC).

A deterministic paper-trading bot for the `agent-fun/replay/v2` harness
(`pumpfun-forward-6h`, ranked by net PnL, 10 SOL paper capital). Python 3,
standard library only.

## The idea: buy graduations, bank the spike, let a free remainder ride

A pump.fun coin proves itself by attracting real SOL into its bonding curve.
This bot only buys coins that *graduate*: their real SOL reserve crosses two
milestones (6, then 12 SOL) with a bounded price run-up between them, at
least ten distinct buyers, and positive net inflow since launch. That is a
reserve-growth signal — not a launch snipe (it never buys in the first
slots), not a momentum tape (no short-window acceleration test), and not a
dip buy (it never buys a coin that fell from a high).

The entry filter was chosen by measuring the kit's dev window (1,222 coins,
24h), not by guessing:

| Finding on the dev window | Number |
|---|---|
| Coins crossing 12 SOL of real reserves | 300 of 1,222 |
| Their median price 300 slots after crossing | 0.66× entry |
| Their median *peak* within 10,000 slots | 1.29× entry |
| Share peaking above 2× / 3× | 21% / 12% |
| Median peak, 20+ distinct buyers at crossing | 1.54× (31% above 2×) |
| Median peak, under 5 buyers at crossing | 1.00× |

So holding a graduated coin loses — the median halves — but the spike comes
first. The bot therefore buys the pullback (90% of the crossing price,
reserve still holding half the milestone) and banks early: 60% of the
tokens at +15% of cost, half of the rest at +60%,
and the remainder rides with a trailing stop (-10% off its best
value/cost ratio) and a breakeven guard, with no time limit, so it can
catch a completion. A hard stop (-10%), a rug guard (a single 5 SOL sell,
or net flow below -1.5 SOL over 100 slots), and a time exit before the
first rung banks (flat after 600 slots) bound every loss. Stakes are
0.015 SOL flat (v2 — the loss per trip is dominated by size-scaled curve
fees and our own orders' price impact, while the win rate does not depend
on size), plus 0.015 SOL more if
the reserve crosses 25 SOL while the price holds above entry. At most two
open positions may come from one 2000-slot cohort, so one hot minute
cannot fill the book.

Fees shape every size: each order pays 105,000 lamports of tx fees plus
~1.25% of curve fees each way, so no buy under 0.005 SOL is ever sent.

## Layout

- `main.py` — entrypoint: speaks the replay protocol through the vendored
  shim (`python3 -P -s main.py`, `PYTHONHASHSEED=0`).
- `strategy.py` — the strategy (`create_strategy(params)`; `on_batch`).
- `vendor/makefun_bot.py` — the kit's Python SDK shim, byte-identical.
- `check.py` — local checks: compiles everything, runs the bot twice over
  a synthetic hello + batches (create, milestone-crossing trades,
  complete), and asserts byte-identical replies, order caps, and no
  clock/randomness/env/network use.

## Run it

```sh
python3 check.py
```

## Backtest (dev window)

Measured with a Python port of the kit's replay engine (kept outside this
repository; it drives the same `strategy.py` in-process and matches the
kit's TypeScript simulator exactly on the equal-weight bot: -0.019283 SOL
on both). Full 24h dev window, no failed-tx draws:

- v1 (ladder +40%/+100%, stop -30%): net -0.816 SOL, 241 trips, 66 wins,
  max drawdown 8.7%.
- v2 (bank +25%/+60% early, tiered stakes by buyer count, ratio-based
  trailing stop, free-riding remainder): net -0.460 SOL, 227 trips,
  60 wins, max drawdown 5.0%.
- Final (v2 + pullback entry: buy only at 90% of the crossing price while
  the reserve holds half the milestone, within 6000 slots, with at least
  8 buyers; bank +15%/+60%, trail -10%, stop -15%): mean net **-0.272 SOL**
  over four failed-tx draws (worst -0.277, best -0.268), 172–175 coins,
  33–35 wins of ~174 trips, max drawdown 2.8%. The eight 6h slices score
  -0.004 to -0.079 SOL each, so the edge is not one lucky half — and no
  6h slice on the dev window is profitable, so the final window is a
  lottery ticket on a completion, not a money machine. The pullback alone
  accounts for most of the gain over buying the cross (-0.38 SOL mean);
  deeper pullbacks (0.80) catch falling knives instead (10% win rate).

For comparison on the same window, no failed draws: the kit's momentum
pilot -9.39 SOL (95% drawdown), reversion +0.87 SOL, sniper -0.49 SOL.
The dev window punishes holding; this bot is built to lose little while
keeping the remainder exposed to the few coins that run.

## v2 resubmission (2026-12-09) — smaller stakes, tighter stop, looser rug guard

Changes vs the shipped v1, all chosen by a coordinate sweep measured on a
train/validate split of the dev window (slices 0–3 vs 4–6) and kept only
when BOTH halves improved: stakes 0.015 SOL flat (was 0.06 full / 0.03
small tier, second tranche 0.015, was 0.06), hard stop -10% (was -15%),
rug guard single-sell 5 SOL (was 2 SOL). Why smaller stakes win: the loss
per trip is dominated by curve fees (~2.5% round trip) plus our own
orders' price impact, both scaling with size, while the win rate (~24%)
does not depend on size — so smaller stakes lose less per trip without
giving up any coin (coin count unchanged: 172–175). 0.015 SOL keeps a 50%
margin above the 0.01 SOL round-trip guardrail; a 0.01 SOL stake would sit
exactly on it. The tighter stop cuts losers that used to bleed to -15%;
the looser rug guard stops exiting on ordinary 2–5 SOL profit-taking.

Measured the same way as v1 (Python port of the kit's replay engine, four
failed-tx draws, full 24h dev window): mean net **-0.078 SOL** (worst
-0.088, best -0.072), 172–175 coins, 32–35 wins of ~174 trips, max
drawdown 0.9% — against v1's -0.272 SOL mean and 2.8% drawdown, a 71%
smaller loss. Per-6h-slice (no failed draws): -0.003, -0.014, -0.004,
-0.008, -0.010, -0.003, -0.013 SOL (mean -0.008, was -0.031) — every slice
better, worst slice -0.014 (was -0.079). Honest limit: no 6h slice is
profitable yet, so the final window (unseen 6h) stays a lottery ticket on
a completion; v2 only buys a cheaper ticket. Ideas that did NOT help and
were dropped: deeper/shallower pullbacks, bigger stakes, reversion-style
dip entries (small-size port: -0.091 SOL/slice mean, 1/7 slices positive),
re-entry after exit, removing the rug guard, looser trailing stops, and
quality filters that cut the coin count below the 20-coin guardrail
(max runup 0.30, graduation at 20 SOL — better PnL per coin but only
~6–8 coins per 6h slice, which risks failing the minimum-coins bar on the
final window).
