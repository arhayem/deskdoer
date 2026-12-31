"""Stock quotes from Yahoo Finance's public chart endpoint (unofficial, delayed; beta)."""

from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request
from datetime import datetime
from typing import Any

from .common import ToolError

_SYMBOL = re.compile(r"[A-Za-z0-9^][A-Za-z0-9.=^-]{0,14}")
UA = {"User-Agent": "Mozilla/5.0 (Macintosh) deskdoer"}


def _get(url: str) -> Any:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=20) as r:
            return json.loads(r.read())
    except Exception:
        raise ToolError("The quote service did not answer. It is unofficial and sometimes refuses requests.")


def register(mcp) -> None:
    @mcp.tool()
    def stocks_search_symbol(query: str, limit: int = 8) -> list[dict[str, Any]]:
        """Find ticker symbols by company name (e.g. 'Apple' -> AAPL; London listings end in .L)."""
        if len(query) > 40 or not query.isprintable():
            raise ToolError("Give just a company name.")
        q = urllib.parse.urlencode({"q": query, "quotesCount": limit, "newsCount": 0})
        data = _get(f"https://query1.finance.yahoo.com/v1/finance/search?{q}")
        return [
            {"symbol": x.get("symbol"), "name": x.get("longname") or x.get("shortname"), "exchange": x.get("exchDisp"),
             "type": x.get("typeDisp")}
            for x in data.get("quotes", [])
        ]

    @mcp.tool()
    def stocks_get_quote(symbols: list[str]) -> list[dict[str, Any]]:
        """Latest (delayed) price, change and day range for one or more symbols."""
        out = []
        for sym in symbols[:20]:
            if not _SYMBOL.fullmatch(sym):  # this text goes to a website
                raise ToolError("That isn't a ticker symbol. Use stocks_search_symbol to find it.")
            data = _get(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(sym)}?range=5d&interval=1d")
            res = (data.get("chart", {}).get("result") or [None])[0]
            if not res:
                out.append({"symbol": sym, "error": "not found"})
                continue
            m = res["meta"]
            price, prev = m.get("regularMarketPrice"), m.get("chartPreviousClose") or m.get("previousClose")
            out.append({
                "symbol": m.get("symbol"), "name": m.get("longName") or m.get("shortName"), "currency": m.get("currency"),
                "price": price, "previous_close": prev,
                "change_pct": round((price - prev) / prev * 100, 2) if price and prev else None,
                "day_low": m.get("regularMarketDayLow"), "day_high": m.get("regularMarketDayHigh"),
                "exchange": m.get("fullExchangeName"),
                "as_of": datetime.fromtimestamp(m["regularMarketTime"]).isoformat(timespec="minutes") if m.get("regularMarketTime") else None,
            })
        return out
