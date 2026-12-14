"""Simulator API - RL portfolio simulation endpoints.

POST   /api/simulator/run                   Start a background simulation (single or population)
GET    /api/simulator/runs                  List all simulation runs for the user
GET    /api/simulator/runs/{id}             Full run details incl. result_json
DELETE /api/simulator/runs/{id}             Delete a run
GET    /api/simulator/runs/{id}/stream      SSE progress stream while running
GET    /api/simulator/group/{gid}           All runs in a population group
GET    /api/simulator/group/{gid}/stream    SSE stream for the whole population group
GET    /api/simulator/models                List trained RL model versions
GET    /api/simulator/models/{ver}/report   Validation report for a version
GET    /api/simulator/watchlist-symbols     User's watchlist symbols
"""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from pathlib import Path

from datetime import date, timedelta

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.deps import get_current_user, get_current_user_sse
from app.models import SimulationRun, User, WatchlistItem
from app.utils import iso, utcnow

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/simulator", tags=["simulator"])

# In-memory live progress store - keyed by run_id.
# Written by worker threads (GIL protects simple dict ops); read by SSE coroutines.
_LIVE: dict[str, dict] = {}

_POPULATION_PROFILES = [
    {"label": "Conservative", "lambda_cost": 0.005,  "lambda_dd": 0.05},
    {"label": "Balanced",     "lambda_cost": 0.001,  "lambda_dd": 0.01},
    {"label": "Aggressive",   "lambda_cost": 0.0001, "lambda_dd": 0.001},
]

_GA_POP_SIZE = 6
_GA_GENERATIONS = 3

_GA_SEED_PARAMS = [
    {"lambda_cost": 0.005,  "lambda_dd": 0.05},
    {"lambda_cost": 0.001,  "lambda_dd": 0.01},
    {"lambda_cost": 0.0001, "lambda_dd": 0.001},
    {"lambda_cost": 0.003,  "lambda_dd": 0.03},
    {"lambda_cost": 0.0005, "lambda_dd": 0.005},
    {"lambda_cost": 0.008,  "lambda_dd": 0.08},
]


# ---------------------------------------------------------------------------
class RunRequest(BaseModel):
    start_date: str = Field(default_factory=lambda: date.today().isoformat())
    end_date: str = Field(default_factory=lambda: (date.today() + timedelta(days=30)).isoformat())
    initial_capital: float = Field(default=10_000.0, gt=0)
    allow_shorts: bool = False
    cost_bps: int = Field(default=10, ge=0, le=100)
    model_version: str | None = None
    mode: str = Field(default="auto", description="'auto', 'forecast', or 'backtest'")
    population: bool = Field(default=False, description="Run all 3 risk profiles in parallel")
    genetic_algorithm: bool = Field(default=False, description="Run genetic algorithm optimization")


class InitialPosition(BaseModel):
    symbol: str
    shares: float = 0.0
    cost_basis: float | None = None


def _result_score(run) -> tuple[str, float] | None:
    if getattr(run, "status", None) != "done":
        return None
    result = getattr(run, "result_json", None) or {}
    ga = result.get("ga") or {}
    fitness = ga.get("fitness")
    if fitness is not None:
        return ("fitness", float(fitness))
    metrics = result.get("metrics") or {}
    sharpe = metrics.get("sharpe")
    if sharpe is not None:
        return ("sharpe", float(sharpe))
    total_return = metrics.get("total_return_pct")
    if total_return is not None:
        return ("return", float(total_return))
    return None


def _winner_from_rows(rows) -> dict | None:
    scored = [(sc, r) for r in rows if (sc := _result_score(r)) is not None]
    if not scored:
        return None
    for basis in ("fitness", "sharpe", "return"):
        candidates = [(sc, r) for sc, r in scored if sc[0] == basis]
        if not candidates:
            continue
        (_, score), winner = max(candidates, key=lambda x: x[0][1])
        result = getattr(winner, "result_json", None) or {}
        ga = result.get("ga") or {}
        return {
            "runId": winner.id,
            "selectionBasis": basis,
            "score": score,
            "generation": getattr(winner, "generation", None),
            "genome": ga.get("genome"),
        }
    return None


