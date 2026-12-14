from __future__ import annotations

import copy
import math
import random
from typing import Any

import numpy as np

GENOME_BOUNDS: dict[str, tuple[float, float]] = {
    "horizon_h1": (0.0, 2.0),
    "horizon_h5": (0.0, 2.0),
    "horizon_h10": (0.0, 2.0),
    "buy_threshold_bps": (0.0, 100.0),
    "sell_threshold_bps": (0.0, 100.0),
    "top_k": (1, 12),
    "max_position": (0.05, 1.0),
    "cash_floor": (0.0, 0.5),
    "rebalance_band": (0.0, 0.3),
    "stop_loss": (0.0, 0.4),
    "take_profit": (0.0, 0.6),
    "trailing_stop": (0.0, 0.4),
    "cooldown_days": (0, 20),
    "max_gross_leverage": (1.0, 2.0),
    "fine_tune_steps": (0, 2000),
    "fine_tune_lr": (1e-5, 3e-3),
    "kl_coeff": (0.0, 1.0),
}

CATEGORICAL_GENES: dict[str, list[Any]] = {
    "signal_mode": ["rank", "absolute", "consensus"],
    "weighting": ["equal", "score", "inverse_vol"],
    "allow_shorts": [False, True],
    "action_mode": ["target_weights", "orders"],
}

DEFAULT_GENOME: dict[str, Any] = {
    "signal_mode": "rank",
    "weighting": "equal",
    "allow_shorts": False,
    "action_mode": "target_weights",
    "horizon_h1": 1.0,
    "horizon_h5": 0.5,
    "horizon_h10": 0.25,
    "buy_threshold_bps": 10.0,
    "sell_threshold_bps": 10.0,
    "top_k": 5,
    "max_position": 0.25,
    "cash_floor": 0.05,
    "rebalance_band": 0.02,
    "stop_loss": 0.0,
    "take_profit": 0.0,
    "trailing_stop": 0.0,
    "cooldown_days": 0,
    "max_gross_leverage": 1.0,
    "fine_tune_steps": 0,
    "fine_tune_lr": 3e-4,
    "kl_coeff": 0.1,
}

INT_GENES = {"top_k", "cooldown_days", "fine_tune_steps"}


def clamp_genome(genome: dict[str, Any]) -> dict[str, Any]:
    result = copy.deepcopy(DEFAULT_GENOME)
    result.update(genome)
    for key, (low, high) in GENOME_BOUNDS.items():
        value = result.get(key, DEFAULT_GENOME[key])
        try:
            numeric = float(value)
        except (TypeError, ValueError):
            numeric = float(DEFAULT_GENOME[key])
        numeric = max(float(low), min(float(high), numeric))
        result[key] = int(round(numeric)) if key in INT_GENES else numeric
    for key, choices in CATEGORICAL_GENES.items():
        if result.get(key) not in choices:
            result[key] = DEFAULT_GENOME[key]
    if result["max_gross_leverage"] < 1.0:
        result["max_gross_leverage"] = 1.0
    if not result["allow_shorts"]:
        result["max_gross_leverage"] = 1.0
    return result


def seed_genomes() -> list[dict[str, Any]]:
    seeds: list[dict[str, Any]] = []
    presets = [
        {
            "signal_mode": "rank",
            "weighting": "equal",
            "horizon_h1": 1.5,
            "horizon_h5": 0.5,
            "horizon_h10": 0.0,
            "top_k": 5,
            "max_position": 0.2,
            "buy_threshold_bps": 5.0,
        },
        {
            "signal_mode": "absolute",
            "weighting": "score",
            "horizon_h1": 0.0,
            "horizon_h5": 1.5,
            "horizon_h10": 1.0,
            "top_k": 3,
            "max_position": 0.3,
            "buy_threshold_bps": 25.0,
            "sell_threshold_bps": 25.0,
        },
        {
            "signal_mode": "rank",
            "weighting": "inverse_vol",
            "horizon_h1": 0.0,
            "horizon_h5": 1.0,
            "horizon_h10": 2.0,
            "top_k": 8,
            "max_position": 0.12,
            "rebalance_band": 0.05,
        },
        {
            "signal_mode": "consensus",
            "weighting": "equal",
            "horizon_h1": 1.0,
            "horizon_h5": 1.0,
            "horizon_h10": 1.0,
            "top_k": 2,
            "cash_floor": 0.3,
            "max_position": 0.35,
        },
        {
            "signal_mode": "rank",
            "weighting": "score",
            "allow_shorts": True,
            "max_gross_leverage": 1.5,
            "top_k": 6,
            "sell_threshold_bps": 20.0,
            "stop_loss": 0.1,
        },
        {
            "signal_mode": "absolute",
            "weighting": "equal",
            "cash_floor": 0.25,
            "top_k": 1,
            "max_position": 0.5,
            "cooldown_days": 5,
        },
        {
            "signal_mode": "rank",
            "weighting": "score",
            "horizon_h1": 2.0,
            "horizon_h5": 0.0,
            "horizon_h10": 0.0,
            "buy_threshold_bps": 2.0,
            "sell_threshold_bps": 2.0,
            "top_k": 10,
        },
        {
            "signal_mode": "consensus",
            "weighting": "inverse_vol",
            "allow_shorts": True,
            "max_gross_leverage": 1.8,
            "take_profit": 0.15,
            "trailing_stop": 0.08,
            "top_k": 4,
        },
    ]
    for preset in presets:
        seeds.append(clamp_genome({**DEFAULT_GENOME, **preset}))
    return seeds


