# Market Data Contract

The charting frontend must depend on normalized application data, not on a particular vendor SDK.

## OHLCV bar
```json
{
  "symbol": "RELIANCE",
  "exchange": "NSE",
  "interval": "5m",
  "timestamp": "2026-12-01T09:15:00Z",
  "open": 1234.5,
  "high": 1240.0,
  "low": 1230.0,
  "close": 1238.2,
  "volume": 123456,
  "source": "provider-name",
  "is_delayed": true
}
```

## Required rules
- Timestamp denotes the start of the bar in UTC.
- Prices must be finite numbers; volume must be non-negative.
- OHLC constraints: high >= max(open, close), low <= min(open, close), high >= low.
- A bar must have a unique symbol/exchange/interval/timestamp key.
- Provider delays and missing data must not be concealed.
- Provider licensing and redistribution terms must be checked before production use.

## Provider interface
- `quote(symbol, exchange)`
- `candles(symbol, exchange, interval, start, end, limit)`
- `symbols(query, exchange)`
- `market_status(exchange, at)`

## API shape
`GET /api/v1/markets/{exchange}/symbols/{symbol}/candles?interval=5m&from=...&to=...`

Response:
```json
{
  "symbol": "RELIANCE",
  "exchange": "NSE",
  "interval": "5m",
  "timezone": "Asia/Kolkata",
  "source": "provider-name",
  "delayed": true,
  "candles": []
}
```