def _clean_initial_positions(positions: list[dict], source: str, cash: float) -> dict:
    seen: dict[str, dict] = {}
    for p in positions:
        sym = str(p.get("symbol", "")).upper()
        if not sym:
            continue
        shares = round(float(p.get("shares") or 0), 4)
        cost_basis = p.get("cost_basis")
        if sym in seen:
            existing = seen[sym]
            new_shares = round(existing["shares"] + shares, 4)
            existing["shares"] = new_shares
            if cost_basis is not None:
                existing["cost_basis"] = cost_basis
        else:
            seen[sym] = {"symbol": sym, "shares": shares, "cost_basis": cost_basis}
    result_positions = list(seen.values())
    return {
        "source": source,
        "cash": float(cash),
        "positions": result_positions,
        "symbols": [p["symbol"] for p in result_positions],
    }


async def _resolve_initial_state(
    session,
    user_id: int,
    source: str,
    cash: float,
    initial_positions: list[InitialPosition] | None = None,
) -> dict:
    if initial_positions is not None:
        positions = [
            {
                "symbol": p.symbol.upper(),
                "shares": float(p.shares),
                "cost_basis": float(p.cost_basis) if p.cost_basis is not None else None,
            }
            for p in initial_positions
        ]
        return {
            "source": source,
            "cash": float(cash),
            "positions": positions,
            "symbols": [p["symbol"] for p in positions],
        }
    return {"source": source, "cash": float(cash), "positions": [], "symbols": []}


def _run_summary(run: SimulationRun) -> dict:
    result = run.result_json or {}
    metrics = result.get("metrics") or {}
    ga = result.get("ga") or {}
    partial = run.partial_json or {}
    return {
        "id": run.id,
        "status": run.status,
        "config": run.config_json,
        "progress_pct": run.progress_pct,
        "created_at": iso(run.created_at),
        "completed_at": iso(run.completed_at),
        "error": run.error,
        "group_id": run.group_id,
        "profile_label": run.profile_label,
        "label": run.profile_label,
        "generation": run.generation,
        "sharpe": metrics.get("sharpe"),
        "fitness": ga.get("fitness"),
        "result_ready": run.status == "done" and bool(result),
        "partial_equity_curve": partial.get("equity_curve", []),
        "latest_pnl_usd": partial.get("latest_pnl_usd", 0),
        "metrics_summary": {
            "total_return_pct": metrics.get("total_return_pct"),
            "sharpe": metrics.get("sharpe"),
            "max_drawdown": metrics.get("max_drawdown"),
        } if metrics else None,
    }


