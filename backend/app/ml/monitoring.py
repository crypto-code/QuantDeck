"""Rolling model performance tracking, live prediction logging, drift and degradation."""
from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Awaitable, Callable
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
from sqlalchemy import select
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.models import Bar, JobRun, PredictionLog
from app.utils import utcnow

log = logging.getLogger(__name__)


def _artifact_root() -> Path:
    try:
        from app.ml import registry

        return registry.artifact_root()
    except Exception as exc:  # pragma: no cover
        log.debug("Artifact root resolution failed: %s", exc)
        return settings.model_dir


def compute_rolling_ic(
    ensemble_path: Path,
    panel: Any = None,
    window_days: int = 60,
) -> dict:
    """Load the ensemble JSON, compute rolling IC over the last ``window_days`` of the
    test set using stored slice data, and detect performance degradation.

    ``panel`` is accepted for interface compatibility but the computation uses
    pre-computed slice metrics stored inside the ensemble JSON.

    Returns a dict with keys: rolling_ic, rolling_hit, baseline_ic, degraded.
    ``degraded`` is True when rolling_ic < 0.5 * baseline_ic (val IC).
    """
    try:
        ensemble = json.loads(ensemble_path.read_text())
    except Exception as exc:
        log.warning("Failed to load ensemble from %s: %s", ensemble_path, exc)
        return {
            "rolling_ic": 0.0,
            "rolling_hit": 0.0,
            "baseline_ic": 0.0,
            "degraded": True,
        }

    baseline_ic = float(
        ((ensemble.get("ensemble") or {}).get("val") or {}).get("ic") or 0.0
    )

    slices: list[dict[str, Any]] = ensemble.get("slices") or []

    if not slices:
        # Fall back to overall test metrics when no slices are available
        test_metrics = (ensemble.get("ensemble") or {}).get("test") or {}
        return {
            "rolling_ic": float(test_metrics.get("ic") or 0.0),
            "rolling_hit": float(test_metrics.get("hit") or 0.0),
            "baseline_ic": round(baseline_ic, 4),
            "degraded": False,
        }

    # Find the most recent date across all slices
    try:
        most_recent = max(date.fromisoformat(str(s["to"])) for s in slices if s.get("to"))
    except Exception:
        most_recent = date.today()

    cutoff = most_recent - timedelta(days=window_days)

    # Select slices whose "to" date falls within the rolling window
    recent_slices = [
        s for s in slices if s.get("to") and date.fromisoformat(str(s["to"])) >= cutoff
    ]

    if not recent_slices:
        # No slice in the window; use the last available slice as a proxy
        recent_slices = slices[-1:]

    total_n = sum(int(s.get("n") or 0) for s in recent_slices)
    if total_n <= 0:
        rolling_ic = float(slices[-1].get("ic") or 0.0)
        rolling_hit = float(slices[-1].get("hit") or 0.0)
    else:
        rolling_ic = sum(
            float(s.get("ic") or 0.0) * int(s.get("n") or 0) for s in recent_slices
        ) / total_n
        rolling_hit = sum(
            float(s.get("hit") or 0.0) * int(s.get("n") or 0) for s in recent_slices
        ) / total_n

    degraded = bool(rolling_ic < 0.5 * baseline_ic)

    return {
        "rolling_ic": round(float(rolling_ic), 4),
        "rolling_hit": round(float(rolling_hit), 4),
        "baseline_ic": round(baseline_ic, 4),
        "degraded": degraded,
    }


