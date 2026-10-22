#!/usr/bin/env python3
"""TradeSathi — a self-hosted MCP server for Indian (NSE) market data and
PAPER trading, built for the Amazon Developer Hackathon "Build, Ship, Shape"
(Alexa+ track).

Transport: MCP Streamable HTTP at /mcp, implemented with the official Python
MCP SDK (mcp 2.x, MCPServer). The server negotiates MCP protocol version
2025-11-25 (verified by test_mcp.py, which performs a raw initialize
handshake requesting exactly that version).

Tools are all real:
  * Live NSE data via yfinance (Yahoo Finance tickers "<SYM>.NS").
  * Paper trades against a local JSON ledger (paper_state.json).
    PAPER ONLY — no broker APIs, no real money, ever.

Run:
    .venv/bin/python server.py            # http://127.0.0.1:8000/mcp
Env:
    PORT                  listen port (default 8000)
    TRADESATHI_STATE_FILE paper ledger path (default ./paper_state.json)
"""

from __future__ import annotations

import asyncio
import json
import os
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, time as dtime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

import yfinance as yf
from mcp.server.mcpserver import MCPServer

IST = ZoneInfo("Asia/Kolkata")
MARKET_OPEN = dtime(9, 15)
MARKET_CLOSE = dtime(15, 30)
STARTING_CASH = 100_000.0  # ₹1,00,000 paper cash

STATE_FILE = Path(
    os.environ.get(
        "TRADESATHI_STATE_FILE",
        str(Path(__file__).with_name("paper_state.json")),
    )
)
_state_lock = threading.Lock()

# ~20 Nifty-50 large names scanned by top_movers (kept small so the scan
# stays fast; it covers the bulk of index weight).
NIFTY_SYMBOLS = [
    "RELIANCE", "TCS", "HDFCBANK", "INFY", "ICICIBANK",
    "HINDUNILVR", "ITC", "SBIN", "BHARTIARTL", "KOTAKBANK",
    "LT", "AXISBANK", "ASIANPAINT", "MARUTI", "SUNPHARMA",
    "TITAN", "ULTRACEMCO", "WIPRO", "NTPC", "POWERGRID",
]

server = MCPServer(
    "TradeSathi",
    instructions=(
        "TradeSathi gives Alexa+ live NSE (India) market data and a PAPER "
        "trading ledger. All trades are simulated with fake money — always "
        "make clear to the user that trades are PAPER."
    ),
)


# --------------------------------------------------------------------------
# Market-data helpers (blocking yfinance calls run in worker threads)
# --------------------------------------------------------------------------

def _fetch_quote(symbol: str) -> dict:
    """Fetch a live quote for an NSE symbol (without the .NS suffix)."""
    sym = symbol.strip().upper().removesuffix(".NS")
    ticker = yf.Ticker(f"{sym}.NS")
    fi = ticker.fast_info
    last = fi.last_price
    if last is None:
        raise ValueError(
            f"Unknown NSE symbol '{sym}'. Check the symbol and try again "
            "(example: RELIANCE, TCS, INFY)."
        )
    prev_close = fi.previous_close or last
    open_ = fi.open
    high = fi.day_high
    low = fi.day_low
    volume = fi.last_volume
    change_pct = ((last - prev_close) / prev_close * 100) if prev_close else 0.0
    return {
        "symbol": sym,
        "exchange": "NSE",
        "currency": "INR",
        "price": round(float(last), 2),
        "day_change_pct": round(float(change_pct), 2),
        "open": round(float(open_), 2) if open_ else None,
        "high": round(float(high), 2) if high else None,
        "low": round(float(low), 2) if low else None,
        "previous_close": round(float(prev_close), 2) if prev_close else None,
        "volume": int(volume) if volume else None,
    }


def _fetch_index(ticker_symbol: str, label: str) -> dict:
    fi = yf.Ticker(ticker_symbol).fast_info
    last = fi.last_price
    prev = fi.previous_close or last
    change_pct = ((last - prev) / prev * 100) if prev else 0.0
    return {
        "name": label,
        "level": round(float(last), 2),
        "day_change_pct": round(float(change_pct), 2),
    }


