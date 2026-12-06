# Grok AI Radar on OpenAlgo

A standalone page at `/ai-radar` that shows the latest output of the 5-stage
AlphaTradePro pipeline, plus the AI code it needs. No Node build, no React
changes: one Flask blueprint, one Jinja template, two static assets.

## What was added

| Path | Purpose |
| --- | --- |
| `blueprints/ai_radar.py` | `/ai-radar` page, `/ai-radar/signal` JSON, `/ai-radar/health` |
| `templates/ai_radar.html` | Page shell (the only template in the project) |
| `static/js/ai_radar.js` | Polling + rendering (external file: CSP forbids inline JS) |
| `static/css/ai_radar.css` | Light/dark theme, mobile-first |
| `ai_core/strategy/ai_trading_strategy.py` | The pipeline runner |
| `ai_core/app/` | Preserved AlphaTradePro package (168-indicator engine, brain services) |

`app.py` has two added lines: the blueprint import (line 76) and
`app.register_blueprint(ai_radar_bp)` (line 335).

The strategy runs as **its own process** and only writes a JSON file; the
blueprint only reads it. This is deliberate: importing `ai_core` into Flask
would make both apps compete for `DATABASE_URL` and the SQLAlchemy models.

## 1. Install OpenAlgo (Windows, Python 3.12+)

```powershell
cd <this workspace>
py -3.12 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -U pip uv
uv run app.py
```

First start creates `.env` with fresh security keys. Open <http://127.0.0.1:5000>,
sign in, connect Fyers/Kotak under **Broker Configuration**, then copy your API
key from **/apikey**.

## 2. Configure the AI pipeline

Add to `.env` (the strategy and Flask both read it):

```ini
AI_SYMBOLS=SBIN,RELIANCE
AI_EXCHANGE=NSE
AI_INTERVAL=15m
AI_PRODUCT=MIS

XAI_API_KEY=xai-...
XAI_MODEL=grok-4-fast

# true = full pipeline, plan logged, no order sent. Flip only after clean runs.
AI_DRY_RUN=true

# Optional; defaults to db/grok_signal.json inside this project
AI_SIGNAL_FILE=db/grok_signal.json
```

`AI_CORE_PATH` is optional when you run the file from `ai_core/strategy/`
because it finds `ai_core/app` itself. Set it to the absolute `ai_core` path if
you upload the script through OpenAlgo's Python Strategy Host instead.

## 3. Run the pipeline

Directly (recommended while testing):

```powershell
cd <this workspace>
.\.venv\Scripts\Activate.ps1
python ai_core\strategy\ai_trading_strategy.py
```

It loops every 15 minutes (`AI_LOOP_SECONDS=900`), does nothing outside
09:15–15:15 IST on weekdays, and writes `db/grok_signal.json` each cycle.

Through OpenAlgo: **Profile → Python Strategies → Add Strategy**, upload the
`.py`, set the IST schedule, and add `AI_CORE_PATH` to `.env`.

## 4. Open the page

<http://127.0.0.1:5000/ai-radar>

Bookmark it, or link it from the React sidebar later (that part does need
`npm run build`).

Each card shows BUY/SELL/WAIT, predicted spot, entry, stop loss, target,
confidence, the model's reasoning, indicator consensus, and a **Stale** badge
when the signal is older than its 15-minute validity. It refreshes every 15
minutes, on tab focus, and on the Refresh button.

## Verify

```powershell
# after starting the strategy once
curl.exe -b cookies.txt http://127.0.0.1:5000/ai-radar/health
# -> {"status":"ok","exists":true,"symbols":["RELIANCE","SBIN"],...}
```

`/ai-radar/signal` returns `{"status":"empty"}` until the first cycle completes.

## Troubleshooting

| Symptom | Cause / fix |
| --- | --- |
| Redirected to login, or 401 JSON | Session expired — sign in; the page sends `Accept: application/json` so it gets 401 instead of a redirect |
| "No signal yet" | Strategy has not run; start it and check its console |
| `AI_CORE_PATH does not point at the AlphaTradePro checkout` | Run from `ai_core/strategy/`, or set the absolute path |
| `Grok HTTP 404` | `XAI_MODEL` is not enabled for your key; check `/v1/models` |
| `history returned an error payload` | Wrong `AI_EXCHANGE`/symbol format, or the broker session is not logged in |
| Console: refused to execute inline script | Never add inline JS; put it in `static/js/` |
| Card shows **Stale** | Loop stopped, or market is closed and the last signal expired |

## Safety

- `AI_DRY_RUN=true` by default — no order is sent until you set it to `false`.
- Execution gates: consensus direction, ≥50% agreement, ≥0.65 confidence,
  entry within 0.60% of LTP, stop within 2.5%, reward:risk ≥ 1.5, no existing
  position.
- The SL-M is placed only after a confirmed fill. If the fill cannot be
  confirmed, the card and log say so — nothing is retried silently.

## Recovery points

- GitHub branch `backup/pre-openalgo-reset` (previous project, pushed)
- `~/.harness-scratch/alphatrade-backup-*.tar.gz` (old repo incl. `.git` and DBs)

`ai_core/` is untracked in this clone of OpenAlgo; commit it to your own remote
if you want it versioned.
