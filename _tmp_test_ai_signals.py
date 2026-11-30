import sys
sys.path.insert(0, '.')
from fastapi.testclient import TestClient
from app.main import app
import app.services.indicator_service as isvc

async def fake_fetch(symbol, interval="5m", limit=300):
    import math
    from datetime import datetime, timedelta
    from app.core import market_time as mt
    step = 300
    now = datetime.now(mt.IST)
    last_start = now - timedelta(seconds=step + 30)
    out = []
    for i in range(120):
        ts = int((last_start - timedelta(seconds=step * (119 - i))).timestamp())
        price = 22000.0 + i * 12 + math.sin(i / 4.0) * 10
        out.append({"ts": ts, "open": price-3, "high": price+18, "low": price-18, "close": price, "volume": 50000+i*100})
    return out

isvc.fetch_candles = fake_fetch

import app.services.fyers_token as ft
ft.get_fyers_token = lambda: "fake_token"

import app.services.fyers_api as fa
async def fake_quotes(symbols):
    return {s: {"ltp": 22000.0, "change": 10.0, "change_percent": 0.05} for s in symbols}
fa.fyers_api_client.get_quotes = fake_quotes

client = TestClient(app)
r = client.get("/api/v1/market/ai/signals?symbols=NIFTY")
print("STATUS:", r.status_code)
print(r.text[:3000])
EOF
