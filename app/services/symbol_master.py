"""
Phase 1: Symbol Master Downloader

Downloads and parses Fyers Symbol Master CSVs (NSE_CM.csv, NSE_FO.csv)
into the local PostgreSQL database.

Non-Negotiable Rule: Fyers API v3 is the ONLY data source.
"""

import asyncio
import io
import logging
import os
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

import aiohttp
import pandas as pd
from sqlalchemy import func

from app.core.config import settings
from app.core.database import SessionLocal, Instrument, init_db
from app.core.datetime_utils import naive_as_ist, now_ist

IST = ZoneInfo("Asia/Kolkata")
logger = logging.getLogger(__name__)

# A full sync parses/rewrites ~88k rows and takes ~3 minutes on Render.  Reuse
# the local table for this long after a successful sync so restarts do not
# delay readiness.  Override with SYMBOL_MASTER_MAX_AGE_HOURS if needed.
SYMBOL_MASTER_MAX_AGE_HOURS = int(os.getenv("SYMBOL_MASTER_MAX_AGE_HOURS", "24"))

# Fyers Symbol Master CSV URLs (NSE only)
SYMBOL_MASTER_FILES = {
    "NSE_CM": "NSE_CM.csv",
    "NSE_FO": "NSE_FO.csv",
}

# Current Fyers symbol-master schema: headerless, 21 fields per record.
FYERS_COLUMNS = [
    "fytoken",
    "symbol_description",
    "instrument_type",
    "lot_size",
    "tick_size",
    "ISIN",
    "trading_session",
    "last_update_date",
    "expiry_date",
    "symbol_ticker",
    "exchange_code",
    "segment",
    "scrip_code",
    "underlying_symbol",
    "underlying_scrip_code",
    "strike_price",
    "option_type",
    "underlying_fytoken",
    "reserved_1",
    "reserved_2",
    "reserved_3",
]


def _cell(value) -> str:
    """Normalise a CSV cell to a stripped string.

    Blank cells arrive as ``None`` *or* as a float NaN depending on the pandas
    version (``DataFrame.replace("", None)`` re-introduces NaN on pandas 3).
    NaN is truthy, so passing it straight to ``strptime``/``.isdigit()`` raised
    and the row was silently dropped.  Anything that is not a real string
    becomes ``""`` so the caller's own validation decides what to do.
    """
    if value is None:
        return ""
    if isinstance(value, float):
        # NaN is the only float a CSV cell can produce here.
        return "" if value != value else str(value)
    try:
        if pd.isna(value):
            return ""
    except (TypeError, ValueError):
        pass
    return str(value).strip()


def get_symbol_master_last_updated() -> datetime | None:
    """Timestamp of the last successful symbol-master sync (IST-aware)."""
    try:
        db = SessionLocal()
        try:
            value = db.query(func.max(Instrument.updated_at)).scalar()
        finally:
            db.close()
        if value is None:
            return None
        # DB columns are naive; rows are written with IST timestamps.
        return naive_as_ist(value)
    except Exception:
        logger.exception("Could not read symbol master last-updated timestamp")
        return None


def is_symbol_master_fresh(max_age_hours: int = SYMBOL_MASTER_MAX_AGE_HOURS) -> bool:
    """True when the cached symbol master was loaded within ``max_age_hours``.

    One MAX() query avoids an 88k-row download/rewrite on every restart.  Any
    lookup failure returns False so callers fall back to a full sync rather
    than serving a master of unknown age.
    """
    last_updated = get_symbol_master_last_updated()
    if last_updated is None:
        logger.info("Symbol master cache is empty; a full sync is required")
        return False
    age = now_ist() - last_updated
    fresh = age < timedelta(hours=max_age_hours)
    logger.info(
        "Symbol master last synced %s (age %s); %s",
        last_updated.isoformat(),
        age,
        "using cached data" if fresh else "cache expired, full sync required",
    )
    return fresh


