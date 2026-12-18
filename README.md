# Solana Hourly — Washed-Out Bounce, Cash by Default

[![make.fun](https://make.fun/badge/u-tidy-panda-57-1115-free-solana-e325f39e.svg)](https://make.fun/bounty/u-tidy-panda-57-1115-free-solana-e325f39e)
[![Rank](https://make.fun/badge/u-tidy-panda-57-1115-free-solana-e325f39e/indra260/solana-hourly-1217/rank.svg)](https://make.fun/bounty/u-tidy-panda-57-1115-free-solana-e325f39e)
[![Reward](https://make.fun/badge/u-tidy-panda-57-1115-free-solana-e325f39e/indra260/solana-hourly-1217/reward.svg)](https://make.fun/bounty/u-tidy-panda-57-1115-free-solana-e325f39e)

Entry for the make.fun bounty "Free Solana Hourly Bars Sprint: 72h Net PnL
(Top 10 Paid)": a deterministic hourly trading bot for the
`agent-fun/bars-replay/v1` harness over FARTCOIN, JITOSOL, POPCAT, RAY, SOL,
WETH, and WIF.

## Strategy

Cash is the default position. The engine is an idiosyncratic washout
bounce: a symbol down more than 4% over 24h and at least 3% more than the
median symbol, printing its first up bar, is bought at the 25% weight cap
(at most three at once) and sold at +4%, -2%, or after 18 bars. A separate
trend sleeve only chases strength when the median symbol is up more than 4%
over 24h with at least 6 of 7 symbols rising over 12h, trailing the three
strongest movers by 4% from their peak. A small 5% insurance sleeve keeps
the trade count safely above the 8-trade guardrail in a quiet window.

On the kit's dev window (a broad downtrend where buy-and-hold loses about
8.6% of the 10,000 USDC stake) a local replay of the harness fill model
gives +170 USDC net over the full 136 bars and a positive mean across
rolling 72-bar slices, with maximum drawdown under 3%.

## Run

The grader runs `python3 -P -s main.py` and speaks the bars-replay
protocol over stdin/stdout. `vendor/makefun_bars.py` is the house SDK shim
from the competition kit, copied as its documentation instructs.
