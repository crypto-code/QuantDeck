import asyncio

from app.routers.simulator import (
    InitialPosition,
    _clean_initial_positions,
    _resolve_initial_state,
    _result_score,
    _run_summary,
    _winner_from_rows,
)


class FakeRun:
    def __init__(
        self,
        run_id: str,
        status: str = "done",
        result_json: dict | None = None,
        profile_label: str | None = None,
        generation: int | None = None,
    ) -> None:
        self.id = run_id
        self.status = status
        self.result_json = result_json
        self.config_json = {"start_date": "2026-01-01"}
        self.progress_pct = 100 if status == "done" else 50
        self.created_at = None
        self.completed_at = None
        self.error = None
        self.group_id = "group-1"
        self.profile_label = profile_label
        self.generation = generation
        self.partial_json = None


def _result(sharpe: float, total_return: float, fitness: float | None = None, genome: dict | None = None) -> dict:
    payload = {
        "metrics": {"sharpe": sharpe, "total_return_pct": total_return, "max_drawdown": -0.1, "n_trades": 4},
        "equity_curve": [],
    }
    if fitness is not None:
        payload["ga"] = {"fitness": fitness, "genome": genome or {"top_k": 3}}
    return payload


def test_result_score_prefers_fitness_then_sharpe_then_return():
    assert _result_score(FakeRun("r1", result_json=_result(1.2, 5.0, fitness=2.5))) == ("fitness", 2.5)
    assert _result_score(FakeRun("r2", result_json=_result(1.2, 5.0))) == ("sharpe", 1.2)
    assert _result_score(FakeRun("r3", result_json={"metrics": {"total_return_pct": 7.5}})) == ("return", 7.5)
    assert _result_score(FakeRun("r4", status="running", result_json=_result(1.2, 5.0))) is None


def test_winner_from_rows_uses_ga_fitness():
    rows = [
        FakeRun("sharpe", result_json=_result(9.9, 30.0), profile_label="High Sharpe"),
        FakeRun("ga", result_json=_result(0.4, 4.0, fitness=1.8, genome={"top_k": 5}), profile_label="Gen2·Ind3", generation=2),
        FakeRun("ga-low", result_json=_result(0.9, 6.0, fitness=1.1), profile_label="Gen2·Ind4", generation=2),
    ]

    winner = _winner_from_rows(rows)

    assert winner is not None
    assert winner["runId"] == "ga"
    assert winner["selectionBasis"] == "fitness"
    assert winner["score"] == 1.8
    assert winner["generation"] == 2
    assert winner["genome"] == {"top_k": 5}


def test_winner_from_rows_falls_back_to_sharpe():
    rows = [
        FakeRun("a", result_json=_result(0.5, 12.0), profile_label="A"),
        FakeRun("b", result_json=_result(1.7, 3.0), profile_label="B"),
    ]

    winner = _winner_from_rows(rows)

    assert winner is not None
    assert winner["runId"] == "b"
    assert winner["selectionBasis"] == "sharpe"
    assert winner["score"] == 1.7


def test_run_summary_exposes_result_metadata():
    run = FakeRun("r1", result_json=_result(1.25, 8.0, fitness=3.0), profile_label="Gen1·Ind1", generation=1)

    summary = _run_summary(run)

    assert summary["label"] == "Gen1·Ind1"
    assert summary["sharpe"] == 1.25
    assert summary["fitness"] == 3.0
    assert summary["result_ready"] is True


def test_clean_initial_positions_rounds_shares_and_dedupes_symbols():
    state = _clean_initial_positions([
        {"symbol": "aapl", "shares": 2.4, "cost_basis": 100.0},
        {"symbol": "AAPL", "shares": 3.6, "cost_basis": 120.0},
        {"symbol": "MSFT", "shares": 0.0, "cost_basis": None},
    ], "portfolio", 5000.0)

    assert state["source"] == "portfolio"
    assert state["cash"] == 5000.0
    assert state["positions"][0] == {"symbol": "AAPL", "shares": 6.0, "cost_basis": 120.0}
    assert state["positions"][1]["shares"] == 0.0
    assert state["symbols"] == ["AAPL", "MSFT"]


def test_resolve_initial_state_uses_overrides():
    state = asyncio.run(_resolve_initial_state(
        None,
        9,
        "watchlist",
        2500.0,
        [
            InitialPosition(symbol="NVDA", shares=4, cost_basis=120.0),
            InitialPosition(symbol="AAPL", shares=0, cost_basis=None),
        ],
    ))

    assert state["source"] == "watchlist"
    assert state["cash"] == 2500.0
    assert [position["symbol"] for position in state["positions"]] == ["NVDA", "AAPL"]
