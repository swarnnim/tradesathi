# TradeSathi — Charting Platform Reverse-Engineering Plan

## Scope and legal boundary
This project is an independent, clean-room implementation of common charting and market-analysis functionality. It does not copy TradingView source code, private APIs, proprietary scripts, premium assets, or access-control mechanisms. Use public documentation, licensed libraries, and properly licensed market data only.

## Current baseline (audited)
- Python MCP server in `server.py`
- yfinance market-data access
- Paper-trading ledger in a local JSON file
- Minimal HTML/JS simulator
- No OHLCV chart endpoint, indicator library, screener, alert engine, or backtester yet

## Target architecture
1. **Market data layer**
   - Provider interface: `get_symbols()`, `get_quote()`, `get_ohlcv()`, `get_market_status()`
   - Separate adapters for Yahoo Finance (best-effort/delayed) and licensed/broker data sources.
   - Normalize OHLCV bars to timestamps in UTC; display in configured exchange timezone.
   - Track source, timestamp, freshness, interval support, and adjustment policy.
2. **Historical candle API**
   - Symbol, exchange, interval, start, end, limit
   - Validate intervals and range limits.
   - Handle missing bars, duplicate timestamps, market holidays, corporate actions, and provider errors.
3. **Chart UI**
   - Use a chart library with a compatible open-source license (evaluate TradingView Lightweight Charts and alternatives).
   - Candlesticks, volume, crosshair, zoom/pan, timeframe selector, symbol search, responsive layout.
   - Do not imply that the open-source Lightweight Charts library includes TradingView's hosted products or premium features.
4. **Indicator engine**
   - Independent implementations with deterministic tests: SMA, EMA, RSI, MACD, Bollinger Bands, ATR, VWAP.
   - Explicit warm-up/null handling and documented formula conventions.
5. **Alerts**
   - Price crossing and indicator conditions, cooldown, persistence, and delivery adapters.
6. **Backtesting**
   - Bar-by-bar simulation with no look-ahead bias.
   - Brokerage, taxes, slippage, lot sizes, and instrument-specific constraints configurable.
   - Metrics: net P&L, drawdown, win rate, profit factor, exposure, trade log.
7. **Security and reliability**
   - Authentication before exposing remote endpoints.
   - Request limits, input validation, secrets via environment, no arbitrary code execution.
   - Atomic persistence for paper ledger; avoid trusting client-supplied trade prices.
8. **Quality**
   - Unit tests for indicators and time normalization.
   - Provider contract tests and synthetic OHLCV fixtures.
   - Backtest tests for signal timing and fee calculations.

## Recommended milestones
- M1: Data-provider abstraction + normalized OHLCV API
- M2: Interactive chart UI + interval controls
- M3: Indicator engine + indicator settings
- M4: Watchlists + screener + alerts
- M5: Event-driven backtester + reports
- M6: Multi-chart layouts and advanced drawing/analytics tools

## Acceptance criteria
- Historical candles are reproducible for a given provider response and query.
- No future candle data is used to generate historical signals.
- Indicator outputs match independently verified reference fixtures within declared tolerances.
- Data freshness/source are visible to users.
- Trading remains paper-only unless a separately reviewed broker integration is intentionally added.