def check_all_horizons(horizons: list[int] | None = None) -> list[dict]:
    """For each horizon, load the ensemble JSON and compute rolling IC.

    Returns a list of status dicts, one per horizon, each containing:
        horizon, rolling_ic, rolling_hit, baseline_ic, degraded.
    """
    if horizons is None:
        horizons = [1, 5, 10]

    results: list[dict] = []
    for horizon in horizons:
        ensemble_path = _artifact_root() / f"ensemble_h{horizon}.json"
        if not ensemble_path.exists():
            results.append(
                {
                    "horizon": horizon,
                    "rolling_ic": None,
                    "rolling_hit": None,
                    "baseline_ic": None,
                    "degraded": False,
                    "status": "no_model",
                }
            )
            continue
        try:
            status = compute_rolling_ic(ensemble_path, panel=None)
            status["horizon"] = horizon
            status.setdefault("status", "degraded" if status.get("degraded") else "ok")
            status.setdefault("source", "backtest")
            results.append(status)
        except Exception as exc:
            log.warning("Monitoring failed for h%d: %s", horizon, exc)
            results.append(
                {
                    "horizon": horizon,
                    "rolling_ic": None,
                    "rolling_hit": None,
                    "baseline_ic": None,
                    "degraded": False,
                    "status": "error",
                }
            )
    return results


# -- live monitoring ----------------------------------------------------------

_NY = ZoneInfo("America/New_York")
HORIZONS = (1, 5, 10)
LIVE_WINDOW_DAYS = 60          # trading days (distinct prediction dates)
MIN_LIVE_N = 30                # realized rows before live stats replace backtest slices
IC_Z = 1.6449                  # lower end of a two-sided 90% interval
PSI_RETRAIN = 0.25
IC_BREACH_CHECKS = 3
RETRAIN_COOLDOWN_DAYS = 3
CHECK_JOB = "ml_monitor_check"
RETRAIN_JOB = "ml_auto_retrain"


def _market_date(value: Any = None) -> date:
    if isinstance(value, date) and not isinstance(value, datetime):
        return value
    if value:
        try:
            stamp = pd.Timestamp(value)
            if stamp.tzinfo is None:
                stamp = stamp.tz_localize("UTC")
            return stamp.tz_convert(_NY).date()
        except Exception:
            pass
    return datetime.now(_NY).date()


def _num(value: Any) -> float | None:
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result if np.isfinite(result) else None


def _is_baseline(payload: dict[str, Any]) -> bool:
    version = str(payload.get("model_version") or "")
    return (
        not version
        or version.startswith("baseline")
        or bool(payload.get("fallback"))
        or "baseline" in (payload.get("models") or {})
    )


async def log_prediction(
    session: AsyncSession,
    symbol: str,
    horizon: int,
    payload: dict[str, Any],
    *,
    commit: bool = True,
) -> bool:
    """Record one live model forecast per symbol/horizon/market day (idempotent upsert).

    Baseline/fallback payloads are skipped. Realized fields are never touched here.
    Returns True when a row was written.
    """
    if not payload or _is_baseline(payload):
        return False
    expected = _num(payload.get("expected_return"))
    if expected is None:
        return False
    quantiles = payload.get("quantiles") or {}
    close = _num(payload.get("last_close")) or _num(payload.get("close"))
    if close is None:
        price = _num(payload.get("expected_price"))
        if price is not None and 1 + expected > 0:
            close = price / (1 + expected)
    drivers = [d for d in (payload.get("drivers") or []) if isinstance(d, dict)][:10]
    values = {
        "symbol": str(symbol).upper(),
        "horizon": int(horizon),
        "as_of": _market_date(payload.get("as_of")).isoformat(),
        "model_version": str(payload.get("model_version") or "")[:64],
        "expected_return": expected,
        "q10": _num(quantiles.get("q10")),
        "q90": _num(quantiles.get("q90")),
        "close_at_pred": close,
        "drivers_json": drivers,
        "created_at": utcnow(),
    }
    stmt = sqlite_insert(PredictionLog).values(**values)
    stmt = stmt.on_conflict_do_update(
        index_elements=["symbol", "horizon", "as_of"],
        set_={k: values[k] for k in ("model_version", "expected_return", "q10", "q90", "close_at_pred", "drivers_json", "created_at")},
    )
    await session.execute(stmt)
    if commit:
        await session.commit()
    return True