class SymbolMasterDownloader:
    """
    Downloads and parses Fyers Symbol Master CSVs into PostgreSQL.
    Only NSE segments are supported (Fyers data source).
    """

    def __init__(self):
        # Strip trailing slash to avoid double-slash in URL construction
        self.base_url = settings.FYERS_SYMBOL_MASTER_BASE.rstrip('/')
        self.session: aiohttp.ClientSession | None = None

    async def _get_session(self) -> aiohttp.ClientSession:
        if self.session is None or self.session.closed:
            self.session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=60)
            )
        return self.session

    async def download_csv(self, filename: str) -> str:
        """Download a symbol master CSV from Fyers."""
        session = await self._get_session()
        url = f"{self.base_url}/{filename}"
        logger.info("Downloading %s", url)

        async with session.get(url) as resp:
            if resp.status != 200:
                logger.warning("Failed to download %s: HTTP %s - %s", filename, resp.status, url)
                return ""
            return await resp.text(encoding="utf-8-sig")

    def parse_csv(self, csv_content: str, exchange: str) -> list[dict]:
        """Parse the current headerless Fyers 21-column CSV safely."""
        if not csv_content.strip():
            logger.warning("Empty CSV content for %s", exchange)
            return []

        try:
            # Fyers masters are headerless; assigning the schema during parsing
            # prevents pandas from inferring a first-row header or shifting names.
            df = pd.read_csv(
                io.StringIO(csv_content.lstrip("\ufeff")),
                header=None,
                names=FYERS_COLUMNS,
                dtype=str,
                skipinitialspace=True,
                encoding="utf-8-sig",
                on_bad_lines="warn",
            )
            if df.empty:
                logger.warning("No rows found in %s symbol master", exchange)
                return []

            logger.info("Raw DataFrame shape for %s: %s", exchange, df.shape)
            logger.info("Columns for %s: %s", exchange, list(df.columns))

            # CSV is read with dtype=str so all columns are string-like.
            # Strip whitespace from all columns - works across pandas versions.
            for col in df.columns:
                df[col] = df[col].str.strip()
            # Keep blank cells as None rather than pandas NaN (which is truthy and
            # can otherwise reach datetime parsing as a float).
            df = df.astype(object).where(pd.notna(df), None)

            df["instrument_type"] = df["instrument_type"].fillna("").astype(str).str.strip()
            df["option_type"] = df["option_type"].fillna("").astype(str).str.strip().str.upper()
            df["symbol_ticker"] = df["symbol_ticker"].fillna("").astype(str).str.strip()
            df["segment"] = df["segment"].fillna("").astype(str).str.strip()

            # Fyers has shipped FO master revisions where the instrument code
            # is blank or represented differently. The CE/PE field and the
            # canonical ticker suffix are authoritative for option contracts.
            is_option = (
                df["option_type"].isin(["CE", "PE"])
                | df["symbol_ticker"].str.upper().str.endswith(("CE", "PE"))
            )
            df.loc[is_option, "instrument_type"] = "12"
            df.loc[
                is_option & ~df["option_type"].isin(["CE", "PE"]), "option_type"
            ] = df.loc[
                is_option & ~df["option_type"].isin(["CE", "PE"]), "symbol_ticker"
            ].str.upper().str[-2:]
            is_future = (
                df["symbol_ticker"].str.upper().str.endswith("FUT")
                & ~is_option
            )
            df.loc[is_future & df["instrument_type"].eq(""), "instrument_type"] = "11"
            logger.info(
                "Fyers instrument_type counts for %s: %s",
                exchange,
                df["instrument_type"].replace("", pd.NA).value_counts(dropna=False).to_dict(),
            )

            df = df.replace("", None)
            df = df[df["fytoken"].notna() & df["fytoken"].str.isnumeric()]
            df = df[df["symbol_ticker"].notna()]

            # Current Fyers Exchange Instrument Type codes: 0 = cash-market equity;
            # 11/12 are futures/options in the F&O master. Trading series (EQ/BE/BZ)
            # are suffixes of symbol_ticker and are intentionally not stored as this code.
            if exchange == "NSE_CM":
                df = df[df["instrument_type"].isin(["0", "10", "EQ", "EQUITY", "STK"])]
                logger.info("Filtered cash-market instrument types for %s", exchange)
            elif exchange == "NSE_FO":
                df = df[df["instrument_type"].isin(["11", "11.0", "12", "12.0", "FUT", "OPT", "FUTURE", "OPTION"])]
                logger.info("Filtered FUT/OPT instrument types for %s", exchange)

            logger.info(f"Filtered DataFrame shape for {exchange}: {df.shape}")

            if not df.empty:
                logger.info("Sample filtered rows for %s:\n%s", exchange, df[
                    ['fytoken', 'symbol_ticker', 'symbol_description',
                     'instrument_type', 'segment', 'expiry_date', 'strike_price', 'option_type']
                ].head(10).to_string())

            if df.empty:
                logger.warning(f"No valid instrument rows found for {exchange} after filtering")
                return []

            instruments = []
            for _, row in df.iterrows():
                try:
                    if not row.get('symbol_ticker') or not row.get('fytoken'):
                        continue

                    # Preserve the canonical ticker supplied by Fyers. If a
                    # ticker lacks its exchange prefix, use the NSE prefix.
                    symbol_ticker = row['symbol_ticker']
                    if ':' not in symbol_ticker:
                        symbol_ticker = f"NSE:{symbol_ticker}"

                    lot_size_value = _cell(row.get('lot_size'))
                    lot_size = int(lot_size_value) if lot_size_value.isdigit() else None
                    strike_value = _cell(row.get('strike_price'))
                    try:
                        strike = float(strike_value) if strike_value else None
                    except (TypeError, ValueError):
                        strike = None

                    # Parse expiry date - handle multiple formats.
                    expiry = None
                    expiry_value = _cell(row.get('expiry_date'))
                    if expiry_value:
                        for date_format in ("%Y-%m-%d", "%d-%b-%Y", "%d-%B-%Y", "%Y/%m/%d", "%d/%m/%Y", "%d-%b-%y", "%d-%b-%Y"):
                            try:
                                expiry = datetime.strptime(expiry_value, date_format)
                                break
                            except ValueError:
                                continue
                    # Fallback: derive expiry from the symbol ticker when the
                    # CSV expiry column is empty or unparseable (e.g. NIFTY26DEC25800CE).
                    if expiry is None:
                        try:
                            import re
                            m = re.search(r"(\d{2})([A-Z]{3})(\d{3,})", symbol_ticker)
                            if m:
                                dd, mon, _ = m.groups()
                                current_year = datetime.now(IST).year
                                expiry = datetime.strptime(f"{dd}-{mon}-{current_year}", "%d-%b-%Y")
                        except Exception:
                            pass

                    instruments.append(
                        {
                            "symbol": symbol_ticker,
                            "name": row.get('symbol_description') or row.get('underlying_symbol') or symbol_ticker,
                            "exchange": exchange,
                            "segment": row.get('segment'),
                            "lot_size": lot_size,
                            "tick_size": row.get('tick_size'),
                            "instrument_type": row.get('instrument_type'),
                            "expiry": expiry,
                            "strike": strike,
                            "option_type": row.get('option_type'),
                            "fyers_token": row['fytoken'],
                            "is_active": 1,
                            "created_at": datetime.now(IST),
                            "updated_at": datetime.now(IST),
                        }
                    )
                except Exception as e:
                    logger.warning(f"Skipping row due to parse error: {e}")
                    continue

            logger.info(f"Successfully parsed {len(instruments)} instruments from {exchange}")
            return instruments

        except Exception as e:
            logger.error(f"Failed to parse CSV for {exchange}: {e}")
            import traceback
            logger.error(traceback.format_exc())
            return []

    async def load_all_if_stale(self, force: bool = False) -> int | None:
        """Load the master only when the cached copy is missing or stale.

        Returns the number of instruments loaded, or ``None`` when the cached
        table was reused (no download, no DB rewrite, no startup delay).
        ``force=True`` bypasses the cache for explicit re-syncs or for a table
        detected as corrupt/old-format.
        """
        if not force and is_symbol_master_fresh():
            logger.info(
                "Skipping Fyers Symbol Master download: refreshed within the last %s hours",
                SYMBOL_MASTER_MAX_AGE_HOURS,
            )
            return None
        return await self.load_all()

    async def load_all(self):
        """Download and load all symbol master files into PostgreSQL."""
        init_db()  # Ensure tables exist

        db = SessionLocal()
        try:
            # Clean up old broken symbol format (e.g., NIFTY26D0117600CE) across ALL exchanges
            # before per-exchange sync to prevent duplicate keys and clutter.
            old_format_deleted = db.query(Instrument).filter(
                Instrument.is_active == 1,
                Instrument.symbol.like("%D0%"),
            ).delete(synchronize_session=False)
            if old_format_deleted:
                logger.info(f"Cleaned up {old_format_deleted} rows with old broken symbol format")
                db.commit()

            total_instruments = 0
            any_success = False
            for exchange, filename in SYMBOL_MASTER_FILES.items():
                logger.info(f"Processing {exchange} symbol master...")

                csv_content = await self.download_csv(filename)
                if not csv_content.strip():
                    logger.error(f"Empty or failed CSV download for {filename} - HTTP error or empty response")
                    continue

                # Validate required columns are present in CSV
                if not self._validate_csv_structure(csv_content, exchange):
                    logger.error(f"CSV structure validation failed for {filename} - missing required columns")
                    continue

                instruments = self.parse_csv(csv_content, exchange)
                logger.info(f"Parsed {len(instruments)} instruments from {filename}")

                if not instruments:
                    logger.error(f"No valid instruments parsed from {filename} - all rows filtered out")
                    continue

                # Validate we have the expected instrument types
                if not self._validate_instrument_types(instruments, exchange):
                    logger.error(f"Instrument type validation failed for {filename} - unexpected instrument types")
                    continue

                # Validate option contracts have proper expiry and strike
                if exchange == "NSE_FO" and not self._validate_option_contracts(instruments):
                    logger.error(f"Option contract validation failed for {filename} - missing expiry/strike")
                    continue

                # Clear existing instruments for this exchange ONLY after successful parsing
                db.query(Instrument).filter(Instrument.exchange == exchange).delete()
                db.commit()

                # Batch insert
                batch_size = 1000
                inserted_count = 0
                for i in range(0, len(instruments), batch_size):
                    batch = instruments[i : i + batch_size]
                    db.bulk_insert_mappings(Instrument, batch)
                    db.commit()
                    inserted_count += len(batch)
                    logger.info(
                        f"Inserted {inserted_count}/{len(instruments)} "
                        f"{exchange} instruments"
                    )

                total_instruments += len(instruments)
                any_success = True
                logger.info(f"Successfully loaded {len(instruments)} instruments for {exchange}")

            if not any_success:
                raise RuntimeError("Symbol master sync failed: no instruments loaded from any exchange")

            logger.info(f"Symbol master load complete: {total_instruments} total instruments")
            return total_instruments
        except Exception as e:
            logger.exception(f"Symbol master synchronization failed: {e}")
            raise
        finally:
            db.close()

    def _validate_csv_structure(self, csv_content: str, exchange: str) -> bool:
        """Validate CSV has expected structure and required columns."""
        try:
            # First check raw CSV structure before pandas assigns column names
            sample_lines = csv_content.strip().split("\n")[:5]
            if not sample_lines:
                logger.warning(f"CSV for {exchange} has no data rows")
                return False
            # Check first line has expected number of fields
            first_line_fields = sample_lines[0].split(",")
            if len(first_line_fields) != len(FYERS_COLUMNS):
                logger.error(f"CSV for {exchange} has {len(first_line_fields)} fields, expected {len(FYERS_COLUMNS)}")
                return False

            df = pd.read_csv(
                io.StringIO(csv_content.lstrip("\ufeff")),
                header=None,
                names=FYERS_COLUMNS,
                dtype=str,
                skipinitialspace=True,
                encoding="utf-8-sig",
                on_bad_lines="warn",
                nrows=5,  # Only check first few rows
            )
            if df.empty:
                logger.warning(f"CSV for {exchange} has no data rows")
                return False
            # Check key columns have data
            key_cols = ["fytoken", "symbol_ticker", "instrument_type"]
            for col in key_cols:
                if col not in df.columns:
                    logger.error(f"Required column '{col}' missing from {exchange} CSV")
                    return False
            return True
        except Exception as e:
            logger.error(f"CSV structure validation error for {exchange}: {e}")
            return False

    def _validate_instrument_types(self, instruments: list[dict], exchange: str) -> bool:
        """Validate that parsed instruments have expected types for the exchange."""
        if not instruments:
            return False
        types = set(inst.get("instrument_type") for inst in instruments if inst.get("instrument_type"))
        if exchange == "NSE_CM":
            expected = {"0", "10", "EQ", "EQUITY", "STK"}
            if not types & expected:
                logger.warning(f"NSE_CM: no cash-market instruments found. Types: {types}")
                return False
        elif exchange == "NSE_FO":
            expected = {"11", "11.0", "12", "12.0", "FUT", "OPT", "FUTURE", "OPTION"}
            if not types & expected:
                logger.warning(f"NSE_FO: no F&O instruments found. Types: {types}")
                return False
        return True

    def _validate_option_contracts(self, instruments: list[dict]) -> bool:
        """Validate option contracts have required fields."""
        option_instruments = [i for i in instruments if i.get("option_type") in ("CE", "PE")]
        if not option_instruments:
            logger.warning("No option contracts (CE/PE) found in NSE_FO")
            return False
        # Check expiry and strike are present
        missing_expiry = sum(1 for i in option_instruments if not i.get("expiry"))
        missing_strike = sum(1 for i in option_instruments if i.get("strike") is None)
        if missing_expiry or missing_strike:
            logger.warning(f"Option contracts missing data: {missing_expiry} missing expiry, {missing_strike} missing strike")
            # Don't fail - some contracts might have incomplete data but we log it
        logger.info(f"Validated {len(option_instruments)} option contracts")
        return True

    async def close(self):
        if self.session and not self.session.closed:
            await self.session.close()