def _scan_movers() -> dict:
    def change_of(sym: str):
        try:
            q = _fetch_quote(sym)
            return {"symbol": sym, "price": q["price"],
                    "day_change_pct": q["day_change_pct"]}
        except Exception:
            return None

    with ThreadPoolExecutor(max_workers=8) as pool:
        rows = [r for r in pool.map(change_of, NIFTY_SYMBOLS) if r]
    rows.sort(key=lambda r: r["day_change_pct"], reverse=True)
    return {"gainers": rows[:5], "losers": rows[-5:][::-1], "scanned": len(rows)}


# --------------------------------------------------------------------------
# Paper ledger helpers
# --------------------------------------------------------------------------

def _load_state() -> dict:
    if STATE_FILE.exists():
        return json.loads(STATE_FILE.read_text())
    state = {"cash": STARTING_CASH, "holdings": {}}
    _save_state(state)
    return state


def _save_state(state: dict) -> None:
    STATE_FILE.write_text(json.dumps(state, indent=2))


def _ledger_summary(state: dict) -> str:
    holdings = state["holdings"]
    if holdings:
        parts = ", ".join(
            f"{sym} x{h['qty']} @ avg ₹{h['avg_price']:.2f}"
            for sym, h in sorted(holdings.items())
        )
    else:
        parts = "no holdings"
    return f"PAPER cash: ₹{state['cash']:,.2f} | PAPER holdings: {parts}"


# --------------------------------------------------------------------------
# MCP tools
# --------------------------------------------------------------------------

@server.tool()
async def market_status() -> dict:
    """Is the NSE (National Stock Exchange of India) open right now?
    Returns open/closed, current IST time, and the next opening time.
    Trading hours: Mon-Fri 09:15-15:30 IST (holiday calendar not applied)."""
    now = datetime.now(IST)
    is_weekday = now.weekday() < 5
    is_open = is_weekday and MARKET_OPEN <= now.time() < MARKET_CLOSE

    if is_open:
        nxt = now  # already open
        next_open = "market is open now"
    else:
        candidate = now.replace(hour=9, minute=15, second=0, microsecond=0)
        if now.time() >= MARKET_CLOSE or not is_weekday or now.time() >= MARKET_OPEN:
            candidate += timedelta(days=1)
        while candidate.weekday() >= 5:
            candidate += timedelta(days=1)
        next_open = candidate.strftime("%A %d %b %Y, 09:15 IST")

    return {
        "exchange": "NSE",
        "status": "OPEN" if is_open else "CLOSED",
        "now_ist": now.strftime("%A %d %b %Y, %H:%M IST"),
        "trading_hours": "Mon-Fri 09:15-15:30 IST",
        "next_open": next_open,
        "note": "NSE holiday calendar is not applied; on a market holiday "
                "this may report OPEN by the clock.",
    }


@server.tool()
async def get_quote(symbol: str) -> dict:
    """Get the latest quote for an NSE-listed symbol, e.g. RELIANCE, TCS,
    INFY. Returns price (INR), day change %, open/high/low/previous close
    and volume."""
    return await asyncio.to_thread(_fetch_quote, symbol)


@server.tool()
async def top_movers() -> dict:
    """Top 5 gainers and top 5 losers by day change % across a basket of
    ~20 large Nifty-50 stocks on the NSE."""
    return await asyncio.to_thread(_scan_movers)


@server.tool()
async def paper_buy(symbol: str, qty: int) -> dict:
    """PAPER buy: simulate buying `qty` shares of an NSE symbol at the
    latest live price, using the paper ledger (starts with ₹1,00,000 fake
    cash). This is a simulation — no real money, no broker."""
    if qty <= 0:
        raise ValueError("qty must be a positive integer.")
    quote = await asyncio.to_thread(_fetch_quote, symbol)
    price = quote["price"]
    cost = round(price * qty, 2)
    with _state_lock:
        state = _load_state()
        if cost > state["cash"]:
            raise ValueError(
                f"PAPER buy rejected: need ₹{cost:,.2f} but PAPER cash is "
                f"₹{state['cash']:,.2f}."
            )
        state["cash"] = round(state["cash"] - cost, 2)
        sym = quote["symbol"]
        holding = state["holdings"].get(sym)
        if holding:
            total_qty = holding["qty"] + qty
            holding["avg_price"] = round(
                (holding["avg_price"] * holding["qty"] + cost) / total_qty, 2
            )
            holding["qty"] = total_qty
        else:
            state["holdings"][sym] = {"qty": qty, "avg_price": price}
        _save_state(state)
        summary = _ledger_summary(state)
    return {
        "trade": "PAPER BUY",
        "symbol": quote["symbol"],
        "qty": qty,
        "price_per_share": price,
        "total_cost": cost,
        "summary": summary,
        "disclaimer": "PAPER trade only — simulated, no real money moved.",
    }