async def fill_realized(session: AsyncSession, today: date | None = None) -> int:
    """Fill realized_return once ``horizon`` completed daily bars exist after as_of."""
    today = today or datetime.now(_NY).date()
    pending = list(
        (await session.execute(select(PredictionLog).where(PredictionLog.realized_return.is_(None)))).scalars()
    )
    if not pending:
        return 0
    by_symbol: dict[str, list[PredictionLog]] = {}
    for row in pending:
        by_symbol.setdefault(row.symbol, []).append(row)
    filled = 0
    for symbol, rows in by_symbol.items():
        earliest = min(date.fromisoformat(r.as_of) for r in rows) - timedelta(days=10)
        bars = (
            await session.execute(
                select(Bar.ts, Bar.close)
                .where(Bar.symbol == symbol, Bar.timeframe == "1d", Bar.ts >= datetime.combine(earliest, datetime.min.time()))
                .order_by(Bar.ts)
            )
        ).all()
        # only completed sessions: today's bar may still be partial
        series = [(ts.date(), float(close)) for ts, close in bars if ts.date() < today and close]
        if not series:
            continue
        days = [d for d, _ in series]
        for row in rows:
            as_of = date.fromisoformat(row.as_of)
            after = [i for i, d in enumerate(days) if d > as_of]
            if len(after) < int(row.horizon):
                continue
            exit_close = series[after[int(row.horizon) - 1]][1]
            base = row.close_at_pred
            if not base:
                before = [c for d, c in series if d <= as_of]
                base = before[-1] if before else None
            if not base:
                continue
            row.realized_return = float(exit_close / base - 1.0)
            row.realized_at = utcnow()
            session.add(row)
            filled += 1
    if filled:
        await session.commit()
    return filled


