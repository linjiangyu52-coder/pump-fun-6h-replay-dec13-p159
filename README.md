# Probe, Prove, Press — Pump.fun 6h Paper Replay Bot

[![make.fun competition](https://make.fun/badge/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750)
[![rank](https://make.fun/badge/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750/linjiangyu52-coder/pump-fun-6h-replay-dec13-p159/rank.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750)
[![reward](https://make.fun/badge/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750/linjiangyu52-coder/pump-fun-6h-replay-dec13-p159/reward.svg)](https://make.fun/bounty/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750)

A deterministic paper-trading bot for make.fun's `pumpfun-replay` template.
Young curves with broad, fast net inflow get a small probe; only probes
that prove themselves within ~100 slots are pressed up a size ladder
(capped by the 1%-of-real-reserve rule), while near-completion curves
with positive inflow enter at moderate size directly. Exits are
mechanical: stop-loss, trailing exit, drain exit, stall and max-hold.

Entry point: `main.py` (Python, standard library only, plus the vendored
make.fun bot shim in `vendor/makefun_bot.py`).

Competition: https://make.fun/bounty/u-bryanphan-pump-fun-6h-free-paper-replay-top-c7a42750
