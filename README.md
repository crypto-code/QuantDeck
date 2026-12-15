<div>
  <h1>
    <img src="./assets/logo.png" height=100px align="left"/>
    QuantDeck: AI Equity Research Terminal - Live Market Data, NLP Sentiment, Multi-Model Forecasting &amp; Trading Simulation
  </h1>
</div>


Local-first AI equity research terminal: live quotes over WebSocket, news aggregation
with FinBERT sentiment scoring, technical and fundamental analysis, an ensemble of
Ridge, LightGBM, PatchTST, ModernTCN and Chronos-2 return forecasts, portfolio risk
tracking, strategy simulation with RL and genetic-algorithm agents, and a large-cap
screener. Everything runs on one machine - FastAPI + SQLite + a standalone scheduler
on the backend, React + Vite on the frontend, and a dedicated ML worker for model
training and inference.

<img src="./assets/demo.png" alt="Demo Screenshot" width="100%">

## Features

- **Accounts** - Argon2 passwords, short-lived JWT access tokens, rotating httpOnly
  refresh cookies.
- **Watchlist** - add any US ticker, reorder/favorite rows, per-symbol sparklines,
  live quotes over WebSocket, and a background sync pipeline with visible progress.
- **Ticker workspace** - interactive price chart (1D/5D/1M/6M/1Y/5Y), technicals
  (trend, RSI, MACD, ATR, Bollinger, stochastic), fundamentals, earnings, related
  news, a plain-language insight synthesis, and 1/5/10-session forecasts.
- **Markets** - index overview, market clock, breadth, gainers/losers, and a
  searchable universe with sparklines.
- **News** - aggregated headlines with FinBERT sentiment, read/unread state, and
  per-ticker filtering.
- **Alerts** - rule-based alerts (price moves, RSI, sentiment shifts, volume,
  predictions) delivered in-app through a WebSocket feed.
- **Models** - ensemble of Ridge, LightGBM, PatchTST, ModernTCN, and optional
  Chronos-2. Training jobs run in the worker with live progress; predictions fall
  back to a baseline when a horizon is untrained or a model is unavailable.

## Architecture

```
React (5173) -- proxy /api, /ws --▶ FastAPI (8011) --▶ SQLite (data/quantdeck.db)
                                        │
                                        |- APScheduler: news, bars, signals, insights,
                                        │  predictions, onboarding retries, weekly training
                                        |-▶ ML worker (8010): training + inference on
                                            PyTorch MPS (CPU fallback)
```

Data providers: Alpaca (IEX quotes), Finnhub (news/search), yfinance (history,
fundamentals, earnings). Models and caches live under `data/models/`.

### Background onboarding

Adding a ticker enqueues a staged job:

`profile -> daily bars -> intraday bars -> news -> sentiment -> insights -> prediction -> ready`

Each symbol has its own asyncio lock, so duplicate add/sync requests are safe. The
UI polls `/api/tickers/sync-status` and shows a ring/stepper until the symbol is
ready. Prediction failures do not block readiness.

## Requirements

- macOS (Intel or Apple silicon), Linux should also work
- Python 3.12 (3.13 is not supported by the pinned PyTorch/macOS wheels)
- Node.js 22 and npm
- 16 GB RAM recommended for training

On Intel macOS, LightGBM and PyTorch can conflict when using multiple threads. The
backend sets `KMP_DUPLICATE_LIB_OK`/`OMP_NUM_THREADS` and trains LightGBM with
`n_jobs=1` to avoid segfaults. Set `PYTORCH_ENABLE_MPS_FALLBACK=1` so unsupported
MPS ops run on CPU.

## Setup

```bash
python3.12 -m venv backend/.venv
backend/.venv/bin/pip install -e 'backend[dev]'
(cd frontend && npm install)
```

Create `.env` at the repository root:

