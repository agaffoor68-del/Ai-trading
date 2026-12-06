# AlphaTradePro → OpenAlgo migration

Four files do the work, plus the commands below:

| Path | What it is |
| --- | --- |
| `strategy/ai_trading_strategy.py` | 5-stage pipeline, OpenAlgo SDK for data + orders, 15-min loop |
| `openalgo_patch/blueprints/grok_radar.py` | `/grok-radar/signal` JSON endpoint |
| `openalgo_patch/frontend/GrokRadarCard.tsx` | Dashboard card (React) |
| `scripts/cleanup_legacy_frontend.*` | Removes the old Next.js UI, reversibly |

---

## 0. Three things that differ from your plan

These change the instructions, so read them once.

1. **There is no `templates/dashboard.html`.** Current OpenAlgo is Flask + **React 19** (`frontend/src`), served as a compiled SPA. Nothing on the dashboard is a Jinja template anymore. The card is therefore a React component plus one backend route, followed by `npm run build`.
2. **You do not need a separate scheduler.** OpenAlgo has a built-in **Python Strategy Host** (`/python`): it uploads a `.py`, runs it as a supervised subprocess, injects `OPENALGO_API_KEY` / `OPENALGO_HOST`, keeps logs, and restarts it. Its schedule is for start/stop times in IST — the 15-minute cadence lives *inside* the script's loop.
3. **`news_service.py` and `decision_engine.py` cannot be imported as-is.** They pull in SQLAlchemy models, the FastAPI settings object and your SQLite DB. The strategy keeps your **indicator engine** (168 indicators, pure pandas) and ports the news scoring and Grok call as small dependency-light functions in the same file. Your originals stay untouched as the reference implementation.

---

## 1. Phase 1 — clean up the old UI

Run from the AlphaTradePro repo root (`D:\AlphaTradePro` or wherever it lives):

```powershell
powershell -ExecutionPolicy Bypass -File .\openalgo_migration\scripts\cleanup_legacy_frontend.ps1
```

macOS/Linux/WSL:

```bash
bash openalgo_migration/scripts/cleanup_legacy_frontend.sh
```

What it does, in order:

1. Refuses to run with uncommitted changes unless you pass `-Force` / `--force`.
2. Creates a recovery branch `archive/legacy-frontend` and a dated tag — **nothing is unrecoverable**.
3. Switches to `migration/openalgo`.
4. `git rm -r frontend` and removes `render.yaml`, `start_frontend.bat`, `runtime.txt`, `vercel.json`, `netlify.toml` when present.
5. Commits the deletion.

Kept on purpose: `app/services/brain/`, `app/services/indicators/`, `app/services/grok_service.py`, `tests/`, `requirements.txt`.

Restore anytime with:

```powershell
git checkout archive/legacy-frontend -- frontend
```

One manual check: if `frontend/.env` existed, rotate any key that was real before deleting it.

---

## 2. Install OpenAlgo (Windows)

Requires **Python 3.12+** and, only if you rebuild the UI, **Node 22**.

```powershell
cd $env:USERPROFILE
git clone --filter=blob:none https://github.com/marketcalls/openalgo.git
cd openalgo

py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1

python -m pip install -U pip uv
uv run app.py
```

Open <http://127.0.0.1:5000>. On first start OpenAlgo generates `.env` with fresh security keys; sign in and add your Fyers/Kotak credentials under **Broker Configuration**.

Then create your API key on the **`/apikey`** page — that key is what the strategy and the card use.

If you prefer the `.env` route instead of the UI, start from the sample and fill it in:

```powershell
Copy-Item .sample.env .env
python -c "import secrets; print(secrets.token_hex(32))"   # paste into APP_KEY
notepad .env
```

Minimum keys for a local Fyers setup:

```ini
APP_KEY='<64-hex from the command above>'
BROKER_API_KEY='<fyers app id>'
BROKER_API_SECRET='<fyers secret>'
REDIRECT_URL='http://127.0.0.1:5000/fyers/callback'
```

`APP_KEY` must be at least 32 characters or the app refuses to boot.

---

## 3. Phase 2 — put the AI pipeline on top of OpenAlgo

### 3.1 Add the settings to OpenAlgo's `.env`

Hosted strategies inherit the app environment, so this is the only place they need to live:

```ini
AI_SYMBOLS=SBIN,RELIANCE
AI_EXCHANGE=NSE
AI_INTERVAL=15m
AI_PRODUCT=MIS

# Your existing checkout, so the 168-indicator engine is reused verbatim
AI_CORE_PATH=D:\AlphaTradePro

XAI_API_KEY=xai-...
XAI_MODEL=grok-4-fast

# Safety: run the whole pipeline, print the plan, send nothing
AI_DRY_RUN=true

AI_SIGNAL_FILE=db/grok_signal.json
```

`XAI_MODEL` must be a model your key can actually call — check `/v1/models` with the same key if a call returns 404.

### 3.2 Load the strategy

Either upload `openalgo_migration/strategy/ai_trading_strategy.py` via **Profile → Python Strategies → Add Strategy**, or copy it into the OpenAlgo folder and run it directly:

```powershell
cd $env:USERPROFILE\openalgo
uv run python C:\AlphaTradePro\openalgo_migration\strategy\ai_trading_strategy.py
```

For the host, set a schedule (e.g. 09:15 → 15:15 IST, Mon–Fri). The script's own loop waits `AI_LOOP_SECONDS` (default 900) between cycles and does nothing outside market hours.

