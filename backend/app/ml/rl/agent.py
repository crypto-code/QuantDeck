"""SAC + LSTM agent for portfolio allocation.

Soft Actor-Critic with a shared LSTM encoder (2 layers, 256 hidden) across
actor and twin critics. Temperature α is auto-tuned to target entropy.

Replay buffer stores (obs, action, reward, next_obs, done) with obs being a
single-step observation (not a sequence); the LSTM processes a rolling window
of recent obs during update batches.
"""
from __future__ import annotations

import logging
import math
import random
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

log = logging.getLogger(__name__)

LSTM_HIDDEN = 256
LSTM_LAYERS = 2
MLP_HIDDEN = 128
SEQ_LEN = 20          # observation sequence length fed to LSTM
LOG_STD_MIN = -5
LOG_STD_MAX = 2
TAU = 0.005           # soft target update rate


# ---------------------------------------------------------------------------
class LSTMEncoder(nn.Module):
    def __init__(self, obs_dim: int) -> None:
        super().__init__()
        self.lstm = nn.LSTM(obs_dim, LSTM_HIDDEN, num_layers=LSTM_LAYERS, batch_first=True)

    def forward(self, seq: torch.Tensor) -> torch.Tensor:
        # seq: (B, T, obs_dim)
        _, (h, _) = self.lstm(seq)
        return h[-1]  # (B, LSTM_HIDDEN) - last layer hidden state


