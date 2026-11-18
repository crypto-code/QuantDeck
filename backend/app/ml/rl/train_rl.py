"""Walk-forward RL training for the SAC+LSTM portfolio agent.

Training schedule:
  Fold 1 : train 2006–2015  val 2015–2017
  Fold 2 : train 2006–2018  val 2018–2020
  Final  : train 2006–2020  val 2020–2022
  Test   : held-out 2022–2026 (never trained on)

Saves agent checkpoint to model_dir/rl/agent_vN.pt and validation report
to model_dir/rl/validation_vN.json.

Called by the ML worker when it receives a job of kind="rl_train".
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pandas as pd

from app.ml.rl.agent import SACAgent
from app.ml.rl.environment import TradingEnv
from app.ml.rl.data_loader import RLDataset

log = logging.getLogger(__name__)

FOLDS = [
    {"train_start": "2006-01-01", "train_end": "2015-12-31", "val_start": "2016-01-01", "val_end": "2017-12-31"},
    {"train_start": "2006-01-01", "train_end": "2018-12-31", "val_start": "2019-01-01", "val_end": "2020-12-31"},
    {"train_start": "2006-01-01", "train_end": "2020-12-31", "val_start": "2021-01-01", "val_end": "2021-12-31"},
]
TEST_START = "2022-01-01"
TEST_END = "2026-12-31"

DEFAULT_TRAIN_STEPS = 50_000
DEFAULT_EVAL_EPISODES = 1


def _run_episode(env: TradingEnv, agent: SACAgent, train: bool) -> dict[str, float]:
    obs, _ = env.reset()
    agent.reset_history()
    done = False
    total_reward = 0.0
    portfolio_values = [env.initial_capital]
    n_steps = 0

    while not done:
        action = agent.select_action(obs, deterministic=not train)
        next_obs, reward, done, truncated, info = env.step(action)
        if train:
            agent.push(obs, action, reward, next_obs, done)
            agent.update()
        total_reward += reward
        portfolio_values.append(info["portfolio_value_usd"])
        obs = next_obs
        n_steps += 1

    values = np.array(portfolio_values)
    final_value = values[-1]
    total_return = (final_value - env.initial_capital) / env.initial_capital
    n_days = len(values)

    # Sharpe ratio (annualized)
    daily_ret = np.diff(values) / np.maximum(values[:-1], 1.0)
    if daily_ret.std() > 0:
        sharpe = float((daily_ret.mean() / daily_ret.std()) * np.sqrt(252))
    else:
        sharpe = 0.0

    # Max drawdown
    peak = np.maximum.accumulate(values)
    dd = (peak - values) / np.maximum(peak, 1.0)
    max_dd = float(dd.max())

    # Annualized return
    years = n_days / 252.0
    if years > 0 and total_return > -1:
        ann_return = float((1 + total_return) ** (1 / years) - 1)
    else:
        ann_return = total_return

    return {
        "total_return": float(total_return),
        "annualized_return": ann_return,
        "sharpe": sharpe,
        "max_drawdown": max_dd,
        "final_value_usd": float(final_value),
        "n_days": n_days,
        "total_reward": float(total_reward),
    }


def _spy_buy_hold(dataset: RLDataset, start: str, end: str, initial_capital: float) -> dict[str, float]:
    """SPY buy-and-hold benchmark for a given period."""
    spy_data = dataset.data.get("SPY")
    if spy_data is None:
        return {"total_return": 0.0, "sharpe": 0.0, "max_drawdown": 0.0}
    dates = [d for d in spy_data.dates if start <= d <= end]
    if len(dates) < 2:
        return {"total_return": 0.0, "sharpe": 0.0, "max_drawdown": 0.0}
    idx_start = spy_data.dates.index(dates[0])
    idx_end = spy_data.dates.index(dates[-1])
    prices = spy_data.closes[idx_start: idx_end + 1]
    values = initial_capital * prices / prices[0]
    total_return = float((values[-1] - initial_capital) / initial_capital)
    daily_ret = np.diff(values) / np.maximum(values[:-1], 1.0)
    sharpe = float((daily_ret.mean() / daily_ret.std()) * np.sqrt(252)) if daily_ret.std() > 0 else 0.0
    peak = np.maximum.accumulate(values)
    max_dd = float(((peak - values) / np.maximum(peak, 1.0)).max())
    return {"total_return": total_return, "sharpe": sharpe, "max_drawdown": max_dd}


def train_rl(
    dataset: RLDataset,
    model_dir: Path,
    allow_shorts: bool = False,
    cost_bps: int = 10,
    initial_capital: float = 10_000.0,
    train_steps: int = DEFAULT_TRAIN_STEPS,
    device: str = "cpu",
    progress_callback: Callable[[float, str], None] | None = None,
    version: int = 1,
) -> dict[str, Any]:
    """Full walk-forward training. Returns validation report dict."""
    model_dir = Path(model_dir) / "rl"
    model_dir.mkdir(parents=True, exist_ok=True)

    fold_results = []
    total_folds = len(FOLDS)

    for fi, fold in enumerate(FOLDS):
        fold_label = f"Fold {fi+1}/{total_folds}: train {fold['train_start']}–{fold['train_end']}"
        log.info(fold_label)
        if progress_callback:
            progress_callback(fi / (total_folds + 1) * 80, fold_label)

        try:
            env = TradingEnv(
                dataset,
                start=fold["train_start"],
                end=fold["train_end"],
                initial_capital=initial_capital,
                allow_shorts=allow_shorts,
                cost_bps=cost_bps,
            )
        except ValueError as exc:
            log.warning("Skipping %s: %s", fold_label, exc)
            continue

        agent = SACAgent(
            obs_dim=env.obs_dim,
            action_dim=env.action_dim,
            allow_shorts=allow_shorts,
            device=device,
        )

        # Training: run episodes until train_steps total env steps collected
        steps_done = 0
        ep = 0
        while steps_done < train_steps:
            metrics = _run_episode(env, agent, train=True)
            steps_done += metrics["n_days"]
            ep += 1
            if ep % 10 == 0:
                log.debug("Fold %d ep %d steps %d reward %.3f", fi + 1, ep, steps_done, metrics["total_reward"])

        # Validate
        try:
            val_env = TradingEnv(
                dataset,
                start=fold["val_start"],
                end=fold["val_end"],
                initial_capital=initial_capital,
                allow_shorts=allow_shorts,
                cost_bps=cost_bps,
            )
            val_metrics = _run_episode(val_env, agent, train=False)
            spy = _spy_buy_hold(dataset, fold["val_start"], fold["val_end"], initial_capital)
            fold_results.append({
                "period": f"{fold['val_start']}–{fold['val_end']}",
                **val_metrics,
                "vs_spy_return": val_metrics["total_return"] - spy["total_return"],
                "spy_sharpe": spy["sharpe"],
            })
            log.info(
                "Fold %d val sharpe=%.2f total_return=%.2f vs_spy=%.2f",
                fi + 1,
                val_metrics["sharpe"],
                val_metrics["total_return"],
                val_metrics["total_return"] - spy["total_return"],
            )
        except ValueError as exc:
            log.warning("Validation failed for fold %d: %s", fi + 1, exc)

    # Final training on full period
    log.info("Final training on 2006–2020")
    if progress_callback:
        progress_callback(80.0, "Final training 2006–2020")

    final_agent: SACAgent | None = None
    try:
        final_env = TradingEnv(
            dataset,
            start=FOLDS[-1]["train_start"],
            end=FOLDS[-1]["train_end"],
            initial_capital=initial_capital,
            allow_shorts=allow_shorts,
            cost_bps=cost_bps,
        )
        final_agent = SACAgent(
            obs_dim=final_env.obs_dim,
            action_dim=final_env.action_dim,
            allow_shorts=allow_shorts,
            device=device,
        )
        steps_done = 0
        while steps_done < train_steps:
            m = _run_episode(final_env, final_agent, train=True)
            steps_done += m["n_days"]
    except ValueError as exc:
        log.error("Final training failed: %s", exc)

    # Test on held-out 2022–2026
    test_metrics: dict[str, float] = {}
    if final_agent is not None:
        if progress_callback:
            progress_callback(92.0, "Evaluating on held-out test 2022–2026")
        try:
            test_env = TradingEnv(
                dataset,
                start=TEST_START,
                end=TEST_END,
                initial_capital=initial_capital,
                allow_shorts=allow_shorts,
                cost_bps=cost_bps,
            )
            test_metrics = _run_episode(test_env, final_agent, train=False)
            spy_test = _spy_buy_hold(dataset, TEST_START, TEST_END, initial_capital)
            test_metrics["vs_spy_return"] = test_metrics["total_return"] - spy_test["total_return"]
            log.info(
                "Test sharpe=%.2f total_return=%.2f vs_spy=%.2f",
                test_metrics["sharpe"],
                test_metrics["total_return"],
                test_metrics.get("vs_spy_return", 0),
            )
        except ValueError as exc:
            log.warning("Test evaluation failed: %s", exc)

    # Save checkpoint
    checkpoint_path = model_dir / f"agent_v{version}.pt"
    if final_agent is not None:
        final_agent.save(checkpoint_path)

    report: dict[str, Any] = {
        "version": version,
        "allow_shorts": allow_shorts,
        "initial_capital": initial_capital,
        "cost_bps": cost_bps,
        "train_steps": train_steps,
        "symbols": dataset.symbols,
        "fold_results": fold_results,
        "test_metrics": test_metrics,
        "checkpoint": str(checkpoint_path) if final_agent else None,
    }
    report_path = model_dir / f"validation_v{version}.json"
    report_path.write_text(json.dumps(report, indent=2))
    log.info("Validation report saved to %s", report_path)

    if progress_callback:
        progress_callback(100.0, "Training complete")

    return report
