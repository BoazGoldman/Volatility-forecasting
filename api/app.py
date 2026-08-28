from __future__ import annotations

import asyncio
import json
import os
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from fastapi import FastAPI, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware

from src.Logs import read_forecasts
from src.payload import forecasts_payload
from src.series import all_series, by_key, keys


def _env_str(name: str, default: str) -> str:
    # Compose declares variables without values as "", not as absent, so an empty
    # string has to fall through to the default rather than be taken literally.
    raw = os.getenv(name)
    if raw is None:
        return default
    value = raw.strip()
    return value if value else default


DB_PATH = _env_str("DB_PATH", "data/forecasts.db")
SYMBOL = _env_str("SYMBOL", "BTC/USDT")
CORS_ORIGINS = [
    origin.strip()
    for origin in _env_str(
        "API_CORS_ORIGINS",
        "http://localhost:5173,http://127.0.0.1:5173,"
        "https://bg-crypto-sandbox.web.app,https://bg-crypto-sandbox.firebaseapp.com",
    ).split(",")
    if origin.strip()
]

app = FastAPI(title="Volatility Forecasting API", version="0.3.0")
# Read-only and unauthenticated: no credentials, no methods beyond GET.
app.add_middleware(
    CORSMiddleware,
    allow_origins=CORS_ORIGINS,
    allow_methods=["GET"],
    allow_headers=["*"],
)


@app.get("/")
def root() -> dict[str, Any]:
    return {
        "name": "Volatility Forecasting API",
        "series": list(keys()),
        "docs": "/docs",
    }


@app.get("/health")
def health(response: Response) -> dict[str, Any]:
    """Liveness plus staleness.

    Reachability alone says nothing useful -- the API can be perfectly healthy while the
    loop behind it has been dead for hours. Answers 503 when anything is stale so that
    monitoring reading only the status code still sees it; the body is returned either way.
    """
    now = datetime.now(timezone.utc)
    out: dict[str, Any] = {"ok": True, "time": now.isoformat(), "series": {}}

    for template in all_series():
        try:
            df = read_forecasts(
                db_path=DB_PATH,
                symbol=SYMBOL,
                series=template.key,
                limit=1,
                newest_first=True,
            )
        except Exception as exc:
            out["ok"] = False
            out["series"][template.key] = {"error": str(exc)}
            continue

        if df.empty:
            out["ok"] = False
            out["series"][template.key] = {"latest_forecast_time": None}
            continue

        latest = str(df.iloc[0]["forecast_time"])
        age = (now - datetime.fromisoformat(latest)).total_seconds()
        # Two cadences without a new row means the loop is behind, not between ticks.
        stale = age > 2 * template.cadence_seconds
        if stale:
            out["ok"] = False
        out["series"][template.key] = {
            "latest_forecast_time": latest,
            "age_seconds": round(age),
            "stale": stale,
        }

    if not out["ok"]:
        response.status_code = 503
    return out


@app.get("/forecasts")
def get_forecasts(
    series: str = Query(default="10m_4h", description="Forecast series key"),
    symbol: str | None = Query(default=None, description="Defaults to the configured symbol"),
    limit: int | None = Query(default=None, ge=1, le=2000),
) -> dict[str, Any]:
    """Recent bands for one series, in the same shape the loop writes to disk.

    Rows always come back oldest-first; the caller does not choose an ordering, because
    the static fallback file has only one and the two must stay interchangeable.
    """
    template = by_key(series)
    if template is None:
        raise HTTPException(
            status_code=404,
            detail=f"unknown series {series!r}; known series: {', '.join(keys())}",
        )

    resolved_symbol = symbol or SYMBOL
    try:
        df = read_forecasts(
            db_path=DB_PATH,
            symbol=resolved_symbol,
            series=template.key,
            limit=limit or template.export_rows,
            newest_first=True,
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"DB read failed: {exc}")

    return forecasts_payload(df, symbol=resolved_symbol, series=template)


def _binance_klines(*, symbol: str, interval: str, limit: int) -> list[dict[str, Any]]:
    """Fetch candles and flatten Binance's positional arrays.

    Keeping the translation here means a change to their response layout touches one
    function instead of the frontend.
    """
    query = urlencode({"symbol": symbol.upper(), "interval": interval, "limit": int(limit)})
    request = Request(
        f"https://api.binance.com/api/v3/klines?{query}",
        headers={"User-Agent": "vol-forecast-api/0.3"},
    )
    with urlopen(request, timeout=15) as response:
        raw = json.loads(response.read().decode("utf-8"))
    if not isinstance(raw, list):
        raise ValueError("unexpected Binance response shape")

    return [
        {
            "open_time": datetime.fromtimestamp(k[0] / 1000, tz=timezone.utc).isoformat(),
            # Binance stamps close_time as open + interval - 1ms. Normalised to the exact
            # boundary so a candle's close lands on the same instant a forecast anchored
            # to that close reports -- otherwise the two sit 1ms apart on the chart.
            "close_time": datetime.fromtimestamp((k[6] + 1) / 1000, tz=timezone.utc).isoformat(),
            "close": float(k[4]),
        }
        for k in raw
        if isinstance(k, list) and len(k) >= 7
    ]


async def _candles(*, symbol: str, interval: str, limit: int) -> dict[str, Any]:
    """Shared body for the market routes.

    urlopen blocks, so it runs off the event loop -- otherwise one slow Binance call
    stalls every other request behind it for up to the full timeout.
    """
    try:
        candles = await asyncio.to_thread(
            _binance_klines, symbol=symbol, interval=interval, limit=limit
        )
    except Exception as exc:
        # 502, not 500: this server is fine, the upstream is not.
        raise HTTPException(status_code=502, detail=f"Binance fetch failed: {exc}")

    return {
        "symbol": symbol.upper(),
        "interval": interval,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "candles": candles,
    }


@app.get("/market/daily")
async def get_daily_prices(
    symbol: str = Query(default="BTCUSDT", description="Binance symbol, e.g. BTCUSDT"),
    days: int = Query(default=7, ge=1, le=60),
) -> dict[str, Any]:
    return await _candles(symbol=symbol, interval="1d", limit=days)


@app.get("/market/hourly")
async def get_hourly_prices(
    symbol: str = Query(default="BTCUSDT", description="Binance symbol, e.g. BTCUSDT"),
    hours: int = Query(default=24, ge=1, le=240),
) -> dict[str, Any]:
    return await _candles(symbol=symbol, interval="1h", limit=hours)