class Actor(nn.Module):
    def __init__(self, obs_dim: int, action_dim: int, allow_shorts: bool) -> None:
        super().__init__()
        self.encoder = LSTMEncoder(obs_dim)
        self.net = nn.Sequential(
            nn.Linear(LSTM_HIDDEN, MLP_HIDDEN),
            nn.ReLU(),
        )
        self.mu_head = nn.Linear(MLP_HIDDEN, action_dim)
        self.log_std_head = nn.Linear(MLP_HIDDEN, action_dim)
        self.allow_shorts = allow_shorts
        self.action_dim = action_dim

    def forward(self, seq: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        h = self.encoder(seq)
        x = self.net(h)
        mu = self.mu_head(x)
        log_std = self.log_std_head(x).clamp(LOG_STD_MIN, LOG_STD_MAX)
        return mu, log_std

    def sample(self, seq: torch.Tensor) -> tuple[torch.Tensor, torch.Tensor]:
        mu, log_std = self(seq)
        std = log_std.exp()
        dist = torch.distributions.Normal(mu, std)
        z = dist.rsample()
        # tanh squash -> maps to (-1, 1)
        action_raw = torch.tanh(z)
        log_prob = dist.log_prob(z) - torch.log(1 - action_raw.pow(2) + 1e-6)
        log_prob = log_prob.sum(-1, keepdim=True)
        # For no-shorts: shift to [0,1] via (a+1)/2 for ticker slots
        if not self.allow_shorts:
            action = (action_raw + 1.0) / 2.0
        else:
            action = action_raw
        # Ensure cash slot >= 0
        action = torch.cat([action[:, :-1], action[:, -1:].abs()], dim=-1)
        # Normalize to sum to 1 (simplex projection)
        action = action / (action.sum(dim=-1, keepdim=True) + 1e-8)
        return action, log_prob


class Critic(nn.Module):
    def __init__(self, obs_dim: int, action_dim: int) -> None:
        super().__init__()
        self.encoder = LSTMEncoder(obs_dim)
        self.net = nn.Sequential(
            nn.Linear(LSTM_HIDDEN + action_dim, MLP_HIDDEN),
            nn.ReLU(),
            nn.Linear(MLP_HIDDEN, 1),
        )

    def forward(self, seq: torch.Tensor, action: torch.Tensor) -> torch.Tensor:
        h = self.encoder(seq)
        return self.net(torch.cat([h, action], dim=-1))


# ---------------------------------------------------------------------------
@dataclass
class Transition:
    obs: np.ndarray
    action: np.ndarray
    reward: float
    next_obs: np.ndarray
    done: bool


class ReplayBuffer:
    def __init__(self, capacity: int = 100_000) -> None:
        self._buf: deque[Transition] = deque(maxlen=capacity)

    def push(self, t: Transition) -> None:
        self._buf.append(t)

    def sample(self, batch_size: int) -> list[Transition]:
        return random.sample(self._buf, min(batch_size, len(self._buf)))

    def __len__(self) -> int:
        return len(self._buf)


# ---------------------------------------------------------------------------
class SACAgent:
    """Soft Actor-Critic with LSTM encoder.

    Parameters
    ----------
    obs_dim : int
    action_dim : int
    allow_shorts : bool
    device : str
    lr : float
    gamma : float
    batch_size : int
    seq_len : int
        Number of consecutive observations fed to LSTM per update step.
    """

    def __init__(
        self,
        obs_dim: int,
        action_dim: int,
        allow_shorts: bool = False,
        device: str = "cpu",
        lr: float = 3e-4,
        gamma: float = 0.99,
        batch_size: int = 256,
        seq_len: int = SEQ_LEN,
        buffer_capacity: int = 100_000,
    ) -> None:
        self.obs_dim = obs_dim
        self.action_dim = action_dim
        self.allow_shorts = allow_shorts
        self.gamma = gamma
        self.batch_size = batch_size
        self.seq_len = seq_len
        self.device = torch.device(device)

        self.actor = Actor(obs_dim, action_dim, allow_shorts).to(self.device)
        self.critic1 = Critic(obs_dim, action_dim).to(self.device)
        self.critic2 = Critic(obs_dim, action_dim).to(self.device)
        self.target_critic1 = Critic(obs_dim, action_dim).to(self.device)
        self.target_critic2 = Critic(obs_dim, action_dim).to(self.device)
        self.target_critic1.load_state_dict(self.critic1.state_dict())
        self.target_critic2.load_state_dict(self.critic2.state_dict())

        # Auto-tuned temperature
        self.target_entropy = -float(action_dim) * 0.98
        self.log_alpha = nn.Parameter(torch.zeros(1, device=self.device))
        self.alpha_opt = torch.optim.Adam([self.log_alpha], lr=lr)

        self.actor_opt = torch.optim.Adam(self.actor.parameters(), lr=lr)
        self.critic1_opt = torch.optim.Adam(self.critic1.parameters(), lr=lr)
        self.critic2_opt = torch.optim.Adam(self.critic2.parameters(), lr=lr)

        self.buffer = ReplayBuffer(buffer_capacity)
        self._obs_history: deque[np.ndarray] = deque(maxlen=seq_len)

    # ------------------------------------------------------------------
    @property
    def alpha(self) -> float:
        return float(self.log_alpha.exp())

    def push(self, obs: np.ndarray, action: np.ndarray, reward: float,
             next_obs: np.ndarray, done: bool) -> None:
        self.buffer.push(Transition(obs, action, reward, next_obs, done))

    def _build_seq(self, obs: np.ndarray) -> np.ndarray:
        """Return (seq_len, obs_dim) by padding with zeros if history is short."""
        self._obs_history.append(obs)
        seq = list(self._obs_history)
        if len(seq) < self.seq_len:
            pad = [np.zeros(self.obs_dim, dtype=np.float32)] * (self.seq_len - len(seq))
            seq = pad + seq
        return np.stack(seq)  # (seq_len, obs_dim)

    def select_action(self, obs: np.ndarray, deterministic: bool = False) -> np.ndarray:
        seq = self._build_seq(obs)
        seq_t = torch.FloatTensor(seq).unsqueeze(0).to(self.device)  # (1, T, F)
        with torch.no_grad():
            if deterministic:
                mu, _ = self.actor(seq_t)
                raw = torch.tanh(mu)
                if not self.allow_shorts:
                    action = (raw + 1.0) / 2.0
                else:
                    action = raw
                action = torch.cat([action[:, :-1], action[:, -1:].abs()], dim=-1)
                action = action / (action.sum(dim=-1, keepdim=True) + 1e-8)
                return action.squeeze(0).cpu().numpy()
            else:
                action, _ = self.actor.sample(seq_t)
                return action.squeeze(0).cpu().numpy()

    def reset_history(self) -> None:
        self._obs_history.clear()

    # ------------------------------------------------------------------
    def _make_seq_batch(self, batch: list[Transition]) -> tuple[torch.Tensor, torch.Tensor]:
        """Build (obs_seq, next_obs_seq) tensors of shape (B, T, F) for the batch."""
        # For offline replay we approximate sequence context with zero-padded single obs.
        obs_seqs = []
        next_obs_seqs = []
        for t in batch:
            seq = np.zeros((self.seq_len, self.obs_dim), dtype=np.float32)
            seq[-1] = t.obs
            next_seq = np.zeros((self.seq_len, self.obs_dim), dtype=np.float32)
            next_seq[-1] = t.next_obs
            obs_seqs.append(seq)
            next_obs_seqs.append(next_seq)
        obs_t = torch.FloatTensor(np.stack(obs_seqs)).to(self.device)
        next_obs_t = torch.FloatTensor(np.stack(next_obs_seqs)).to(self.device)
        return obs_t, next_obs_t

    def update(self) -> dict[str, float]:
        if len(self.buffer) < self.batch_size:
            return {}
        batch = self.buffer.sample(self.batch_size)
        obs_t, next_obs_t = self._make_seq_batch(batch)

        actions_t = torch.FloatTensor(np.stack([t.action for t in batch])).to(self.device)
        rewards_t = torch.FloatTensor([[t.reward] for t in batch]).to(self.device)
        dones_t = torch.FloatTensor([[float(t.done)] for t in batch]).to(self.device)

        with torch.no_grad():
            next_actions, next_log_pi = self.actor.sample(next_obs_t)
            q1_next = self.target_critic1(next_obs_t, next_actions)
            q2_next = self.target_critic2(next_obs_t, next_actions)
            q_next = torch.min(q1_next, q2_next) - self.alpha * next_log_pi
            q_target = rewards_t + self.gamma * (1 - dones_t) * q_next

        # Critic updates
        q1 = self.critic1(obs_t, actions_t)
        q2 = self.critic2(obs_t, actions_t)
        critic1_loss = F.mse_loss(q1, q_target)
        critic2_loss = F.mse_loss(q2, q_target)

        self.critic1_opt.zero_grad()
        critic1_loss.backward()
        self.critic1_opt.step()

        self.critic2_opt.zero_grad()
        critic2_loss.backward()
        self.critic2_opt.step()

        # Actor update
        new_actions, log_pi = self.actor.sample(obs_t)
        q1_new = self.critic1(obs_t, new_actions)
        q2_new = self.critic2(obs_t, new_actions)
        actor_loss = (self.alpha * log_pi - torch.min(q1_new, q2_new)).mean()

        self.actor_opt.zero_grad()
        actor_loss.backward()
        self.actor_opt.step()

        # Temperature update
        alpha_loss = -(self.log_alpha * (log_pi + self.target_entropy).detach()).mean()
        self.alpha_opt.zero_grad()
        alpha_loss.backward()
        self.alpha_opt.step()

        # Soft target update
        for p, tp in zip(self.critic1.parameters(), self.target_critic1.parameters()):
            tp.data.copy_(TAU * p.data + (1 - TAU) * tp.data)
        for p, tp in zip(self.critic2.parameters(), self.target_critic2.parameters()):
            tp.data.copy_(TAU * p.data + (1 - TAU) * tp.data)

        return {
            "critic1_loss": float(critic1_loss),
            "critic2_loss": float(critic2_loss),
            "actor_loss": float(actor_loss),
            "alpha": self.alpha,
            "alpha_loss": float(alpha_loss),
        }

    # ------------------------------------------------------------------
    def save(self, path: Path) -> None:
        torch.save(
            {
                "actor": self.actor.state_dict(),
                "critic1": self.critic1.state_dict(),
                "critic2": self.critic2.state_dict(),
                "target_critic1": self.target_critic1.state_dict(),
                "target_critic2": self.target_critic2.state_dict(),
                "log_alpha": self.log_alpha.data,
                "obs_dim": self.obs_dim,
                "action_dim": self.action_dim,
                "allow_shorts": self.allow_shorts,
            },
            path,
        )
        log.info("Saved SAC agent to %s", path)

    @classmethod
    def load(cls, path: Path, device: str = "cpu") -> "SACAgent":
        ckpt = torch.load(path, map_location=device)
        agent = cls(
            obs_dim=ckpt["obs_dim"],
            action_dim=ckpt["action_dim"],
            allow_shorts=ckpt["allow_shorts"],
            device=device,
        )
        agent.actor.load_state_dict(ckpt["actor"])
        agent.critic1.load_state_dict(ckpt["critic1"])
        agent.critic2.load_state_dict(ckpt["critic2"])
        agent.target_critic1.load_state_dict(ckpt["target_critic1"])
        agent.target_critic2.load_state_dict(ckpt["target_critic2"])
        agent.log_alpha.data = ckpt["log_alpha"]
        return agent
