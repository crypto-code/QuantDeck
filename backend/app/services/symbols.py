from __future__ import annotations

from datetime import date

PROFILE_ALIASES = {
    "GOOG": "GOOGL",
    "GOOGL": "GOOG",
}


def canonical(symbol: str) -> str:
    return symbol.strip().upper().replace(".", "-")


def alpaca_symbol(symbol: str) -> str:
    return symbol.strip().upper().replace("-", ".")


def finnhub_symbol(symbol: str) -> str:
    return symbol.strip().upper().replace("-", ".")


def yahoo_symbol(symbol: str) -> str:
    return symbol.strip().upper().replace(".", "-")


def display_symbol(symbol: str) -> str:
    return canonical(symbol)


def is_valid_symbol(symbol: str) -> bool:
    s = canonical(symbol)
    if not (1 <= len(s) <= 10):
        return False
    allowed = set("ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789-")
    return all(ch in allowed for ch in s)


def parse_date(value: str | date) -> date:
    if isinstance(value, date):
        return value
    return date.fromisoformat(value[:10])


def profile_candidates(symbol: str) -> list[str]:
    primary = canonical(symbol)
    alias = PROFILE_ALIASES.get(primary)
    return [primary, alias] if alias and alias != primary else [primary]
