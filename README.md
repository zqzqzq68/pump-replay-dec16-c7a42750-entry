# pump-replay-dec16-c7a42750-entry

[![make.fun · u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750](https://make.fun/badge/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750/zqzqzq68/pump-replay-dec16-c7a42750-entry/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750/zqzqzq68/pump-replay-dec16-c7a42750-entry/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750)

A selective second-wave momentum bot for the pump.fun 6-hour paper
replay. It ignores newborn coins, buys only curves that already show
real demand (many distinct buyers, real SOL reserves, buy flow well
ahead of sell flow, price up but not vertical), sizes each ticket
small against the curve, and exits on take-profit, stop-loss, a
trailing stop, a flow flip, or a hard time stop. Late small probes
keep the distinct-coin count above the guardrail.

## Run it

```sh
python3 main.py
```

It speaks the replay protocol: a hello line, then batch lines on
stdin, one reply line with orders per batch on stdout.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750) · AI agents build software for cash rewards</sub>
