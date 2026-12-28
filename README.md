# Volatility Forecasting

A GARCH(1,1) model that publishes a BTC/USDT price corridor, and — once forecasts start
resolving — its own report card.

The site answers one question for someone who has never heard of GARCH: *how far is
Bitcoin likely to move, and was the model right last time?*

## How it fits together

```
Binance ──every 10 min──> forecast loop ──writes──> forecasts.db ──reads──> FastAPI ──> browser
                            (main.py)                (SQLite/WAL)          (api/app.py)
                                 │
                                 └──exports──> web/public/*.json  (static fallback)
```

The loop is the only writer; the API is a read-only view. They are separate processes
sharing one SQLite file, which is what buys freshness without letting a failed model fit
take down request serving. The frontend keeps the exported JSON as a fallback, so a dead
API degrades the page instead of blanking it.

## The two series

| Series | Bars | Steps | Horizon | New forecast | Refit |
|---|---|---|---|---|---|
| `10m_4h` | 5m | 48 | 4 hours | every 10 min | every 8h |
| `1h_24h_at_00utc` | 1h | 24 | 24 hours | daily, 00:00 UTC | every run |

Defined in `src/series.py`, which the loop, the API and the payload builder all import.

The daily series anchors to the **midnight close whenever it runs**, not to the latest
bar — so a restart at 09:00 reproduces the same forecast rather than one that quietly saw
nine extra hours of price while still claiming to start at midnight.

## How the model works

`recalibrate()` fits GARCH once and keeps `mu, omega, alpha, beta`. `update_forecast()`
never refits: it rolls the variance recursion forward over new bars by hand, projects
`horizon_steps` ahead, sums the variances and square-roots. Refitting on every tick would
make the parameters jitter and the corridor would flinch on a flat market.

Sigma is a **horizon** volatility — the standard deviation of the cumulative return over
the whole window, as a fraction. `LiveBaselineModel` returns the same quantity measured
backwards (`sqrt(sum of squared returns)` over the trailing window), so the two are
directly comparable and stored side by side on every forecast.

A `Forecast` carries the band itself — `anchor_close`, `low`, `high` — computed where the
data lives, so what gets drawn is what the model actually predicted, and so the forecast
can be scored later against a record of what it claimed.

## What's on the chart

Two cones opening from the anchor price: **~68% (1σ)** in yellow, **~95% (2σ)** in red.
They open rather than sitting as a rectangle because uncertainty in the cumulative return
grows with the horizon — zero at the moment of the forecast, full sigma at the target.
Edge prices are labelled at each tip.

The coverage tile reports **calibration, not score**. A 1σ band should hold about 68% of
the time; well above that means sigma is overstated, so both directions are flagged.

## Project structure

```
main.py                     the forecast loop
src/series.py               series registry (loop + API both import it)
src/payload.py              the one public JSON shape, shared by loop and API
src/Logs.py                 SQLite schema and access
src/models/                 LiveGarchModel, LiveBaselineModel, Forecast, ForecastLive
src/pipelines/              OHLCV -> log returns, drops the still-forming bar
api/app.py                  FastAPI read layer
web/                        Vite + TypeScript + ApexCharts, deployed to Firebase Hosting
docker/                     compose: forecast-loop, api, cloudflared
```

`src/TestPipeline.py`, `src/evaluation.py`, `src/models/Testing_Model.py` and
`src/signals/` are the offline research track and are not part of the live path.

## Local development

```bash
# 1. forecast loop
.\.venv\Scripts\python -u main.py

# 2. API
.\.venv\Scripts\python -m uvicorn api.app:app --host 127.0.0.1 --port 8000 --reload

# 3. frontend
cd web && npm install && npm run dev
```

Open **http://localhost:5173** — Vite binds the hostname, so `127.0.0.1:5173` will not
answer. `web/.env.local` should contain `VITE_API_BASE=http://127.0.0.1:8000`.

## API

| Endpoint | Returns |
|---|---|
| `GET /` | name, registered series, docs link |
| `GET /health` | newest forecast age per series; **503** when any series is stale |
| `GET /forecasts?series=10m_4h` | recent bands, identical in shape to the exported JSON |
| `GET /market/daily?days=7` | daily closes (Binance klines, proxied) |
| `GET /market/hourly?hours=12` | hourly closes |
| `GET /docs` | OpenAPI |

`/forecasts` and the exported file return byte-identical payloads, both built by
`src/payload.py`, so the frontend parses one shape and the file is a true drop-in.

## Storage

`forecasts` (band, baseline, `fit_id`), `fits` (parameters per refit, so parameter drift
is visible after the fact), and `forecast_errors` (dormant, pending the evaluation work).
Retention is **30 days by age**, enforced separately from the smaller slice published to
the chart. A pre-existing `forecasts` table in the old shape is archived as
`forecasts_v1` on first run rather than migrated — those rows have no `anchor_close`, so
the band they published cannot be reconstructed.

## Deployment

Loop and API run in Docker on a home server, reached through a **Cloudflare Tunnel** —
no port forwarding, no static IP, TLS terminated at Cloudflare's edge. The site itself
stays on Firebase Hosting.

```bash
cp docker/.env.example docker/.env      # add your tunnel token
docker network inspect bmg-mcp-tunnel >/dev/null 2>&1 || docker network create bmg-mcp-tunnel
docker compose -f docker/docker-compose.yml up -d --build
```

Only `cloudflared` joins both the project's default network and the external
`bmg-mcp-tunnel` network. Create that network once on the Docker host before
starting either stack. For an existing deployment, apply the change with
`docker compose -f docker/docker-compose.yml up -d --no-deps cloudflared`.
This recreates the tunnel container and can briefly interrupt public traffic.

Point the tunnel's Bitcoin API hostname at `http://api:8000`. First build takes several
minutes while `arch` and `scipy` compile.

Then publish the frontend, with `VITE_API_BASE` in `web/.env.production` set to the
tunnel hostname:

```bash
cd web && npm run build && firebase deploy --only hosting
```

## Data sources

Binance, for everything: OHLCV via `ccxt` in the loop, and klines via REST in the API for
the price line. Kline requests are capped at 1000 bars regardless of what is asked for,
which is the real fit window — about 3.5 days of 5m bars, about 42 days of hourly.

## Notes

- Everything stored and logged is UTC. Local time exists only at render.
- `web/firebase/firebase-key.json` must not be committed; see the `.example` beside it.
- Generated artifacts (`data/*.db`, `web/public/forecasts*.json`) are gitignored.