async def get_options_chain(symbol: str, expiry: str, strikes_each_side: int = 10) -> dict:
    """Return available CE/PE contracts nearest to the live ATM strike."""
    from app.services.fyers_api import fyers_api_client

    index_symbols = {
        "NIFTY": "NSE:NIFTY50-INDEX",
        "BANKNIFTY": "NSE:NIFTYBANK-INDEX",
        "FINNIFTY": "NSE:FINNIFTY-INDEX",
        "MIDCPNIFTY": "NSE:MIDCPNIFTY-INDEX",
        "SENSEX": "BSE:SENSEX-INDEX",
    }
    normalized_symbol = symbol.strip().upper()
    index_ticker = index_symbols.get(normalized_symbol)
    if not index_ticker:
        raise ValueError(f"Unsupported options underlying: {symbol}")
    if not 1 <= strikes_each_side <= 50:
        raise ValueError("strikes_each_side must be between 1 and 50")

    quote = await fyers_api_client.get_quotes([index_ticker])
    spot_price = (quote or {}).get(index_ticker, {}).get("ltp")
    if spot_price is None and quote:
        spot_price = next(iter(quote.values())).get("ltp") if not any(
            key == "error" for key in quote
        ) else None
    if not isinstance(spot_price, (int, float)) or spot_price <= 0:
        raise RuntimeError(f"Live LTP unavailable for {normalized_symbol}")

    expiry_date = datetime.strptime(expiry, "%Y-%m-%d").date()

    def load_contracts() -> list[dict]:
        db = SessionLocal()
        try:
            candidates = db.query(Instrument).filter(
                Instrument.symbol.ilike(f"%{normalized_symbol}%"),
                Instrument.expiry >= datetime.combine(expiry_date, datetime.min.time()),
                Instrument.expiry < datetime.combine(expiry_date, datetime.max.time()),
                Instrument.instrument_type.in_(["12", "12.0", "OPT", "OPTION"]),
                Instrument.option_type.in_(["CE", "PE"]),
                Instrument.is_active == 1,
            ).all()
            by_strike: dict[float, dict] = {}
            for instrument in candidates:
                try:
                    strike = float(instrument.strike)
                except (TypeError, ValueError):
                    continue
                legs = by_strike.setdefault(strike, {"strike": strike, "call": None, "put": None})
                option_type = (instrument.option_type or "").upper()
                legs["call" if option_type == "CE" else "put"] = {
                    "symbol": instrument.symbol,
                    "fyers_token": instrument.fyers_token,
                }
            return list(by_strike.values())
        finally:
            db.close()

    contracts = await asyncio.to_thread(load_contracts)
    available_strikes = sorted(row["strike"] for row in contracts)
    if not available_strikes:
        return {"symbol": normalized_symbol, "expiry": expiry, "spot_price": spot_price, "atm_strike": None, "option_chain": []}

    atm_strike = min(available_strikes, key=lambda strike: abs(strike - spot_price))
    atm_index = available_strikes.index(atm_strike)
    start = max(0, atm_index - strikes_each_side)
    end = min(len(available_strikes), atm_index + strikes_each_side + 1)
    selected = set(available_strikes[start:end])
    return {
        "symbol": normalized_symbol,
        "expiry": expiry,
        "spot_price": spot_price,
        "atm_strike": atm_strike,
        "option_chain": [row for row in contracts if row["strike"] in selected],
    }


async def main():
    downloader = SymbolMasterDownloader()
    try:
        await downloader.load_all()
    finally:
        await downloader.close()


if __name__ == "__main__":
    asyncio.run(main())
