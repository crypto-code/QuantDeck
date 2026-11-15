from __future__ import annotations

import torch
from torch import nn


class ConvBlock(nn.Module):
    def __init__(self, channels: int, kernel: int, dilation: int, dropout: float = 0.1) -> None:
        super().__init__()
        padding = dilation * (kernel - 1) // 2
        self.depthwise = nn.Conv1d(
            channels, channels, kernel, padding=padding, dilation=dilation, groups=channels
        )
        self.pointwise = nn.Conv1d(channels, channels, 1)
        self.bn = nn.BatchNorm1d(channels)
        self.act = nn.GELU()
        self.drop = nn.Dropout(dropout)
        self.bn_out = nn.BatchNorm1d(channels)

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        residual = x
        x = self.bn(self.depthwise(x))
        x = self.act(self.pointwise(x))
        x = self.drop(self.bn_out(x))
        return x + residual


class ModernTCN(nn.Module):
    def __init__(
        self,
        n_features: int,
        window: int,
        channels: int = 64,
        kernel: int = 7,
        dilations: tuple[int, ...] = (1, 2, 4, 8),
        dropout: float = 0.1,
    ) -> None:
        super().__init__()
        self.window = window
        self.stem = nn.Sequential(
            nn.Conv1d(n_features, channels, 1),
            nn.BatchNorm1d(channels),
            nn.GELU(),
        )
        self.blocks = nn.ModuleList(
            [ConvBlock(channels, kernel, dilation, dropout) for dilation in dilations]
        )
        self.norm = nn.LayerNorm(channels * 2)
        self.head = nn.Sequential(
            nn.Linear(channels * 2, 64),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(64, 1),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = x.permute(0, 2, 1)
        hidden = self.stem(x)
        for block in self.blocks:
            hidden = block(hidden)
        pooled = torch.cat([hidden.mean(dim=-1), hidden.amax(dim=-1)], dim=-1)
        return self.head(self.norm(pooled)).squeeze(-1)