```dotenv
FINNHUB_API_KEY=...
ALPACA_API_KEY_ID=...
ALPACA_API_SECRET_KEY=...
SECRET_KEY=...            # long random string; do not commit
# ALPACA_FEED=iex
# ENABLE_CHRONOS=true
# QUANTDECK_SENTIMENT_MPS=1   # opt in to MPS sentiment (CPU default)
# FRED_API_KEY=...             # optional: richer macro release calendar (history works without it)
# ALPACA_TRADING_BASE=...      # override; PK... keys use the paper trading API automatically
# QUANTDECK_DATA_DIR=...      # move db, models and caches (desktop sets this to userData)
# QUANTDECK_API_PORT=8011     # API port (Vite proxy and service scripts follow it)
# ML_WORKER_PORT=8010          # worker port
# QUANTDECK_STATIC_DIR=...    # serve a different built frontend
```

If `SECRET_KEY` is unset, a key is generated once and persisted to `<data dir>/.secret_key`.

The database and model directories are created on first start. Registration seeds
AAPL, MSFT, NVDA, and SPY and starts their onboarding.

## Run

```bash
./scripts/dev.sh
```

This starts the ML worker on `:8010`, the API on `:8011`, and Vite on `:5173`.
Open <http://localhost:5173>.

Run pieces individually:

```bash
cd backend && .venv/bin/python -u -m app.ml.worker
cd backend && .venv/bin/python -m uvicorn app.main:app --host 127.0.0.1 --port 8011 --reload
cd frontend && npm run dev -- --host 127.0.0.1 --port 5173
```

Logs: `/tmp/quantdeck-api.log`, `/tmp/quantdeck-ml.log` if started that way.

## Run as a macOS service

```bash
./scripts/service.sh install     # build UI, install LaunchAgent, start
./scripts/service.sh status      # launchd + API/worker health
./scripts/service.sh restart     # after backend changes
./scripts/service.sh logs        # follow api.log, worker.log, service.log
./scripts/service.sh stop        # stop processes, keep the LaunchAgent
./scripts/service.sh uninstall   # stop and remove the LaunchAgent
```

The LaunchAgent is `~/Library/LaunchAgents/com.quantdeck.local.plist` and keeps
the API (`:8011`) and ML worker (`:8010`) alive. In service mode the API serves
the built frontend at <http://127.0.0.1:8011>; Vite is only used for development.
Logs live in `logs/`. Run `./scripts/service.sh build` after frontend changes,
then `restart` if only the API needs to pick them up.

## API overview

All JSON routes are under `/api`. Auth uses `Authorization: Bearer <access_token>`.

| Area | Routes |
| --- | --- |
| Auth | `POST /auth/register`, `POST /auth/login`, `POST /auth/refresh`, `POST /auth/logout`, `GET /auth/me` |
| Users | `GET/PATCH /users/me/settings` |
| Watchlist | `GET/POST /watchlist`, `PATCH/DELETE /watchlist/{symbol}`, `POST /watchlist/reorder` |
| Market | `GET /market/status`, `/overview`, `/movers`, `/search`, `/universe`, `/news` |
| Tickers | `GET /tickers/search`, `/sync-status`, `/{symbol}`, `/{symbol}/quote`, `/bars`, `/technicals`, `/fundamentals`, `/earnings`, `/news`, `/signals`, `/insights`, `/predictions`; `POST /{symbol}/sync` |
| News | `GET /news`, `/news/unread-count`; `POST /news/{id}/read`, `/news/read-all`, `/news/refresh`, `/news/ingest` |
| Alerts | `GET /alerts`, `GET/POST /alerts/rules`, `PATCH/DELETE /alerts/rules/{id}`, `POST /alerts/{id}/read`, `/alerts/read-all` |
| Market (Phase 2) | `GET /market/macro/history`, `/macro/releases`, `/breadth`, `/sectors`; `POST /market/screen`, `GET /market/screen.csv`; `GET/POST/PATCH/DELETE /screens` |
| Research | `GET /filings/search`, `/filings/summary?url=` (sec.gov only); ticker `/peers`, `/options`, `/ownership`, `/filings`, `/earnings/detail` |
| Portfolio | `GET/POST /portfolio/portfolios`, `GET/POST/PATCH/DELETE /portfolio` positions, `/portfolio/summary`, `/portfolio/{id}/risk`, CSV + Alpaca import (`dry_run` preview) |
| Workspaces | `GET/POST/PATCH/DELETE /workspaces` |
| Models | `GET /ml/health`, `/ml/jobs`, `/ml/jobs/{id}`, `/ml/models`, `/ml/ensembles`, `/ml/monitoring`, `/ml/versions`; `POST /ml/train`, `/ml/predict`, `/ml/rollback` |
| WebSockets | `/ws/quotes?symbols=&token=`, `/ws/alerts?token=`, `/ws/training/{job_id}?token=` |

