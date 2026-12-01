#!/usr/bin/env python3
"""TradeSathi Alexa+ Simulator.

A tiny web app that simulates the Alexa+ experience for the TradeSathi MCP
server (the hackathon rules bless a web simulation of Alexa+ using the MCP
tools). Typed queries are intent-parsed with simple keyword rules and then
executed by calling the REAL MCP server over Streamable HTTP JSON-RPC —
no direct function calls into server.py. The page displays the MCP tool
call and the raw JSON result so the MCP layer is visible end to end.

Run the MCP server first:   .venv/bin/python server.py        (port 8000)
Then the simulator:         .venv/bin/python simulator.py     (port 8600)
Open:                       http://127.0.0.1:8600

Env: MCP_URL (default http://127.0.0.1:8000/mcp), SIM_PORT (default 8600)
"""

from __future__ import annotations

import json
import os
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
from market_data import fetch_candles

MCP_URL = os.environ.get("MCP_URL", "http://127.0.0.1:8000/mcp")
SIM_PORT = int(os.environ.get("SIM_PORT", "8600"))
STATIC_DIR = Path(__file__).with_name("static")
PROTOCOL_VERSION = "2025-11-25"


# ---------------------------------------------------------------------------
# Minimal raw MCP client (Streamable HTTP, session kept open)
# ---------------------------------------------------------------------------

class MCPClient:
    def __init__(self) -> None:
        self._client = httpx.Client(timeout=180.0, trust_env=False)
        self._session_id: str | None = None
        self._id = 0
        self._lock = threading.Lock()
        self.negotiated_version: str | None = None

    def _headers(self) -> dict:
        h = {"Content-Type": "application/json",
             "Accept": "application/json, text/event-stream"}
        if self._session_id:
            h["Mcp-Session-Id"] = self._session_id
            h["MCP-Protocol-Version"] = PROTOCOL_VERSION
        return h

    def _post(self, payload: dict) -> dict | None:
        resp = self._client.post(MCP_URL, json=payload, headers=self._headers())
        sid = resp.headers.get("mcp-session-id")
        if sid:
            self._session_id = sid
        if resp.status_code == 202 or not resp.content:
            return None
        resp.raise_for_status()
        ctype = resp.headers.get("content-type", "")
        if "text/event-stream" in ctype:
            for line in resp.text.splitlines():
                if line.startswith("data:"):
                    return json.loads(line[len("data:"):].strip())
            return None
        return resp.json()

    def _ensure_session(self) -> None:
        if self._session_id:
            return
        self._id += 1
        resp = self._post({
            "jsonrpc": "2.0", "id": self._id, "method": "initialize",
            "params": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {},
                "clientInfo": {"name": "tradesathi-alexa-simulator",
                               "version": "1.0"},
            },
        })
        assert resp is not None and "result" in resp, f"initialize failed: {resp}"
        self.negotiated_version = resp["result"].get("protocolVersion")
        self._id += 1
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})

    def call_tool(self, name: str, arguments: dict) -> dict:
        with self._lock:
            self._ensure_session()
            self._id += 1
            resp = self._post({
                "jsonrpc": "2.0", "id": self._id, "method": "tools/call",
                "params": {"name": name, "arguments": arguments},
            })
            assert resp is not None
            if "error" in resp:
                raise RuntimeError(str(resp["error"]))
            return resp["result"]


mcp = MCPClient()


def result_payload(result: dict):
    payload = None
    if result.get("structuredContent"):
        payload = result["structuredContent"]
    else:
        texts = [c.get("text", "") for c in result.get("content", [])
                 if c.get("type") == "text"]
        joined = "\n".join(texts)
        try:
            payload = json.loads(joined)
        except json.JSONDecodeError:
            return joined
    # String-returning tools arrive wrapped as {"result": "..."} — unwrap.
    if (isinstance(payload, dict) and set(payload) == {"result"}
            and isinstance(payload["result"], str)):
        return payload["result"]
    return payload


# ---------------------------------------------------------------------------
# Intent parsing + spoken-style replies
# ---------------------------------------------------------------------------

def parse_intent(query: str) -> tuple[str, dict] | None:
    q = query.strip()
    low = q.lower()

    m = re.search(r"\bbuy\s+(\d+)\s+(?:shares?\s+of\s+)?([A-Za-z][A-Za-z0-9&.\-]*)", low)
    if m:
        return "paper_buy", {"symbol": m.group(2).upper(), "qty": int(m.group(1))}
    m = re.search(r"\bsell\s+(\d+)\s+(?:shares?\s+of\s+)?([A-Za-z][A-Za-z0-9&.\-]*)", low)
    if m:
        return "paper_sell", {"symbol": m.group(2).upper(), "qty": int(m.group(1))}
    if "top movers" in low or "gainers" in low or "losers" in low or "movers" in low:
        return "top_movers", {}
    if "brief" in low:
        return "daily_brief", {}
    if "portfolio" in low or "holdings" in low or "my shares" in low:
        return "paper_portfolio", {}
    if "market" in low and ("open" in low or "closed" in low or "status" in low):
        return "market_status", {}
    if "market open" in low:
        return "market_status", {}
    m = re.search(r"(?:price|quote)\s+(?:of\s+)?([A-Za-z][A-Za-z0-9&.\-]*)", low)
    if m:
        return "get_quote", {"symbol": m.group(1).upper()}
    m = re.search(r"([A-Za-z][A-Za-z0-9&.\-]*)\s+price\b", low)
    if m:
        return "get_quote", {"symbol": m.group(1).upper()}
    return None


