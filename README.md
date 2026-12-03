# About

- This app is mainly used to help keep track of exposures while drafting best ball teams, it is also used
for tracking historical data of other fantasy leagues I am in.

## Setup (run from `api/`)

```bash
uv sync                      # create .venv and install deps from uv.lock
cp .env.example .env         # then fill in only the sources you use
```

## Dev server

```bash
uv run uvicorn fantasy_api.main:create_app --factory --reload
```

Health check: `curl localhost:8000/healthz` -> `{"status":"ok"}`

## Run it for real (and on your phone)

```bash
cd web && npm run build && cd ../api && uv run serve-app   # API + web app on http://localhost:8000
```

Set `WEB_DIST=../web/dist` in `api/.env`. To reach it from your phone, see
[docs/phone-access.md](docs/phone-access.md) (Tailscale, free).

## Weekly league sync (run from `api/`)

Refreshes every regular-season league's standings from DraftKings, stores each newly finished
week, and simulates advance odds for it. The Leaderboards page reads only what this stores. Run it
once a week after Monday night's games:

```bash
uv run sync-leagues                # refresh from DraftKings, then store new weeks
uv run sync-leagues --no-refresh   # use stored responses; only fetch what was never fetched
```

Needs `BEST_BALL_DB`, `DRAFTKINGS_COOKIE`, `DRAFTKINGS_USER_KEY` and `DRAFTKINGS_DRAFT_GROUP_IDS`
in `api/.env`. A rejected cookie stops the sync before anything is replaced. A full run is about
two requests per league plus one per new week, paced so DraftKings isn't hammered.

To run it automatically every Tuesday at 8 AM on Windows:

```powershell
schtasks /Create /TN "Fantasy league sync" /SC WEEKLY /D TUE /ST 08:00 /TR "cmd /c cd /d E:\Development\fantasy-agent-app\api && uv run sync-leagues >> data\sync.log 2>&1"
```

## Checks (run from `api/`, not the repo root)

```bash
uv run ruff check .
uv run ruff format --check .
uv run mypy src tests
uv run pytest
uv lock --check
```

Auto-fix: `uv run ruff check . --fix` and `uv run ruff format .`


## Tests

```bash
uv run pytest tests
```

## Web (run from `web/`, needs Node 24)

```bash
npm install
npm run dev                  # http://localhost:5173, with the API running on port 8000
```

The dev server proxies `/best-ball` and `/healthz` to the API, so the browser never needs CORS.

Checks: `npm run lint`, `npm run format:check`, `npm run typecheck`, `npm test`, `npm run build`

Format: `npm run format` (Prettier with `.prettierrc.json`: no semicolons, single quotes, width 100)
