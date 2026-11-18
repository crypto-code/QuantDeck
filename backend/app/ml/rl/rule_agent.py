"""MomentumAgent — rule-based fallback for when no SAC agent is trained.

Implements the same interface as SACAgent (select_action / reset_history) so it
can be used in simulate.py without other structural changes.

Strategy: extract the first feature value from each ticker's obs block as a
momentum proxy (typically a normalised return). Rank tickers by this signal,
allocate equal weight to the top-K with positive signal; fall back to equal
weight across all tickers otherwise.
"""
from __future__ import annotations

import numpy as np

TOP_K = 5          # maximum tickers to hold simultaneously
CASH_FLOOR = 0.05  # always keep 5% cash


class MomentumAgent:
    """Pure-Python momentum agent. No neural network, no model files required.

    Parameters
    ----------
    n_tickers : int
        Number of ticker symbols in the universe.
    feature_dim : int
        Number of features per ticker in the flat observation vector.
    action_dim : int | None
        Action dimension = n_tickers + 1 (last slot is cash). Inferred if None.
    """

    def __init__(
        self,
        n_tickers: int,
        feature_dim: int,
        action_dim: int | None = None,
        **_: object,
    ) -> None:
        self.n = n_tickers
        self.feature_dim = feature_dim
        self.action_dim = action_dim if action_dim is not None else n_tickers + 1

    def reset_history(self) -> None:
        pass  # stateless; no LSTM history to clear

    def select_action(self, obs: np.ndarray, deterministic: bool = False) -> np.ndarray:
        """Return a portfolio allocation summing to 1.

        Uses the first feature value from each ticker's obs block as a momentum
        proxy.  Allocates equal weight to the top-K tickers with positive signal;
        falls back to equal-weight across all tickers when no signal is positive.
        """
        # Extract first feature per ticker as a momentum signal
        signals = np.zeros(self.n, dtype=np.float32)
        for i in range(self.n):
            start = i * self.feature_dim
            if start < len(obs):
                signals[i] = float(obs[start])

        # Rank by signal; take top-k with positive value
        ranked = np.argsort(signals)[::-1]
        top_k = [int(idx) for idx in ranked[:TOP_K] if signals[idx] > 0]

        action = np.zeros(self.action_dim, dtype=np.float32)

        if top_k:
            ticker_weight = (1.0 - CASH_FLOOR) / len(top_k)
            for idx in top_k:
                action[idx] = ticker_weight
            action[-1] = CASH_FLOOR
        else:
            # Fallback: equal weight across all tickers, small cash buffer
            ticker_weight = (1.0 - CASH_FLOOR) / max(1, self.n)
            action[: self.n] = ticker_weight
            action[-1] = CASH_FLOOR

        # Normalise to exact sum = 1
        total = action.sum()
        if total > 0:
            action = action / total
        else:
            action[-1] = 1.0

        return action