List endpoints use envelopes (`{items, count}` or `{items, has_more, offset}`).
Bars are returned as `{symbol, timeframe, bars, count}`; predictions as
`{symbol, items: {"1": ..., "5": ..., "10": ...}}`.

## Model notes

- Horizons are 1, 5, and 10 sessions; each has its own ensemble and fallback to a
  statistical baseline until that horizon is trained.
- Estimators: Ridge, LightGBM, HistGradientBoosting, ExtraTrees, PatchTST, and
  ModernTCN. Sequence models use a 64-128 day window and Metal when available.
- Ensembles are selected on validation IC across single-model, equal-weight,
  IC-weighted, inverse-RMSE, NNLS, and greedy candidates, then pruned below 1.5%.
  Holdout metrics and chronological slices are stored in
  `data/models/ensemble_h{horizon}.json` and shown on the Models and ticker pages.
- Training runs through the worker queue so the API event loop never blocks.
- Prediction caches expire after 12 hours (`PREDICTION_TTL_HOURS`); fallback
  results expire after 1 hour.
- Features are built by one pipeline (`app/ml/feature_pipeline.py`) for training and
  serving: price/volume technicals, news signals, point-in-time SEC fundamentals (visible
  from the session after the filing date), FRED macro (shifted one business day), earnings
  timing/surprises, sector-relative momentum, and `_missing` flags.
- Every training run writes `data/models/versions/<timestamp>-<hash>/` with a checksummed
  `manifest.json`. It is promoted (rewriting `current.json`) only if its test IC is within
  0.005 of the live version and beats the random-walk and equal-weight baselines. The
  Models page lists versions; **Roll back** (or `POST /api/ml/rollback {"version": ...}`)
  switches the served version and clears cached predictions. Pre-versioning artifacts are
  available as `legacy`.
- Each served forecast is logged to `prediction_log`. A weekday job (17:30 ET) fills
  realized returns and computes live IC (with a 90% lower bound), hit rate, interval
  coverage and feature drift (PSI). Training is re-queued automatically when the IC bound
  stays below 0 for 3 checks or PSI > 0.25, with a 3-day cooldown.
- Usage guidance for forecasts, models, live data, and service commands is built
  into the Guides tab.

## Desktop app (Electron)

```bash
(cd desktop && npm install)
(cd desktop && npm run dev)          # uses backend/.venv and frontend/dist from this repo
./scripts/build-desktop.sh           # PyInstaller backend + unsigned .dmg / NSIS installer
```

The shell starts the API and ML worker on free local ports (reused across launches),
restarts them if they crash, and shows status in the tray. Use the ticker page's
"Open in new window" button for detached chromeless ticker windows; they share login
and logout with the main window. Packaged builds keep data in the app's userData
folder and read API keys from `<userData>/quantdeck.env` (same keys as `.env`).
Logs are in `<userData>/logs`. Builds are unsigned (macOS: right-click -> Open the first time).

## Development

```bash
(cd frontend && npx tsc --noEmit -p tsconfig.app.json && npm test && npm run build)
(cd backend && .venv/bin/python -m pytest -q)
(cd desktop && npm run typecheck)
```

The chart and UI use Tailwind v4 theme tokens defined in `frontend/src/index.css`.
Vite proxies `/api` and `/ws` to `http://127.0.0.1:8011`, so use `localhost:5173`
rather than a different host/port.