def random_genome(rng: random.Random | None = None) -> dict[str, Any]:
    rng = rng or random
    genome = copy.deepcopy(DEFAULT_GENOME)
    for key, (low, high) in GENOME_BOUNDS.items():
        value = rng.uniform(float(low), float(high))
        genome[key] = int(round(value)) if key in INT_GENES else value
    for key, choices in CATEGORICAL_GENES.items():
        genome[key] = rng.choice(choices)
    return clamp_genome(genome)


def mutate_genome(genome: dict[str, Any], rng: random.Random, rate: float = 0.25) -> dict[str, Any]:
    child = copy.deepcopy(genome)
    for key, (low, high) in GENOME_BOUNDS.items():
        if rng.random() > rate:
            continue
        span = float(high) - float(low)
        value = float(child[key]) + rng.gauss(0.0, span * 0.15)
        child[key] = int(round(value)) if key in INT_GENES else value
    for key, choices in CATEGORICAL_GENES.items():
        if rng.random() < rate:
            child[key] = rng.choice(choices)
    return clamp_genome(child)


def crossover_genomes(
    left: dict[str, Any],
    right: dict[str, Any],
    rng: random.Random,
) -> dict[str, Any]:
    child: dict[str, Any] = {}
    for key in DEFAULT_GENOME:
        if key in GENOME_BOUNDS:
            low, high = GENOME_BOUNDS[key]
            alpha = rng.random()
            value = float(left[key]) * alpha + float(right[key]) * (1.0 - alpha)
            if key in INT_GENES:
                value = int(round(value))
            child[key] = max(float(low), min(float(high), value))
        else:
            child[key] = left[key] if rng.random() < 0.5 else right[key]
    return clamp_genome(child)


def objective_vector(result: dict[str, Any]) -> np.ndarray:
    metrics = result.get("metrics") or {}
    benchmark = result.get("benchmark") or {}
    ga = result.get("ga") or {}

    def as_float(value: Any, default: float) -> float:
        try:
            out = float(value)
            return out if math.isfinite(out) else default
        except (TypeError, ValueError):
            return default

    sharpe = as_float(metrics.get("sharpe"), -99.0)
    total_return = as_float(metrics.get("total_return_pct"), -99.0) / 100.0
    bench_return = as_float(benchmark.get("total_return_pct"), 0.0) / 100.0
    excess = total_return - bench_return
    drawdown = max(0.0, as_float(metrics.get("max_drawdown"), 1.0))
    turnover = max(0.0, as_float(metrics.get("turnover", ga.get("turnover", 0.0)), 0.0))
    robustness = as_float(ga.get("robustness", 0.0), 0.0)
    return np.array([sharpe, total_return, excess, -drawdown, -turnover, robustness], dtype=float)


def scalar_fitness(result: dict[str, Any]) -> float:
    objectives = objective_vector(result)
    sharpe, total_return, excess, neg_dd, neg_turnover, robustness = objectives
    score = 0.35 * sharpe + 0.25 * total_return + 0.25 * excess + 0.15 * neg_dd + 0.05 * neg_turnover
    score += 0.5 * robustness
    if total_return <= 0:
        score -= 1.0
    if sharpe <= 0:
        score -= 1.0
    return float(score)


def dominates(left: np.ndarray, right: np.ndarray) -> bool:
    return bool(np.all(left >= right) and np.any(left > right))


def nondominated_sort(objectives: list[np.ndarray]) -> tuple[list[list[int]], list[int]]:
    n = len(objectives)
    if n == 0:
        return [], []
    fronts: list[list[int]] = []
    ranks = [0] * n
    remaining = set(range(n))
    rank = 0
    while remaining:
        current = [
            i for i in sorted(remaining)
            if not any(dominates(objectives[j], objectives[i]) for j in remaining if j != i)
        ]
        if not current:
            current = sorted(remaining)
        fronts.append(current)
        for i in current:
            ranks[i] = rank
        remaining.difference_update(current)
        rank += 1
    return fronts, ranks


def crowding_distance(objectives: list[np.ndarray], front: list[int]) -> dict[int, float]:
    distances = {idx: 0.0 for idx in front}
    if len(front) <= 2:
        for idx in front:
            distances[idx] = float("inf")
        return distances
    matrix = np.stack([objectives[i] for i in front])
    for col in range(matrix.shape[1]):
        values = matrix[:, col]
        span = float(values.max() - values.min())
        if span <= 0:
            continue
        order = np.argsort(values)
        distances[front[int(order[0])]] = float("inf")
        distances[front[int(order[-1])]] = float("inf")
        for pos in range(1, len(order) - 1):
            current = front[int(order[pos])]
            distances[current] += float(values[order[pos + 1]] - values[order[pos - 1]]) / span
    return distances


def tournament_select(
    candidates: list[int],
    ranks: list[int],
    crowding: dict[int, float],
    rng: random.Random,
    size: int = 3,
) -> int:
    sampled = rng.sample(candidates, min(size, len(candidates)))
    return min(sampled, key=lambda idx: (ranks[idx], -crowding.get(idx, 0.0)))