# ---------------------------------------------------------------------------
@router.post("/run", status_code=202)
async def start_simulation(
    payload: RunRequest,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    """Create a SimulationRun row and launch the simulation as a background task."""
    base_config = {
        "start_date": payload.start_date,
        "end_date": payload.end_date,
        "initial_capital": payload.initial_capital,
        "allow_shorts": payload.allow_shorts,
        "cost_bps": payload.cost_bps,
        "model_version": payload.model_version,
        "mode": payload.mode,
        "user_id": user.id,
    }

    if payload.genetic_algorithm:
        group_id = uuid.uuid4().hex
        gen_runs: list[tuple[str, dict]] = []
        for i, params in enumerate(_GA_SEED_PARAMS):
            label = f"Gen1·Ind{i + 1}"
            cfg = {
                **base_config,
                "lambda_cost": params["lambda_cost"],
                "lambda_dd": params["lambda_dd"],
                "profile_label": label,
                "group_id": group_id,
                "generation": 1,
                "ga_total_generations": _GA_GENERATIONS,
            }
            run = SimulationRun(
                user_id=user.id,
                status="queued",
                config_json=cfg,
                group_id=group_id,
                profile_label=label,
                generation=1,
            )
            session.add(run)
            await session.flush()
            gen_runs.append((run.id, cfg))
        await session.commit()
        asyncio.create_task(_run_ga_bg(group_id, gen_runs, base_config, user.id))
        return {"group_id": group_id, "run_ids": [r for r, _ in gen_runs], "status": "queued", "mode": "genetic_algorithm"}

    if payload.population:
        group_id = uuid.uuid4().hex
        profile_runs: list[tuple[str, dict]] = []
        for profile in _POPULATION_PROFILES:
            cfg = {
                **base_config,
                "lambda_cost": profile["lambda_cost"],
                "lambda_dd": profile["lambda_dd"],
                "profile_label": profile["label"],
                "group_id": group_id,
            }
            run = SimulationRun(
                user_id=user.id,
                status="queued",
                config_json=cfg,
                group_id=group_id,
                profile_label=profile["label"],
            )
            session.add(run)
            await session.flush()
            profile_runs.append((run.id, cfg))
        await session.commit()
        for run_id, cfg in profile_runs:
            asyncio.create_task(_run_simulation_bg(run_id, cfg))
        return {"group_id": group_id, "run_ids": [r for r, _ in profile_runs], "status": "queued"}

    config = base_config
    run = SimulationRun(user_id=user.id, status="queued", config_json=config)
    session.add(run)
    await session.commit()
    await session.refresh(run)

    run_id = run.id
    asyncio.create_task(_run_simulation_bg(run_id, config))

    return {"run_id": run_id, "status": "queued"}


async def _run_simulation_bg(run_id: str, config: dict) -> None:
    """Background coroutine that runs the simulation and updates the DB row."""
    from app.db import SessionLocal

    async with SessionLocal() as session:
        run = await session.get(SimulationRun, run_id)
        if run is None:
            return
        run.status = "running"
        await session.commit()

    try:
        result = await asyncio.to_thread(_run_simulation_sync, run_id, config)
        async with SessionLocal() as session:
            run = await session.get(SimulationRun, run_id)
            if run:
                run.status = "done"
                run.result_json = result
                run.progress_pct = 100.0
                run.completed_at = utcnow()
                await session.commit()
    except Exception as exc:
        log.exception("Simulation %s failed: %s", run_id, exc)
        async with SessionLocal() as session:
            run = await session.get(SimulationRun, run_id)
            if run:
                run.status = "error"
                run.error = str(exc)[:2000]
                run.completed_at = utcnow()
                await session.commit()


async def _run_ga_bg(
    group_id: str,
    gen1_runs: list[tuple[str, dict]],
    base_config: dict,
    user_id: int,
) -> None:
    """Orchestrate a genetic algorithm: run generations sequentially, evolve between each."""
    import random

    async def _run_generation(run_tuples: list[tuple[str, dict]]) -> list[tuple[str, float]]:
        # Sequential to avoid cross-event-loop SQLAlchemy async-engine sharing
        # (each _run_simulation_bg creates a new event loop in a thread; running in parallel
        # causes them to compete for the same aiosqlite connection pool, leading to deadlocks)
        for rid, cfg in run_tuples:
            await _run_simulation_bg(rid, cfg)
        from app.db import SessionLocal
        results: list[tuple[str, float]] = []
        async with SessionLocal() as s:
            for rid, _ in run_tuples:
                r = await s.get(SimulationRun, rid)
                sharpe = -99.0
                if r and r.result_json:
                    sharpe = r.result_json.get("metrics", {}).get("sharpe", -99.0)
                results.append((rid, sharpe))
        return results

    def _mutate(val: float, lo: float, hi: float) -> float:
        sigma = abs(val) * 0.4
        return max(lo, min(hi, val + random.gauss(0, sigma)))

    def _crossover(a: float, b: float) -> float:
        alpha = random.random()
        return a * alpha + b * (1 - alpha)

    _LIVE[f"ga_{group_id}"] = {"running": True}
    all_results = await _run_generation(gen1_runs)

    for gen in range(2, _GA_GENERATIONS + 1):
        all_results.sort(key=lambda x: x[1], reverse=True)
        survivors_count = max(2, len(all_results) // 2)
        parent_ids = [rid for rid, _ in all_results[:survivors_count]]

        from app.db import SessionLocal
        parent_configs: list[dict] = []
        async with SessionLocal() as s:
            for rid in parent_ids:
                r = await s.get(SimulationRun, rid)
                if r:
                    parent_configs.append(r.config_json)

        if not parent_configs:
            break

        new_runs: list[tuple[str, dict]] = []
        async with SessionLocal() as s:
            for i in range(_GA_POP_SIZE):
                p1 = random.choice(parent_configs)
                p2 = random.choice(parent_configs)
                lc = _mutate(_crossover(p1["lambda_cost"], p2["lambda_cost"]), 0.00005, 0.02)
                ld = _mutate(_crossover(p1["lambda_dd"], p2["lambda_dd"]), 0.0005, 0.2)
                label = f"Gen{gen}·Ind{i + 1}"
                cfg = {
                    **base_config,
                    "lambda_cost": lc,
                    "lambda_dd": ld,
                    "profile_label": label,
                    "group_id": group_id,
                    "generation": gen,
                    "ga_total_generations": _GA_GENERATIONS,
                    "user_id": user_id,
                }
                run = SimulationRun(
                    user_id=user_id,
                    status="queued",
                    config_json=cfg,
                    group_id=group_id,
                    profile_label=label,
                    generation=gen,
                )
                s.add(run)
                await s.flush()
                new_runs.append((run.id, cfg))
            await s.commit()

        all_results = await _run_generation(new_runs)

    _LIVE.pop(f"ga_{group_id}", None)


def _run_simulation_sync(run_id: str, config: dict) -> dict:
    """CPU-bound simulation; runs in a thread pool."""
    import asyncio as _asyncio
    from app.db import SessionLocal
    from app.ml.rl.simulate import run_simulation

    # We need a sync DB session to load features. Use run_until_complete in thread.
    loop = _asyncio.new_event_loop()
    try:
        result = loop.run_until_complete(_run_simulation_async(run_id, config))
    finally:
        loop.close()
    return result


async def _run_simulation_async(run_id: str, config: dict) -> dict:
    from app.db import SessionLocal
    from app.ml import registry
    from app.ml.feature_pipeline import load_feature_frame
    from app.ml.rl.data_loader import load_rl_dataset
    from app.ml.rl.simulate import run_simulation
    from app.ml.features import FEATURE_COLUMNS, EXTRA_FEATURE_COLUMNS
    from app.services.symbols import canonical
    from app.services import bars

    start = config["start_date"]
    end = config["end_date"]
    initial_capital = float(config.get("initial_capital", 10_000))
    allow_shorts = bool(config.get("allow_shorts", False))
    cost_bps = int(config.get("cost_bps", 10))
    model_version = config.get("model_version")
    user_id = config.get("user_id")
    lambda_cost = float(config.get("lambda_cost", 0.001))
    lambda_dd = float(config.get("lambda_dd", 0.01))

    # GA individuals: use small step delay so the SSE can show per-individual progress
    is_ga_run = bool(config.get("generation"))
    if is_ga_run:
        animate_delay_s = 0.04  # ~22 steps x 40ms ~= 0.9s animation per individual
    else:
        _start_d = __import__("datetime").date.fromisoformat(start)
        _end_d = __import__("datetime").date.fromisoformat(end)
        _n_estimate = max(22, int((_end_d - _start_d).days * 5 / 7))
        animate_delay_s = max(0.02, min(0.10, 5.0 / _n_estimate))

    # Resolve simulation mode: "auto" -> "forecast" if start is within 7 days of today
    raw_mode = str(config.get("mode") or "auto").lower()
    if raw_mode == "auto":
        from datetime import date as _date
        cutoff = (_date.today() - timedelta(days=7)).isoformat()
        sim_mode = "forecast" if start >= cutoff else "backtest"
    else:
        sim_mode = raw_mode if raw_mode in {"forecast", "backtest"} else "backtest"

    model_dir = await asyncio.to_thread(registry.artifact_root)
    rl_dir = model_dir / "rl"

    # Find agent checkpoint - if none exists, pass a sentinel path so the
    # MomentumAgent fallback kicks in inside run_simulation().
    if model_version:
        agent_path = rl_dir / f"agent_v{model_version}.pt"
    else:
        candidates = sorted(rl_dir.glob("agent_v*.pt")) if rl_dir.exists() else []
        agent_path = candidates[-1] if candidates else rl_dir / "agent_v0.pt"

    # Load features for watchlist symbols + SPY
    async with SessionLocal() as session:
        # Get watchlist
        rows = (await session.execute(
            select(WatchlistItem.symbol).where(WatchlistItem.user_id == user_id)
        )).scalars().all()
        symbols = [canonical(s) for s in rows] if rows else []
        if not symbols:
            raise ValueError("Watchlist is empty. Add symbols to your watchlist first.")
        if "SPY" not in symbols:
            symbols = ["SPY"] + symbols

        # GA runs use shorter lookback to cut load time (2yr is plenty for feature computation)
        feature_lookback_years = 2 if is_ga_run else 20
        frames = {}
        feature_cols = FEATURE_COLUMNS + EXTRA_FEATURE_COLUMNS
        for sym in symbols:
            try:
                frame = await load_feature_frame(session, sym, years=feature_lookback_years)
                if frame is not None and not frame.empty:
                    frames[sym] = frame
            except Exception as exc:
                log.warning("Could not load features for %s: %s", sym, exc)

    if not frames:
        raise ValueError("No feature data available for watchlist symbols.")

    feature_cols_available = [c for c in feature_cols if any(c in f.columns for f in frames.values())]
    # In forecast mode the future dates have no historical rows - load recent history instead
    # so that the SyntheticPriceEngine can seed from real data.
    if sim_mode == "forecast":
        from datetime import date as _date2
        ds_end = _date2.today().isoformat()
        ds_start = (_date2.today() - timedelta(days=90)).isoformat()
    else:
        ds_start, ds_end = start, end
    dataset = load_rl_dataset(frames, feature_cols_available, start=ds_start, end=ds_end)

    def _progress(pct: float, msg: str, **kwargs) -> None:
        partial_curve = kwargs.get("equity_curve", [])
        partial_trades = kwargs.get("trades", [])
        entry: dict = {
            "progress_pct": pct,
            "partial_equity_curve": partial_curve,
            "partial_trades": partial_trades,
        }
        if partial_curve:
            latest_val = partial_curve[-1].get("portfolio_value_usd", initial_capital)
            entry["latest_pnl_usd"] = round(latest_val - initial_capital, 2)
        _LIVE[run_id] = entry

    return run_simulation(
        dataset=dataset,
        agent_path=agent_path,
        start=start,
        end=end,
        initial_capital=initial_capital,
        allow_shorts=allow_shorts,
        cost_bps=cost_bps,
        progress_callback=_progress,
        mode=sim_mode,
        lambda_cost=lambda_cost,
        lambda_dd=lambda_dd,
        animate_delay_s=animate_delay_s,
    )


# ---------------------------------------------------------------------------
@router.get("/runs")
async def list_runs(
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    rows = (await session.execute(
        select(SimulationRun)
        .where(SimulationRun.user_id == user.id)
        .order_by(SimulationRun.created_at.desc())
        .limit(50)
    )).scalars().all()
    return {"items": [_run_summary(r) for r in rows]}


@router.get("/runs/{run_id}")
async def get_run(
    run_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    run = await session.get(SimulationRun, run_id)
    if run is None or run.user_id != user.id:
        raise HTTPException(status_code=404, detail="Simulation run not found")
    summary = _run_summary(run)
    summary["result"] = run.result_json
    return summary


@router.delete("/runs/{run_id}", status_code=204)
async def delete_run(
    run_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> None:
    run = await session.get(SimulationRun, run_id)
    if run is None or run.user_id != user.id:
        raise HTTPException(status_code=404, detail="Simulation run not found")
    await session.delete(run)
    await session.commit()


@router.get("/runs/{run_id}/stream")
async def stream_run(
    run_id: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user_sse),
) -> StreamingResponse:
    """SSE stream that pushes progress until the run completes or the client disconnects."""
    run = await session.get(SimulationRun, run_id)
    if run is None or run.user_id != user.id:
        raise HTTPException(status_code=404, detail="Simulation run not found")

    async def event_stream():
        from app.db import SessionLocal
        while True:
            if await request.is_disconnected():
                break
            async with SessionLocal() as s:
                r = await s.get(SimulationRun, run_id)
                if r is None:
                    break
                result = r.result_json or {}
                live = _LIVE.get(run_id, {})
                # When done, serve full equity curve; otherwise serve live partial from memory
                if r.status == "done":
                    equity_curve = result.get("equity_curve", [])
                    partial_trades_data = result.get("trades", [])
                    latest_pnl = result.get("metrics", {}).get("total_return_usd", 0)
                    agent_type = result.get("agent_type", "rule_based")
                    progress_pct = 100.0
                    _LIVE.pop(run_id, None)
                else:
                    equity_curve = live.get("partial_equity_curve", [])
                    partial_trades_data = live.get("partial_trades", [])
                    latest_pnl = live.get("latest_pnl_usd", 0)
                    progress_pct = live.get("progress_pct", r.progress_pct or 0)
                    agent_type = None
                data = json.dumps({
                    "status": r.status,
                    "progress_pct": progress_pct,
                    "error": r.error,
                    "partial_equity_curve": equity_curve,
                    "partial_trades": partial_trades_data,
                    "latest_pnl_usd": latest_pnl,
                    "agent_type": agent_type,
                })
                yield f"data: {data}\n\n"
                if r.status in ("done", "error"):
                    break
            await asyncio.sleep(0.3)

    return StreamingResponse(event_stream(), media_type="text/event-stream")


# ---------------------------------------------------------------------------
@router.get("/group/{group_id}")
async def get_group(
    group_id: str,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    """Return all simulation runs for a population group."""
    rows = (await session.execute(
        select(SimulationRun)
        .where(SimulationRun.group_id == group_id, SimulationRun.user_id == user.id)
        .order_by(SimulationRun.created_at)
    )).scalars().all()
    if not rows:
        raise HTTPException(status_code=404, detail="Group not found")

    summaries = []
    for r in rows:
        s = _run_summary(r)
        s["result"] = r.result_json
        summaries.append(s)

    best = None
    for r in rows:
        if r.result_json and r.status == "done":
            sharpe = (r.result_json.get("metrics") or {}).get("sharpe", 0)
            if best is None or sharpe > best["sharpe"]:
                best = {"label": r.profile_label, "sharpe": sharpe}

    all_done = all(r.status in ("done", "error") for r in rows)
    winner = _winner_from_rows([r for r in rows if r.status == "done"])

    return {"runs": summaries, "best_sharpe": best, "winner": winner, "all_done": all_done}


@router.get("/group/{group_id}/stream")
async def stream_group(
    group_id: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user_sse),
) -> StreamingResponse:
    """SSE stream merging progress for all runs in a population group."""
    rows = (await session.execute(
        select(SimulationRun)
        .where(SimulationRun.group_id == group_id, SimulationRun.user_id == user.id)
    )).scalars().all()
    if not rows:
        raise HTTPException(status_code=404, detail="Group not found")

    async def group_event_stream():
        from app.db import SessionLocal
        while True:
            if await request.is_disconnected():
                break
            async with SessionLocal() as s:
                # Re-fetch each iteration so GA-added generations appear in the stream
                current_rows = (await s.execute(
                    select(SimulationRun)
                    .where(SimulationRun.group_id == group_id, SimulationRun.user_id == user.id)
                    .order_by(SimulationRun.created_at)
                )).scalars().all()

                run_summaries = []
                all_done = bool(current_rows)
                best_sharpe = None

                for r in current_rows:
                    if r.status not in ("done", "error"):
                        all_done = False
                    partial = r.partial_json or {}
                    result = r.result_json or {}
                    live = _LIVE.get(r.id, {})
                    if r.status == "done":
                        equity_curve = result.get("equity_curve", [])
                        latest_pnl = result.get("metrics", {}).get("total_return_usd", 0)
                        sharpe = result.get("metrics", {}).get("sharpe", 0)
                        if best_sharpe is None or sharpe > best_sharpe.get("sharpe", -99):
                            best_sharpe = {"label": r.profile_label, "sharpe": sharpe}
                    else:
                        equity_curve = live.get("partial_equity_curve", partial.get("equity_curve", []))
                        latest_pnl = live.get("latest_pnl_usd", partial.get("latest_pnl_usd", 0))
                        sharpe = None
                    run_summaries.append({
                        "id": r.id,
                        "label": r.profile_label,
                        "status": r.status,
                        "progress_pct": live.get("progress_pct", r.progress_pct or 0) if r.status != "done" else 100.0,
                        "partial_equity_curve": equity_curve,
                        "latest_pnl_usd": latest_pnl,
                        "sharpe": sharpe,
                        "error": r.error,
                        "generation": r.generation,
                    })
                # Keep stream alive while GA is still spawning new generations
                if all_done and _LIVE.get(f"ga_{group_id}"):
                    all_done = False

                ga_active = bool(_LIVE.get(f"ga_{group_id}"))
                data = json.dumps({"runs": run_summaries, "best_sharpe": best_sharpe, "ga_active": ga_active})
                yield f"data: {data}\n\n"
                if all_done:
                    break
            await asyncio.sleep(0.3)

    return StreamingResponse(group_event_stream(), media_type="text/event-stream")


# ---------------------------------------------------------------------------
@router.get("/models")
async def list_models(user: User = Depends(get_current_user)) -> dict:
    """List trained RL agent versions."""
    from app.ml import registry
    model_dir = await asyncio.to_thread(registry.artifact_root)
    rl_dir = model_dir / "rl"
    items = []
    if rl_dir.exists():
        for report_path in sorted(rl_dir.glob("validation_v*.json")):
            try:
                report = json.loads(report_path.read_text())
                items.append({
                    "version": report.get("version"),
                    "allow_shorts": report.get("allow_shorts"),
                    "initial_capital": report.get("initial_capital"),
                    "symbols": report.get("symbols", []),
                    "fold_results": report.get("fold_results", []),
                    "test_metrics": report.get("test_metrics", {}),
                    "checkpoint": report.get("checkpoint"),
                })
            except Exception:
                continue
    return {"items": items}


@router.get("/models/{version}/report")
async def model_report(
    version: str,
    user: User = Depends(get_current_user),
) -> dict:
    """Full validation report for a specific model version."""
    from app.ml import registry
    model_dir = await asyncio.to_thread(registry.artifact_root)
    report_path = model_dir / "rl" / f"validation_v{version}.json"
    if not report_path.exists():
        raise HTTPException(status_code=404, detail=f"No validation report for version {version}")
    return json.loads(report_path.read_text())


@router.get("/watchlist-symbols")
async def watchlist_symbols(
    session: AsyncSession = Depends(get_session),
    user: User = Depends(get_current_user),
) -> dict:
    """Return symbols in the authenticated user's watchlist."""
    rows = (await session.execute(
        select(WatchlistItem.symbol)
        .where(WatchlistItem.user_id == user.id)
        .order_by(WatchlistItem.sort_order, WatchlistItem.symbol)
    )).scalars().all()
    return {"symbols": list(rows)}
