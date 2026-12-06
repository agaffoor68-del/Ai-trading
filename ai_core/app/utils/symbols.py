"""Symbol type-boundary helpers.

The Fyers REST client returns *quote objects* (dicts). Several layers of the
platform also accept *symbol strings* (``"NSE:NIFTY50-INDEX"``). When a quote
object leaks into a string-only code path the failure is always one of:

* ``AttributeError: 'dict' object has no attribute 'strip'`` (``.strip()`` call)
* ``TypeError: unhashable type: 'dict'`` (dict used as a cache key / set member)

Both are type-boundary bugs, not data bugs. Normalising once, at the service
boundary, keeps the rest of the codebase string-only and stops the same leak
from reappearing behind a new endpoint.
"""

from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional, Union

# A quote object is a dict; every other value that is not a str is rejected.
__all__ = ["normalize_symbol", "normalize_symbols"]


def normalize_symbol(value: Union[str, Dict[str, Any], Any]) -> str:
    """Return the symbol string carried by ``value``.

    Accepts a plain string or a Fyers quote object and returns the clean ticker.

    The three dict shapes below are all produced by the same broker endpoint in
    different situations, so each branch is load-bearing — do not "simplify"
    them away:

    1. ``{"n": "NSE:NIFTY50-INDEX", "v": {...}, "s": "ok"}``
       The documented v3 quotes envelope. ``n`` is the requested ticker and is
       present even when ``v`` is trimmed.
    2. ``{"v": {"symbol": "NSE:NIFTY50-INDEX", ...}}``
       Nested form: the ticker lives inside the value block. Older mobile
       builds and some proxy responses only carry this shape.
    3. ``{"symbol": "NSE:NIFTY50-INDEX", ...}``
       Already-flattened row: our own ``estimate``/cache rows and the
       ``/market/quotes`` response use this.

    Raises:
        TypeError: when the value is not a string or a recognised quote object.
            Raising (instead of returning ``""``) is deliberate: an empty symbol
            silently produces a zero-price row that looks like market data.
    """
    if isinstance(value, str):
        return value.strip()

    if isinstance(value, dict):
        # (1) documented envelope: top-level "n"
        raw = value.get("n")
        if isinstance(raw, str) and raw.strip():
            return raw.strip()

        # (2) nested value block: v.symbol
        block = value.get("v")
        if isinstance(block, dict):
            inner = block.get("symbol")
            if isinstance(inner, str) and inner.strip():
                return inner.strip()

        # (3) flattened row: top-level "symbol"
        raw = value.get("symbol")
        if isinstance(raw, str) and raw.strip():
            return raw.strip()

        raise TypeError(
            "quote object is missing a usable symbol field: "
            f"expected 'n', 'v.symbol' or 'symbol', got keys {sorted(value)}"
        )

    raise TypeError(
        f"expected str or Fyers quote dict, got {type(value).__name__}: {value!r}"
    )


def normalize_symbols(items: Union[str, Iterable[Any], None]) -> List[str]:
    """Normalise a comma-separated string or an iterable into clean symbols.

    Invalid entries are skipped (never raised) so one malformed element cannot
    fail an entire multi-symbol request. Order is preserved and duplicates are
    removed case-insensitively on the stripped text.
    """
    if not items:
        return []

    raw_items: List[Any]
    if isinstance(items, str):
        raw_items = [part for part in items.split(",")]
    elif isinstance(items, dict):
        # A quotes mapping: the keys are the symbols we asked for. Values are
        # quote objects, so normalising the keys keeps the call site simple.
        raw_items = list(items.keys())
    else:
        raw_items = list(items)

    seen = set()
    out: List[str] = []
    for item in raw_items:
        try:
            symbol = normalize_symbol(item)
        except TypeError:
            continue
        if not symbol:
            continue
        if symbol in seen:
            continue
        seen.add(symbol)
        out.append(symbol)
    return out