def _ic_lower(ic: float, n: int, horizon: int) -> float | None:
    """Lower end of the 90% Fisher-z interval; n is deflated by the horizon because
    overlapping h-day returns are not independent."""
    n_eff = max(min(n, 10), n // max(1, int(horizon)))
    if n_eff <= 3 or not np.isfinite(ic):
        return None
    z = np.arctanh(float(np.clip(ic, -0.999, 0.999))) - IC_Z / np.sqrt(n_eff - 3)
    return float(np.tanh(z))


def live_metrics(frame: pd.DataFrame, horizon: int) -> dict[str, Any]:
    """Stats over realized predictions: columns expected_return, realized_return, q10, q90."""
    frame = frame.dropna(subset=["expected_return", "realized_return"])
    n = int(len(frame))
    if n < 5:
        return {"n": n, "rolling_ic": None, "ic_lower": None, "rolling_hit": None, "coverage": None}
    pred = frame["expected_return"].astype(float)
    actual = frame["realized_return"].astype(float)
    ic = float(pred.rank().corr(actual.rank()))
    ic = 0.0 if not np.isfinite(ic) else ic
    hit = float(np.mean(np.sign(pred.to_numpy()) == np.sign(actual.to_numpy())))
    band = frame.dropna(subset=["q10", "q90"])
    coverage = (
        float(((band["realized_return"] >= band["q10"]) & (band["realized_return"] <= band["q90"])).mean())
        if len(band)
        else None
    )
    lower = _ic_lower(ic, n, horizon)
    return {
        "n": n,
        "rolling_ic": round(ic, 4),
        "ic_lower": round(lower, 4) if lower is not None else None,
        "rolling_hit": round(hit, 4),
        "coverage": round(coverage, 4) if coverage is not None else None,
    }


async def live_stats(session: AsyncSession, horizon: int, window_days: int = LIVE_WINDOW_DAYS) -> dict[str, Any]:
    rows = (
        await session.execute(
            select(
                PredictionLog.as_of,
                PredictionLog.expected_return,
                PredictionLog.realized_return,
                PredictionLog.q10,
                PredictionLog.q90,
            ).where(PredictionLog.horizon == int(horizon), PredictionLog.realized_return.is_not(None))
        )
    ).all()
    frame = pd.DataFrame(rows, columns=["as_of", "expected_return", "realized_return", "q10", "q90"])
    if frame.empty:
        return live_metrics(frame, horizon)
    recent_days = sorted(frame["as_of"].unique())[-window_days:]
    frame = frame[frame["as_of"].isin(recent_days)]
    stats = live_metrics(frame, horizon)
    stats["window"] = {"from": recent_days[0], "to": recent_days[-1], "days": len(recent_days)}
    return stats


FeaturedLoader = Callable[[AsyncSession, str], Awaitable[pd.DataFrame]]


async def _default_featured_loader(session: AsyncSession, symbol: str) -> pd.DataFrame:
    from app.ml.predictor import _load_featured

    return await _load_featured(session, symbol)


async def feature_drift(
    session: AsyncSession,
    *,
    featured_loader: FeaturedLoader | None = None,
    max_symbols: int = 40,
    tail_rows: int = 20,
) -> dict[str, Any] | None:
    """PSI of the latest feature rows (recently predicted symbols) vs the training deciles
    stored in the active version's manifest. None when no manifest/quantiles exist."""
    from app.ml import registry, versioning

    manifest = versioning.read_manifest(registry.artifact_root()) or {}
    quantiles: dict[str, Any] = manifest.get("feature_quantiles") or {}
    if not quantiles:
        return None
    since = (_market_date() - timedelta(days=LIVE_WINDOW_DAYS)).isoformat()
    symbols = list(
        (
            await session.execute(
                select(PredictionLog.symbol).where(PredictionLog.as_of >= since).distinct().limit(max_symbols)
            )
        ).scalars()
    )
    if not symbols:
        return None
    loader = featured_loader or _default_featured_loader
    frames = []
    for symbol in symbols:
        try:
            featured = await loader(session, symbol)
        except Exception as exc:  # pragma: no cover
            log.debug("Drift features failed for %s: %s", symbol, exc)
            continue
        if featured is not None and not featured.empty:
            frames.append(featured.tail(tail_rows))
    if not frames:
        return None
    latest = pd.concat(frames, ignore_index=True)
    per_feature: dict[str, float] = {}
    for column, spec in quantiles.items():
        if column not in latest.columns:
            continue
        value = versioning.psi(
            spec.get("edges") or [],
            spec.get("expected") or [],
            pd.to_numeric(latest[column], errors="coerce").to_numpy(dtype=np.float64),
        )
        if value is not None:
            per_feature[column] = round(value, 4)
    if not per_feature:
        return None
    values = np.array(list(per_feature.values()))
    top = sorted(per_feature.items(), key=lambda kv: kv[1], reverse=True)[:5]
    return {
        "psi": round(float(values.mean()), 4),
        "psi_max": round(float(values.max()), 4),
        "share_over_0_25": round(float((values > PSI_RETRAIN).mean()), 4),
        "top": dict(top),
        "features": len(per_feature),
        "rows": int(len(latest)),
        "version": manifest.get("version"),
    }


async def monitoring_cycle(
    session: AsyncSession,
    *,
    horizons: tuple[int, ...] = HORIZONS,
    featured_loader: FeaturedLoader | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Fill realized returns, then compute live per-horizon stats and feature drift."""
    filled = await fill_realized(session, today=today)
    stats = {int(h): await live_stats(session, h) for h in horizons}
    drift = None
    try:
        drift = await feature_drift(session, featured_loader=featured_loader)
    except Exception as exc:  # pragma: no cover
        log.warning("Feature drift failed: %s", exc)
    for h, entry in stats.items():
        entry["source"] = "live" if (entry.get("n") or 0) >= MIN_LIVE_N else "insufficient"
        entry["ic_breach"] = bool(
            entry["source"] == "live" and entry.get("ic_lower") is not None and entry["ic_lower"] < 0
        )
    try:
        from app.ml import registry

        version = registry.active_version()
    except Exception:  # pragma: no cover
        version = None
    return {
        "checked_at": utcnow().isoformat(),
        "version": version,
        "filled": filled,
        "horizons": {str(h): v for h, v in stats.items()},
        "drift": drift,
        "psi": (drift or {}).get("psi"),
    }


def decide_retrain(
    checks: list[dict[str, Any]],
    *,
    last_retrain_at: datetime | None,
    now: datetime | None = None,
    consecutive: int = IC_BREACH_CHECKS,
    psi_threshold: float = PSI_RETRAIN,
    cooldown_days: float = RETRAIN_COOLDOWN_DAYS,
) -> tuple[bool, str]:
    """``checks`` are monitoring_cycle results, newest first.

    Retrain when any horizon's IC lower bound has been < 0 for ``consecutive`` checks in a
    row, or the latest PSI exceeds ``psi_threshold`` - unless a retrain started within the
    cooldown window.
    """
    now = now or utcnow()
    reasons = []
    if checks:
        psi = checks[0].get("psi")
        if psi is not None and float(psi) > psi_threshold:
            reasons.append(f"psi {float(psi):.3f} > {psi_threshold}")
    # Only checks made after the last retrain count toward a streak, so one bad spell
    # can't trigger again the moment the cooldown expires.
    def _after_retrain(check: dict[str, Any]) -> bool:
        if last_retrain_at is None:
            return True
        try:
            return datetime.fromisoformat(str(check.get("checked_at"))) > last_retrain_at
        except ValueError:
            return True

    streak = [c for c in checks[:consecutive] if _after_retrain(c)]
    if len(streak) >= consecutive:
        recent = streak
        horizons = set.intersection(*(set((c.get("horizons") or {}).keys()) for c in recent))
        for h in sorted(horizons, key=lambda v: int(v)):
            if all(bool(((c.get("horizons") or {}).get(h) or {}).get("ic_breach")) for c in recent):
                reasons.append(f"h{h} ic_lower<0 for {consecutive} checks")
    if not reasons:
        return False, "healthy"
    if last_retrain_at is not None and now - last_retrain_at < timedelta(days=cooldown_days):
        return False, "cooldown: " + "; ".join(reasons)
    return True, "; ".join(reasons)


async def recent_checks(session: AsyncSession, limit: int = IC_BREACH_CHECKS) -> list[dict[str, Any]]:
    rows = (
        await session.execute(
            select(JobRun.detail)
            .where(JobRun.job == CHECK_JOB, JobRun.status == "ok")
            .order_by(JobRun.started_at.desc(), JobRun.id.desc())
            .limit(limit)
        )
    ).scalars()
    output = []
    for detail in rows:
        try:
            output.append(json.loads(detail))
        except Exception:
            continue
    return output


async def monitoring_report(session: AsyncSession | None) -> list[dict[str, Any]]:
    """Backtest slice stats per horizon, replaced by live PredictionLog stats when enough
    predictions have realized; PSI comes from the latest monitoring check."""
    import asyncio

    horizons = await asyncio.to_thread(check_all_horizons)
    if session is None:
        return horizons
    latest = None
    try:
        checks = await recent_checks(session, limit=1)
        latest = checks[0] if checks else None
    except Exception as exc:  # pragma: no cover
        log.debug("Monitoring check lookup failed: %s", exc)
    psi = (latest or {}).get("psi")
    for entry in horizons:
        entry.setdefault("source", "backtest")
        entry["psi"] = psi
        try:
            live = await live_stats(session, int(entry["horizon"]))
        except Exception as exc:  # pragma: no cover
            log.debug("Live stats failed: %s", exc)
            continue
        entry["n"] = live.get("n") or 0
        entry["coverage"] = live.get("coverage")
        entry["ic_lower"] = live.get("ic_lower")
        if (live.get("n") or 0) >= MIN_LIVE_N:
            baseline = entry.get("baseline_ic")
            entry["rolling_ic"] = live["rolling_ic"]
            entry["rolling_hit"] = live["rolling_hit"]
            entry["source"] = "live"
            degraded = bool(
                (baseline is not None and live["rolling_ic"] < 0.5 * float(baseline))
                or (live.get("ic_lower") is not None and live["ic_lower"] < 0 and live["rolling_ic"] <= 0)
                or (psi is not None and float(psi) > PSI_RETRAIN)
            )
            entry["degraded"] = degraded
            if entry.get("status") in (None, "ok", "degraded"):
                entry["status"] = "degraded" if degraded else "ok"
    return horizons