@server.tool()
async def paper_sell(symbol: str, qty: int) -> dict:
    """PAPER sell: simulate selling `qty` shares of an NSE symbol held in
    the paper ledger, at the latest live price. Rejects sales beyond the
    held quantity. This is a simulation — no real money, no broker."""
    if qty <= 0:
        raise ValueError("qty must be a positive integer.")
    quote = await asyncio.to_thread(_fetch_quote, symbol)
    price = quote["price"]
    proceeds = round(price * qty, 2)
    sym = quote["symbol"]
    with _state_lock:
        state = _load_state()
        holding = state["holdings"].get(sym)
        if not holding or holding["qty"] < qty:
            held = holding["qty"] if holding else 0
            raise ValueError(
                f"PAPER sell rejected: you hold {held} shares of {sym}, "
                f"cannot sell {qty}."
            )
        holding["qty"] -= qty
        if holding["qty"] == 0:
            del state["holdings"][sym]
        state["cash"] = round(state["cash"] + proceeds, 2)
        _save_state(state)
        summary = _ledger_summary(state)
    return {
        "trade": "PAPER SELL",
        "symbol": sym,
        "qty": qty,
        "price_per_share": price,
        "total_proceeds": proceeds,
        "summary": summary,
        "disclaimer": "PAPER trade only — simulated, no real money moved.",
    }


@server.tool()
async def paper_portfolio() -> dict:
    """Show the PAPER portfolio: holdings valued at live prices, invested
    value, unrealised P&L and remaining paper cash."""
    with _state_lock:
        state = _load_state()
    holdings_out = []
    total_invested = 0.0
    total_current = 0.0
    for sym, h in sorted(state["holdings"].items()):
        quote = await asyncio.to_thread(_fetch_quote, sym)
        live = quote["price"]
        invested = round(h["avg_price"] * h["qty"], 2)
        current = round(live * h["qty"], 2)
        total_invested += invested
        total_current += current
        holdings_out.append({
            "symbol": sym,
            "qty": h["qty"],
            "avg_price": h["avg_price"],
            "live_price": live,
            "invested": invested,
            "current_value": current,
            "unrealized_pnl": round(current - invested, 2),
        })
    return {
        "account": "PAPER",
        "cash": state["cash"],
        "holdings": holdings_out,
        "total_invested": round(total_invested, 2),
        "total_current_value": round(total_current, 2),
        "unrealized_pnl": round(total_current - total_invested, 2),
        "net_worth": round(state["cash"] + total_current, 2),
        "disclaimer": "PAPER portfolio — simulated, not a real demat account.",
    }


@server.tool()
async def daily_brief() -> str:
    """A spoken-style morning market brief: NIFTY, SENSEX and NIFTY BANK
    levels with day change, plus today's top movers in one line."""
    indices = await asyncio.to_thread(
        lambda: [
            _fetch_index("^NSEI", "NIFTY"),
            _fetch_index("^BSESN", "SENSEX"),
            _fetch_index("^NSEBANK", "NIFTY BANK"),
        ]
    )
    movers = await asyncio.to_thread(_scan_movers)

    def fmt(idx: dict) -> str:
        arrow = "up" if idx["day_change_pct"] >= 0 else "down"
        return (f"{idx['name']} is at {idx['level']:,.2f}, "
                f"{arrow} {abs(idx['day_change_pct']):.2f} percent")

    top_gainer = movers["gainers"][0]
    top_loser = movers["losers"][0]
    now = datetime.now(IST)
    brief = (
        f"Good day! Here is your TradeSathi market brief for "
        f"{now.strftime('%A, %d %B')}. "
        + ". ".join(fmt(i) for i in indices)
        + f". Among large caps, {top_gainer['symbol']} leads the gainers, "
          f"up {top_gainer['day_change_pct']:.2f} percent, while "
          f"{top_loser['symbol']} is the biggest loser, "
          f"down {abs(top_loser['day_change_pct']):.2f} percent. "
          "Remember: TradeSathi trades are PAPER only."
    )
    return brief


if __name__ == "__main__":
    port = int(os.environ.get("PORT", "8000"))
    server.run(transport="streamable-http", host="127.0.0.1", port=port)