### 3.3 What each stage calls

| Stage | Code path | Notes |
| --- | --- | --- |
| 1 News | `fetch_news()` | 4 RSS feeds, symbol match, keyword score −1…1 |
| 2 Data | `client.history()` | closed candles only; the forming bar is dropped |
| 3 Indicators | `build_indicator_context()` from your repo | all registered indicators; Drops to WAIT if consensus is unavailable |
| 4 Grok | `call_grok()` | strict JSON; parsed defensively |
| 5 Execution | `client.placeorder()` | MARKET entry, then SL-M protection |

Execution gates before any order: consensus direction must match the model, agreement ≥ `AI_MIN_AGREEMENT`, confidence ≥ `AI_MIN_CONFIDENCE`, entry within `AI_MAX_ENTRY_DRIFT_PCT` of LTP, stop within `AI_MAX_SL_PCT`, reward:risk ≥ `AI_MIN_RR`, and no existing position in that symbol.

### 3.4 Go live deliberately

```ini
AI_DRY_RUN=false
AI_RISK_PER_TRADE=1500
AI_QUANTITY=0        # 0 = risk-based sizing, otherwise fixed quantity
```

Start in OpenAlgo's **Analyze** mode first. A successful `placeorder` reply is an *acceptance*, not a fill — the script polls `orderstatus` and only places the SL-M after a confirmed fill; if it cannot confirm, it says so in the log and in the card instead of retrying.

---

## 4. Phase 3 — the Grok AI Radar card

### 4.1 Backend route

```powershell
Copy-Item C:\AlphaTradePro\openalgo_migration\openalgo_patch\blueprints\grok_radar.py `
          $env:USERPROFILE\openalgo\blueprints\grok_radar.py
```

In `openalgo/app.py`, add next to the other blueprint imports:

```python
from blueprints.grok_radar import grok_radar_bp
```

and next to the other `app.register_blueprint(...)` lines:

```python
app.register_blueprint(grok_radar_bp)
```

Check it before touching the UI:

```powershell
# in a browser, signed in:  http://127.0.0.1:5000/grok-radar/health
curl.exe -b cookies.txt http://127.0.0.1:5000/grok-radar/signal
```

`/health` tells you whether the strategy has written a file yet and where it expects it.

### 4.2 The card component

```powershell
Copy-Item C:\AlphaTradePro\openalgo_migration\openalgo_patch\frontend\GrokRadarCard.tsx `
          $env:USERPROFILE\openalgo\frontend\src\components\GrokRadarCard.tsx
```

In `openalgo/frontend/src/pages/Dashboard.tsx`:

1. Add the import at the top:

```tsx
import { GrokRadarCard } from '@/components/GrokRadarCard'
```

2. Insert the card immediately before the stats grid, using this exact anchor (it already exists in the file):

```tsx
      {/* Stats Grid */}
      <GrokRadarCard />
```

It spans the full width (`col-span-full`), polls every 15 minutes, and refreshes when the tab regains focus.

### 4.3 Rebuild and restart

```powershell
cd $env:USERPROFILE\openalgo\frontend
npm ci
npm run build
cd ..
# restart the OpenAlgo process
uv run app.py
```

Reload the dashboard. Until the strategy runs once you will see "No signal yet"; after a cycle the card shows BUY/SELL/WAIT, predicted spot, entry/SL/target, confidence bar and the model's reasoning.

**Do not** try to inject this with an inline `<script>` in a template: OpenAlgo's CSP is `script-src 'self'` by default, so inline scripts are blocked. A compiled React component is the supported path.

---

## 5. Operating notes

- **One Gunicorn worker.** The Python Strategy Host keeps schedules and process state in-process; multiple workers break it.
- **Logs**: the card survives a strategy restart because the file is the source of truth. If the card shows *Stale*, the loop stopped or the market is closed.
- **Editing strategy code** in the host UI means the uploaded copy is authoritative — keep the repo version and the uploaded version in sync, or re-upload after edits.
- **Holidays**: `in_market_hours()` only checks weekday + 09:15–15:15. OpenAlgo's host already refuses to start on exchange holidays, so leave the outer schedule to it.
- **Rate limits**: one `history` + one `quotes` call per symbol per 15 minutes is far below broker limits — the thing that made your old stack painful is gone.
- **Targets are not auto-ordered.** The SL-M is placed automatically; the target is reported to the card. Implement a GTT/exit rule once you trust the entries rather than parking two independent sell orders that can both fire.

## 6. Verification checklist

```powershell
# 1. OpenAlgo is up and the SDK talks to it
python -c "from openalgo import api; c=api(api_key='YOUR_KEY', host='http://127.0.0.1:5000'); print(c.quotes(symbol='SBIN', exchange='NSE'))"

# 2. One pipeline cycle, dry run (inside OpenAlgo's venv, which has the SDK)
cd $env:USERPROFILE\openalgo
.\.venv\Scripts\Activate.ps1
python C:\AlphaTradePro\openalgo_migration\strategy\ai_trading_strategy.py

# 3. The signal file exists and parses
python -c "import json,os;p=os.path.expandvars(r'%USERPROFILE%\openalgo\db\grok_signal.json');print(list(json.load(open(p))['signals']))"
```

Then: `/grok-radar/health` returns `"exists": true`, and the dashboard card renders the same symbol.
