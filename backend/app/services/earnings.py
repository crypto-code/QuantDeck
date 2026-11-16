"""Earnings history, analyst estimates, estimate revisions and earnings alerts (yfinance)."""
from __future__ import annotations

import asyncio
import logging
import math
from datetime import date, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Alert, EstimateSnapshot, User, UserSettings, WatchlistItem
from app.services.cache import cache
from app.services.realtime import alert_hub
from app.services.symbols import canonical
from app.utils import iso, utcnow

log = logging.getLogger(__name__)

CACHE_TTL = 6 * 3600
PERIOD_KEYS = {"0q": "current_q", "+1q": "next_q", "0y": "current_y", "+1y": "next_y"}
DEFAULT_DAYS_BEFORE = 3
SURPRISE_WINDOW_DAYS = 2


# ---------------------------------------------------------------- JSON safety

def _json_safe(value: Any) -> Any:
    """Recursively convert numpy/pandas scalars, dates and NaN/inf into JSON-safe values."""
    if value is None or isinstance(value, (bool, str)):
        return value
    if isinstance(value, dict):
        return {str(k): _json_safe(v) for k, v in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_json_safe(v) for v in value]
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if hasattr(value, "isoformat") and callable(value.isoformat):  # pandas Timestamp
        try:
            if value != value:  # NaT
                return None
            return value.isoformat()
        except Exception:
            return None
    if isinstance(value, int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else None
    if hasattr(value, "item"):  # numpy scalar
        try:
            return _json_safe(value.item())
        except Exception:
            return None
    try:
        f = float(value)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return str(value)


def _num(value: Any) -> float | None:
    try:
        if value is None:
            return None
        f = float(value)
        return round(f, 6) if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _int(value: Any) -> int | None:
    f = _num(value)
    return int(f) if f is not None else None


def _day(value: Any) -> str | None:
    if value is None:
        return None
    try:
        if value != value:  # NaN / NaT
            return None
    except Exception:
        pass
    if hasattr(value, "date") and callable(value.date):
        try:
            return value.date().isoformat()
        except Exception:
            pass
    if isinstance(value, date):
        return value.isoformat()
    text = str(value)[:10]
    try:
        return date.fromisoformat(text).isoformat()
    except ValueError:
        return None


def _frame_rows(frame: Any) -> list[tuple[Any, dict[str, Any]]]:
    """[(index, {col: value})] for a DataFrame; [] for None/empty/non-frames."""
    if frame is None or not hasattr(frame, "iterrows"):
        return []
    if getattr(frame, "empty", True):
        return []
    return [(idx, row.to_dict()) for idx, row in frame.iterrows()]


# ---------------------------------------------------------------- yfinance fetch

def _section(ticker: Any, attr: str, errors: list[str]) -> Any:
    try:
        return getattr(ticker, attr)
    except Exception as exc:
        errors.append(f"{attr}: {exc}")
        return None


def _fetch_earnings_sync(symbol: str) -> dict[str, Any]:
    """Pull raw sections from yfinance. Each attribute fails independently."""
    import yfinance as yf  # noqa: PLC0415

    ticker = yf.Ticker(symbol)
    errors: list[str] = []
    raw = {
        attr: _section(ticker, attr, errors)
        for attr in (
            "earnings_history",
            "earnings_dates",
            "earnings_estimate",
            "revenue_estimate",
            "eps_trend",
            "eps_revisions",
            "calendar",
        )
    }
    raw["_errors"] = errors
    return raw


def _parse_history(raw: dict[str, Any]) -> tuple[list[dict[str, Any]], str | None, str | None]:
    """Return (history rows newest-first, last_report_date, next_date_from_earnings_dates)."""
    today = date.today().isoformat()
    history: list[dict[str, Any]] = []
    last_report: str | None = None
    next_from_dates: str | None = None

    # earnings_dates: index = announcement date (needs lxml in some yfinance versions)
    dated: list[dict[str, Any]] = []
    for idx, row in _frame_rows(raw.get("earnings_dates")):
        day = _day(idx)
        if not day:
            continue
        actual = _num(row.get("Reported EPS"))
        estimate = _num(row.get("EPS Estimate"))
        surprise = _num(row.get("Surprise(%)"))
        if actual is None:
            if day >= today and (next_from_dates is None or day < next_from_dates):
                next_from_dates = day
            continue
        if surprise is None and estimate not in (None, 0):
            surprise = round((actual - estimate) / abs(estimate) * 100, 4)
        dated.append({"date": day, "quarter": None, "eps_estimate": estimate,
                      "eps_actual": actual, "surprise_pct": surprise})
    if dated:
        dated.sort(key=lambda r: r["date"], reverse=True)
        last_report = dated[0]["date"]

    # earnings_history: index = fiscal quarter end, surprisePercent is a fraction
    quarterly: list[dict[str, Any]] = []
    for idx, row in _frame_rows(raw.get("earnings_history")):
        day = _day(idx)
        if not day:
            continue
        actual = _num(row.get("epsActual"))
        estimate = _num(row.get("epsEstimate"))
        surprise = _num(row.get("surprisePercent"))
        surprise = round(surprise * 100, 4) if surprise is not None else None
        if surprise is None and actual is not None and estimate not in (None, 0):
            surprise = (actual - estimate) / abs(estimate) * 100
        quarterly.append({"date": day, "quarter": day, "eps_estimate": estimate,
                          "eps_actual": actual, "surprise_pct": surprise})
    quarterly.sort(key=lambda r: r["date"], reverse=True)

    if dated:
        # Attach fiscal quarters to announcement rows where they line up (report follows quarter end).
        quarters = sorted((q["quarter"] for q in quarterly), reverse=True)
        for row in dated:
            row["quarter"] = next((q for q in quarters if q < row["date"]), None)
            if row["quarter"]:
                quarters.remove(row["quarter"])
        history = dated
    else:
        history = quarterly
    return history[:12], last_report, next_from_dates


def _parse_estimates(raw: dict[str, Any]) -> dict[str, Any]:
    estimates: dict[str, dict[str, Any]] = {}
    for idx, row in _frame_rows(raw.get("earnings_estimate")):
        key = PERIOD_KEYS.get(str(idx))
        if not key:
            continue
        estimates.setdefault(key, {}).update({
            "eps_avg": _num(row.get("avg")),
            "eps_low": _num(row.get("low")),
            "eps_high": _num(row.get("high")),
            "eps_year_ago": _num(row.get("yearAgoEps")),
            "n_analysts": _int(row.get("numberOfAnalysts")),
            "growth": _num(row.get("growth")),
        })
    for idx, row in _frame_rows(raw.get("revenue_estimate")):
        key = PERIOD_KEYS.get(str(idx))
        if not key:
            continue
        entry = estimates.setdefault(key, {})
        entry.update({
            "revenue_avg": _num(row.get("avg")),
            "revenue_low": _num(row.get("low")),
            "revenue_high": _num(row.get("high")),
            "revenue_growth": _num(row.get("growth")),
        })
    base = {"eps_avg": None, "eps_low": None, "eps_high": None, "eps_year_ago": None,
            "n_analysts": None, "growth": None, "revenue_avg": None, "revenue_low": None,
            "revenue_high": None, "revenue_growth": None}
    return {key: {**base, **estimates[key]} for key in PERIOD_KEYS.values() if key in estimates}


def _parse_trend(raw: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for idx, row in _frame_rows(raw.get("eps_trend")):
        key = PERIOD_KEYS.get(str(idx))
        if not key:
            continue
        out.append({
            "period": key,
            "current": _num(row.get("current")),
            "d7": _num(row.get("7daysAgo")),
            "d30": _num(row.get("30daysAgo")),
            "d60": _num(row.get("60daysAgo")),
            "d90": _num(row.get("90daysAgo")),
        })
    return out


def _parse_revisions(raw: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    for idx, row in _frame_rows(raw.get("eps_revisions")):
        key = PERIOD_KEYS.get(str(idx))
        if not key:
            continue
        # yfinance mixes casing (downLast7Days vs upLast7days) across versions.
        lower = {str(k).lower(): v for k, v in row.items()}
        out.append({
            "period": key,
            "up_7d": _int(lower.get("uplast7days")),
            "up_30d": _int(lower.get("uplast30days")),
            "down_7d": _int(lower.get("downlast7days")),
            "down_30d": _int(lower.get("downlast30days")),
        })
    return out


def _parse_next_date(raw: dict[str, Any], fallback: str | None) -> str | None:
    cal = raw.get("calendar")
    today = date.today().isoformat()
    candidates: list[str] = []
    if isinstance(cal, dict):
        dates = cal.get("Earnings Date") or []
        if not isinstance(dates, (list, tuple)):
            dates = [dates]
        candidates = [d for d in (_day(x) for x in dates) if d and d >= today]
    if fallback:
        candidates.append(fallback)
    return min(candidates) if candidates else None


def _empty(symbol: str) -> dict[str, Any]:
    return {
        "symbol": symbol,
        "history": [],
        "estimates": {},
        "eps_trend": [],
        "revisions": [],
        "next_date": None,
        "last_report_date": None,
        "as_of": iso(utcnow()),
        "source": "yfinance",
    }


def _safe_parse(fn, raw, default, errors: list[str]):
    try:
        return fn(raw)
    except Exception as exc:
        errors.append(f"{fn.__name__}: {exc}")
        return default


async def get_earnings(symbol: str) -> dict[str, Any]:
    symbol = canonical(symbol)
    key = f"earnings:{symbol}"
    cached = cache.get(key)
    if cached is not None:
        return cached

    result = _empty(symbol)
    try:
        raw = await asyncio.to_thread(_fetch_earnings_sync, symbol)
    except Exception as exc:
        log.warning("earnings fetch failed for %s: %s", symbol, exc)
        result["error"] = str(exc) or exc.__class__.__name__
        return result

    errors: list[str] = list(raw.get("_errors") or [])
    history, last_report, next_from_dates = _safe_parse(_parse_history, raw, ([], None, None), errors)
    result["history"] = history
    result["last_report_date"] = last_report
    result["estimates"] = _safe_parse(_parse_estimates, raw, {}, errors)
    result["eps_trend"] = _safe_parse(_parse_trend, raw, [], errors)
    result["revisions"] = _safe_parse(_parse_revisions, raw, [], errors)
    result["next_date"] = _safe_parse(lambda r: _parse_next_date(r, next_from_dates), raw, None, errors)
    result = _json_safe(result)

    has_data = bool(result["history"] or result["estimates"] or result["eps_trend"] or result["next_date"])
    if not has_data:
        result["error"] = "; ".join(errors) or "no earnings data available"
        return result
    if errors:
        # Partial data is still useful; don't surface noise for optional sections (e.g. lxml missing).
        log.debug("earnings partial for %s: %s", symbol, errors)
    cache.set(key, result, ttl=CACHE_TTL)
    return result


# ---------------------------------------------------------------- estimate snapshots

async def snapshot_estimates(session: AsyncSession, symbols: list[str]) -> int:
    """Upsert today's estimates/eps_trend per symbol into EstimateSnapshot. Returns rows written."""
    today = date.today().isoformat()
    written = 0
    for raw_symbol in dict.fromkeys(canonical(s) for s in symbols if s):
        data = await get_earnings(raw_symbol)
        if data.get("error") or not (data.get("estimates") or data.get("eps_trend")):
            continue
        payload = {
            "estimates": data.get("estimates") or {},
            "eps_trend": data.get("eps_trend") or [],
            "revisions": data.get("revisions") or [],
            "next_date": data.get("next_date"),
        }
        row = await session.get(EstimateSnapshot, (raw_symbol, today))
        if row is None:
            session.add(EstimateSnapshot(symbol=raw_symbol, date=today, payload_json=payload))
        else:
            row.payload_json = payload
            session.add(row)
        written += 1
    await session.commit()
    return written


async def revision_history(session: AsyncSession, symbol: str, days: int = 120) -> list[dict[str, Any]]:
    symbol = canonical(symbol)
    since = (date.today() - timedelta(days=days)).isoformat()
    rows = (
        await session.execute(
            select(EstimateSnapshot)
            .where(EstimateSnapshot.symbol == symbol, EstimateSnapshot.date >= since)
            .order_by(EstimateSnapshot.date)
        )
    ).scalars()
    out = []
    for row in rows:
        estimates = (row.payload_json or {}).get("estimates") or {}
        out.append({
            "date": row.date,
            "current_q_eps": _num((estimates.get("current_q") or {}).get("eps_avg")),
            "current_y_eps": _num((estimates.get("current_y") or {}).get("eps_avg")),
        })
    return out


# ---------------------------------------------------------------- alerts

async def _alert_exists(session: AsyncSession, user_id: int, symbol: str, kind: str, marker: str) -> bool:
    found = (
        await session.execute(
            select(Alert.id).where(
                Alert.user_id == user_id,
                Alert.symbol == symbol,
                Alert.kind == kind,
                Alert.message.contains(marker),
            ).limit(1)
        )
    ).first()
    return found is not None


async def _snapshot_report_date(session: AsyncSession, symbol: str, lo: str, hi: str) -> str | None:
    """Infer a recent announcement date from stored snapshots' next_date (when earnings_dates is unavailable)."""
    since = (date.fromisoformat(lo) - timedelta(days=30)).isoformat()
    rows = (
        await session.execute(
            select(EstimateSnapshot.payload_json).where(
                EstimateSnapshot.symbol == symbol, EstimateSnapshot.date >= since
            )
        )
    ).scalars()
    hits = sorted({p.get("next_date") for p in rows if p and lo <= str(p.get("next_date") or "") <= hi})
    return hits[-1] if hits else None


async def _create_alert(session: AsyncSession, user_id: int, symbol: str, kind: str,
                        severity: str, message: str, extra: dict[str, Any]) -> Alert:
    alert = Alert(user_id=user_id, symbol=symbol, kind=kind, severity=severity,
                  message=message, created_at=utcnow())
    session.add(alert)
    await session.flush()
    try:
        await alert_hub.broadcast(user_id, {
            "id": alert.id, "symbol": symbol, "severity": severity, "kind": kind,
            "message": message, "created_at": iso(alert.created_at), **extra,
        })
    except Exception as exc:  # pragma: no cover - websocket failures must not stop the cycle
        log.debug("alert broadcast failed: %s", exc)
    return alert


async def earnings_alerts_cycle(session: AsyncSession) -> int:
    """Create pre-earnings and post-report surprise alerts for every user's watchlist."""
    users = list((await session.execute(select(User))).scalars())
    if not users:
        return 0
    watch: dict[int, list[str]] = {}
    for user in users:
        syms = list((await session.execute(
            select(WatchlistItem.symbol).where(WatchlistItem.user_id == user.id)
        )).scalars())
        if syms:
            watch[user.id] = sorted({canonical(s) for s in syms})
    all_symbols = sorted({s for syms in watch.values() for s in syms})
    if not all_symbols:
        return 0

    sem = asyncio.Semaphore(4)

    async def _load(sym: str) -> tuple[str, dict[str, Any]]:
        async with sem:
            try:
                return sym, await get_earnings(sym)
            except Exception as exc:
                return sym, {"error": str(exc)}

    data = dict(await asyncio.gather(*(_load(s) for s in all_symbols)))
    today = date.today()
    window_lo = (today - timedelta(days=SURPRISE_WINDOW_DAYS)).isoformat()
    created = 0

    for user_id, symbols in watch.items():
        prefs_row = await session.get(UserSettings, user_id)
        prefs = (prefs_row.alert_prefs_json if prefs_row else None) or {}
        try:
            days_before = int(prefs.get("earnings_days_before", DEFAULT_DAYS_BEFORE))
        except (TypeError, ValueError):
            days_before = DEFAULT_DAYS_BEFORE

        for sym in symbols:
            info = data.get(sym) or {}
            if not info or (info.get("error") and not info.get("history") and not info.get("next_date")):
                continue

            # Upcoming report
            next_date = info.get("next_date")
            if next_date:
                try:
                    delta = (date.fromisoformat(next_date) - today).days
                except ValueError:
                    delta = -1
                if 0 <= delta <= days_before:
                    marker = f"earnings on {next_date}"
                    if not await _alert_exists(session, user_id, sym, "earnings", marker):
                        when = "today" if delta == 0 else ("tomorrow" if delta == 1 else f"in {delta} days")
                        est = (info.get("estimates") or {}).get("current_q") or {}
                        eps = est.get("eps_avg")
                        suffix = f"; consensus EPS {eps:.2f}" if isinstance(eps, (int, float)) else ""
                        await _create_alert(
                            session, user_id, sym, "earnings", "medium",
                            f"{sym}: {marker} ({when}){suffix}",
                            {"earnings_date": next_date},
                        )
                        created += 1

            # Post-report surprise
            reported = next((r for r in info.get("history") or [] if r.get("eps_actual") is not None), None)
            if not reported:
                continue
            report_date = info.get("last_report_date")
            if not report_date:
                report_date = await _snapshot_report_date(session, sym, window_lo, today.isoformat())
            if not report_date or not (window_lo <= report_date <= today.isoformat()):
                continue
            if reported.get("quarter") and reported["quarter"] >= report_date:
                continue  # latest actual belongs to a quarter not yet reported on report_date
            marker = f"reported {report_date}"
            if await _alert_exists(session, user_id, sym, "earnings:surprise", marker):
                continue
            actual, estimate, surprise = reported.get("eps_actual"), reported.get("eps_estimate"), reported.get("surprise_pct")
            parts = [f"{sym}: {marker} — EPS {actual:.2f}"]
            if isinstance(estimate, (int, float)):
                parts.append(f" vs est {estimate:.2f}")
            if isinstance(surprise, (int, float)):
                parts.append(f" ({surprise:+.1f}% {'beat' if surprise >= 0 else 'miss'})")
            severity = "high" if isinstance(surprise, (int, float)) and abs(surprise) >= 10 else "medium"
            await _create_alert(
                session, user_id, sym, "earnings:surprise", severity, "".join(parts),
                {"earnings_date": report_date, "surprise_pct": surprise},
            )
            created += 1

    await session.commit()
    return created