def spoken_reply(tool: str, payload) -> str:
    if isinstance(payload, str):
        return payload
    if tool == "get_quote":
        direction = "up" if payload["day_change_pct"] >= 0 else "down"
        return (f"{payload['symbol']} is trading at ₹{payload['price']:,.2f}, "
                f"{direction} {abs(payload['day_change_pct']):.2f}% today. "
                f"Open ₹{payload['open']:,.2f}, high ₹{payload['high']:,.2f}, "
                f"low ₹{payload['low']:,.2f}.")
    if tool == "market_status":
        return (f"The NSE is {payload['status']}. It is now {payload['now_ist']}. "
                f"Next open: {payload['next_open']}.")
    if tool == "top_movers":
        g = ", ".join(f"{r['symbol']} +{r['day_change_pct']:.2f}%"
                      for r in payload["gainers"])
        l = ", ".join(f"{r['symbol']} {r['day_change_pct']:.2f}%"
                      for r in payload["losers"])
        return f"Top gainers: {g}. Top losers: {l}."
    if tool in ("paper_buy", "paper_sell"):
        return (f"{payload['trade']}: {payload['qty']} x {payload['symbol']} "
                f"at ₹{payload['price_per_share']:,.2f}. {payload['summary']}. "
                f"{payload['disclaimer']}")
    if tool == "paper_portfolio":
        if not payload["holdings"]:
            return (f"Your PAPER portfolio is empty. "
                    f"PAPER cash: ₹{payload['cash']:,.2f}.")
        lines = "; ".join(
            f"{h['symbol']} x{h['qty']} at ₹{h['live_price']:,.2f} "
            f"(P&L ₹{h['unrealized_pnl']:,.2f})" for h in payload["holdings"])
        return (f"PAPER portfolio: {lines}. Cash ₹{payload['cash']:,.2f}, "
                f"unrealised P&L ₹{payload['unrealized_pnl']:,.2f}, "
                f"net worth ₹{payload['net_worth']:,.2f}.")
    return json.dumps(payload, indent=2)


HELP_TEXT = (
    "I can help with NSE stocks. Try: \"price of RELIANCE\", "
    "\"top movers\", \"is the market open\", \"morning brief\", "
    "\"buy 5 shares of TCS\", \"sell 2 shares of TCS\", or \"portfolio\". "
    "All trades are PAPER only."
)


# ---------------------------------------------------------------------------
# HTTP server
# ---------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):  # keep the console quiet
        pass

    def _send(self, code: int, body: bytes, ctype: str) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        parsed = urlsplit(self.path)
        if parsed.path in ("/", "/index.html"):
            page = (STATIC_DIR / "index.html").read_bytes()
            self._send(200, page, "text/html; charset=utf-8")
            return

        if parsed.path == "/api/candles":
            params = parse_qs(parsed.query)
            symbol = params.get("symbol", ["RELIANCE"])[0]
            interval = params.get("interval", ["5m"])[0]
            period = params.get("period", ["1d"])[0]
            try:
                payload = fetch_candles(symbol=symbol, interval=interval, period=period)
                body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
                self._send(200, body, "application/json; charset=utf-8")
            except (ValueError, RuntimeError) as exc:
                body = json.dumps({"error": str(exc)}).encode("utf-8")
                self._send(400, body, "application/json; charset=utf-8")
            return

        self._send(404, b"not found", "text/plain")

    def do_POST(self) -> None:
        if self.path != "/api/chat":
            self._send(404, b"not found", "text/plain")
            return
        length = int(self.headers.get("Content-Length", "0"))
        try:
            query = json.loads(self.rfile.read(length) or b"{}").get("query", "")
        except json.JSONDecodeError:
            query = ""
        intent = parse_intent(query)
        if intent is None:
            out = {"reply": HELP_TEXT, "tool_call": None, "result": None,
                   "protocol_version": mcp.negotiated_version}
            self._send(200, json.dumps(out).encode(), "application/json")
            return
        tool, arguments = intent
        try:
            result = mcp.call_tool(tool, arguments)
            payload = result_payload(result)
            if result.get("isError"):
                reply = f"The MCP server reported an error: {payload}"
            else:
                reply = spoken_reply(tool, payload)
            out = {
                "reply": reply,
                "tool_call": {"name": tool, "arguments": arguments},
                "result": result,
                "protocol_version": mcp.negotiated_version,
            }
        except Exception as exc:
            out = {"reply": f"Could not reach the TradeSathi MCP server: {exc}",
                   "tool_call": {"name": tool, "arguments": arguments},
                   "result": None, "protocol_version": mcp.negotiated_version}
        self._send(200, json.dumps(out).encode(), "application/json")


if __name__ == "__main__":
    print(f"Alexa+ Simulator on http://127.0.0.1:{SIM_PORT}  (MCP: {MCP_URL})")
    ThreadingHTTPServer(("127.0.0.1", SIM_PORT), Handler).serve_forever()
