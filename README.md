# Binance Spot Paper Monitor

Paper-only Binance Spot USDT scanner. It uses public endpoints only; no API keys or order endpoints.

- Screens all eligible Spot USDT symbols using 24-hour ticker data.
- Calculates 1-hour EMA20/EMA50, RSI14, MACD histogram, ATR14 and relative volume for the 30 highest-volume eligible pairs.
- GitHub Actions schedule target: every 15 minutes.
- $100 paper equity; maximum one long position; 1% risk budget; 30% max position notional; 1.5 ATR stop; 2R target; estimated 0.1% fee per side.
- Persists state in data/state.json and report in reports/latest.md.
- Stops processing after 24 hours from manual session start.

## Start it
Open Actions → Binance Spot Paper Monitor → Run workflow on main. Leave start_session=true and run once. This resets the paper ledger to $100 and starts the 24-hour window. Do not start it again unless you intentionally want a fresh session.

GitHub scheduled workflows are best-effort and can be delayed; */15 is a target cadence, not a guaranteed exact 15-minute service. Detailed indicator analysis is limited to the 30 highest-volume pairs after the full eligible USDT universe is screened. Simulated execution is simplified and is not a guarantee of real fills or profitability.
