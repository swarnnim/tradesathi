#!/usr/bin/env python3
"""Automated verification for the TradeSathi MCP server.

Starts server.py as a subprocess on a scratch port with a throwaway paper
ledger, then speaks RAW JSON-RPC to it over Streamable HTTP:

  1. initialize handshake requesting protocolVersion 2025-11-25 and asserts
     the server negotiates exactly 2025-11-25.
  2. tools/list — asserts all 7 tools are present.
  3. tools/call market_status.
  4. tools/call get_quote("RELIANCE") — asserts a live price came back.
  5. tools/call paper_buy + paper_portfolio round-trip on the temp ledger.

Prints PASS/FAIL lines; exit code 0 only if everything passes.
Run:  .venv/bin/python test_mcp.py
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import time

import httpx

HOST_PORT = 8123
BASE = f"http://127.0.0.1:{HOST_PORT}/mcp"
REQUIRED_VERSION = "2025-11-25"
EXPECTED_TOOLS = {
    "market_status", "get_quote", "top_movers",
    "paper_buy", "paper_sell", "paper_portfolio", "daily_brief",
}

failures: list[str] = []


def check(name: str, ok: bool, detail: str = "") -> None:
    print(f"{'PASS' if ok else 'FAIL'}  {name}" + (f" — {detail}" if detail else ""))
    if not ok:
        failures.append(name)


def parse_body(resp: httpx.Response) -> dict:
    """Streamable HTTP replies are either JSON or an SSE stream of JSON."""
    ctype = resp.headers.get("content-type", "")
    if "text/event-stream" in ctype:
        for line in resp.text.splitlines():
            if line.startswith("data:"):
                return json.loads(line[len("data:"):].strip())
        raise RuntimeError(f"No data frame in SSE response: {resp.text[:200]}")
    return resp.json()


class RawMCP:
    def __init__(self) -> None:
        self.session_id: str | None = None
        self._id = 0
        # trust_env=False: localhost must not go through the VM egress proxy.
        self.client = httpx.Client(timeout=180.0, trust_env=False)

    def _headers(self) -> dict:
        h = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if self.session_id:
            h["Mcp-Session-Id"] = self.session_id
            h["MCP-Protocol-Version"] = REQUIRED_VERSION
        return h

    def send(self, method: str, params: dict | None = None,
             notification: bool = False) -> dict | None:
        self._id += 1
        payload: dict = {"jsonrpc": "2.0", "method": method}
        if not notification:
            payload["id"] = self._id
        if params is not None:
            payload["params"] = params
        resp = self.client.post(BASE, json=payload, headers=self._headers())
        sid = resp.headers.get("mcp-session-id")
        if sid:
            self.session_id = sid
        if notification:
            return None
        resp.raise_for_status()
        return parse_body(resp)

    def call_tool(self, name: str, arguments: dict) -> dict:
        resp = self.send("tools/call", {"name": name, "arguments": arguments})
        assert resp is not None
        if "error" in resp:
            raise RuntimeError(f"{name} error: {resp['error']}")
        return resp["result"]


def result_payload(result: dict) -> dict | str:
    """Prefer structuredContent; fall back to decoding text content."""
    if result.get("structuredContent"):
        return result["structuredContent"]
    texts = [c.get("text", "") for c in result.get("content", [])
             if c.get("type") == "text"]
    joined = "\n".join(texts)
    try:
        return json.loads(joined)
    except json.JSONDecodeError:
        return joined


def main() -> int:
    tmpdir = tempfile.mkdtemp(prefix="tradesathi-test-")
    state_file = os.path.join(tmpdir, "paper_state.json")
    env = dict(
        os.environ,
        PORT=str(HOST_PORT),
        TRADESATHI_STATE_FILE=state_file,
    )
    proc = subprocess.Popen(
        [sys.executable, "server.py"],
        cwd=os.path.dirname(os.path.abspath(__file__)),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )
    try:
        mcp = RawMCP()

        # --- wait for the server, performing the real handshake retries ---
        init_resp = None
        last_err: Exception | None = None
        for _ in range(60):
            if proc.poll() is not None:
                out = proc.stdout.read() if proc.stdout else ""
                check("server starts", False, f"exited early:\n{out[-2000:]}")
                return 1
            try:
                init_resp = mcp.send("initialize", {
                    "protocolVersion": REQUIRED_VERSION,
                    "capabilities": {},
                    "clientInfo": {"name": "tradesathi-test", "version": "1.0"},
                })
                break
            except Exception as exc:  # server not up yet
                last_err = exc
                time.sleep(1)
        if init_resp is None:
            check("initialize handshake", False, f"no response: {last_err}")
            return 1

        # --- 1. handshake / protocol version --------------------------------
        result = init_resp.get("result", {})
        negotiated = result.get("protocolVersion")
        print(f"initialize -> protocolVersion negotiated: {negotiated} "
              f"(server: {result.get('serverInfo', {})})")
        check("handshake protocolVersion == 2025-11-25",
              negotiated == REQUIRED_VERSION, f"got {negotiated!r}")
        mcp.send("notifications/initialized", notification=True)

        # --- 2. tools/list ----------------------------------------------------
        tools_resp = mcp.send("tools/list", {})
        names = {t["name"] for t in tools_resp["result"]["tools"]}
        print(f"tools/list -> {sorted(names)}")
        check("tools/list has all 7 tools", names == EXPECTED_TOOLS,
              f"missing={EXPECTED_TOOLS - names} extra={names - EXPECTED_TOOLS}")

        # --- 3. market_status -------------------------------------------------
        payload = result_payload(mcp.call_tool("market_status", {}))
        print(f"market_status -> {json.dumps(payload)[:220]}")
        check("market_status answers OPEN/CLOSED",
              isinstance(payload, dict) and payload.get("status") in ("OPEN", "CLOSED"),
              f"status={payload.get('status') if isinstance(payload, dict) else payload!r}")

        # --- 4. get_quote RELIANCE (retry once: Yahoo can be slow) ------------
        quote = None
        for attempt in (1, 2):
            try:
                quote = result_payload(mcp.call_tool("get_quote", {"symbol": "RELIANCE"}))
                break
            except Exception as exc:
                print(f"get_quote attempt {attempt} failed: {exc}")
                time.sleep(3)
        print(f"get_quote(RELIANCE) -> {json.dumps(quote)[:220]}")
        check("get_quote returns a live price",
              isinstance(quote, dict) and isinstance(quote.get("price"), (int, float))
              and quote["price"] > 0,
              f"price={quote.get('price') if isinstance(quote, dict) else quote!r}")

        # --- 5. paper round-trip on the temp ledger ---------------------------
        buy = result_payload(mcp.call_tool(
            "paper_buy", {"symbol": "RELIANCE", "qty": 2}))
        buy_text = json.dumps(buy)
        print(f"paper_buy -> {buy_text[:220]}")
        check("paper_buy executes and says PAPER",
              "PAPER" in buy_text and buy.get("qty") == 2,
              f"total_cost={buy.get('total_cost') if isinstance(buy, dict) else '?'}")

        portfolio = result_payload(mcp.call_tool("paper_portfolio", {}))
        held = {h["symbol"]: h for h in portfolio.get("holdings", [])} \
            if isinstance(portfolio, dict) else {}
        print(f"paper_portfolio -> cash={portfolio.get('cash')}, "
              f"holdings={list(held)}, unrealized_pnl={portfolio.get('unrealized_pnl')}")
        check("paper_portfolio shows the bought shares",
              "RELIANCE" in held and held["RELIANCE"]["qty"] == 2
              and portfolio.get("cash", 100_000) < 100_000,
              f"cash={portfolio.get('cash') if isinstance(portfolio, dict) else '?'}")

        sell = result_payload(mcp.call_tool(
            "paper_sell", {"symbol": "RELIANCE", "qty": 2}))
        print(f"paper_sell -> {json.dumps(sell)[:180]}")
        check("paper_sell round-trip succeeds", "PAPER" in json.dumps(sell))

    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()

    print()
    if failures:
        print(f"RESULT: FAIL ({len(failures)} failing: {', '.join(failures)})")
        return 1
    print("RESULT: ALL PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
