# The Trading Floor — Live Markets + Beginner Learning Center

This build keeps the original Trading Floor layout but upgrades the Live Markets page and Learning Center.

## What changed

### Live Markets
- TradingView Lightweight Charts renders the interactive candlesticks.
- MES, NQ, ES and MNQ can be switched without leaving the page.
- 1m, 5m, 15m, 30m, 1H, 4H and 1D timeframes.
- Crosshair, zoom, pan and fit-to-content controls.
- Historical candles are seeded from the FastAPI backend.
- Databento Live OHLCV updates can update the current candle.
- The UI never invents fake market candles.
- The page clearly separates historical seed data from LIVE stream status.

### Learning Center
The beginner help area was expanded so a new student is not dropped into advanced terminology immediately.

Lessons now include:
1. Start Here: What Am I Looking At?
2. Candlesticks
3. Wicks & Rejection
4. Market Structure
5. Timeframes
6. How Price Reacts
7. Break of Structure (BOS)
8. When Price Goes Sideways
9. Support & Demand
10. Fibonacci Retracement
11. Risk Management
12. Simple Chart-Reading Routine
13. Beginner Glossary

Each lesson uses a plain-English explanation, a short checklist and a visual diagram. The admin lesson editor still lets you edit/add/delete lessons locally.

## IMPORTANT: Netlify + FastAPI

Netlify is serving the frontend, but the FastAPI/Databento backend must run on a server that can keep a Python process and WebSocket connection alive.

If the frontend and backend are on different hosts:

1. Open `config.js`.
2. Set:
   `window.TTF_API_BASE = "https://YOUR-BACKEND-DOMAIN";`
3. Do not put the Databento API key in `config.js`.
4. Put `DATABENTO_API_KEY` in the backend server's environment.
5. Make sure the backend's public HTTPS/WSS URL is reachable from the Netlify site.

If the frontend and backend are served from the same host, leave `TTF_API_BASE` empty.

## Backend setup

1. Install Python 3.10+.
2. From `backend/`:
   `pip install -r requirements.txt`
3. Set the server environment variable:
   `DATABENTO_API_KEY=db-your-key`
4. From the project root:
   `uvicorn backend.app:app --host 0.0.0.0 --port 8000`
5. Open `http://localhost:8000`.

The API key is never placed in `index.html` or `config.js`.

## Databento data access

The backend requests CME Globex data from `GLBX.MDP3`. Your Databento account must have the appropriate market-data access/entitlements. If the backend does not have a valid key or entitlement, the site will show an offline state rather than fabricate candles.

## Backend endpoints

- `GET /api/health`
- `GET /api/market?symbol=MES&interval=5`
- `WebSocket /ws/markets`

Supported symbols:
- MES
- ES
- MNQ
- NQ

Supported intervals:
- 1
- 5
- 15
- 30
- 60
- 240
- 1440

## Security

Never paste your Databento API key into frontend JavaScript, HTML, Netlify client-side environment variables, or a public Git repository. Keep it on the backend server.
