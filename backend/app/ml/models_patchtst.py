from __future__ import annotations

import torch
from torch import nn


class PatchTST(nn.Module):
    def __init__(
        self,
        n_features: int,
        window: int,
        patch_len: int = 16,
        stride: int = 8,
        d_model: int = 64,
        n_heads: int = 4,
        n_layers: int = 3,
        dropout: float = 0.1,
    ) -> None:
        super().__init__()
        self.patch_len = patch_len
        self.stride = stride
        self.num_patches = max(1, (window - patch_len) // stride + 1)
        self.patch = nn.Linear(patch_len * n_features, d_model)
        self.pos = nn.Parameter(torch.randn(1, self.num_patches, d_model) * 0.02)
        self.norm_in = nn.LayerNorm(d_model)
        layer = nn.TransformerEncoderLayer(
            d_model=d_model,
            nhead=n_heads,
            dim_feedforward=d_model * 4,
            dropout=dropout,
            batch_first=True,
            activation="gelu",
            norm_first=True,
        )
        self.encoder = nn.TransformerEncoder(layer, num_layers=n_layers)
        self.norm = nn.LayerNorm(d_model)
        self.head = nn.Sequential(
            nn.Flatten(),
            nn.Linear(self.num_patches * d_model, d_model),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(d_model, 1),
        )

    def forward(self, x: torch.Tensor) -> torch.Tensor:
        x = x.permute(0, 2, 1)
        patches = x.unfold(2, self.patch_len, self.stride)
        batch, features, count, length = patches.shape
        tokens = patches.permute(0, 2, 1, 3).reshape(batch, count, features * length)
        hidden = self.norm_in(self.patch(tokens)) + self.pos
        hidden = self.encoder(hidden)
        hidden = self.norm(hidden)
        return self.head(hidden).squeeze(-1)

    def config(self, n_features: int, window: int) -> dict:
        return {
            "n_features": n_features,
            "window": window,
            "patch_len": self.patch_len,
            "stride": self.stride,
            "d_model": self.patch.out_features,
            "num_patches": self.num_patches,
        }
