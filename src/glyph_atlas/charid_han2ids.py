"""Open-vocabulary 20k+ traditional/Ext-B character classifier built on han2ids's visual encoder.

Provides a drop-in `.classes` / `.probabilities_many(crops)` interface compatible with
`glyph_atlas.classify.Classifier`, using a lightweight 4-query ResidualAttentiveHead
trained with global CosFace against multi-font (Songti + Kaiti + Ext-B) prototypes.
"""

from __future__ import annotations

import math
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import numpy as np
import torch
import torch.nn.functional as F
from PIL import Image
from torch import nn


class ResidualAttentiveHead(nn.Module):
    """Multi-query spatial attentive pooling + residual MLP projection (384 -> 384, L2-normalized)."""

    def __init__(self, d: int = 384, num_queries: int = 4):
        super().__init__()
        self.queries = nn.Parameter(torch.randn(num_queries, d) * 0.02)
        self.mlp = nn.Sequential(
            nn.LayerNorm(d * (num_queries + 1)),
            nn.Linear(d * (num_queries + 1), d * 2),
            nn.GELU(),
            nn.Dropout(0.1),
            nn.Linear(d * 2, d),
        )
        nn.init.zeros_(self.mlp[-1].weight)
        nn.init.zeros_(self.mlp[-1].bias)
        self.gate = nn.Parameter(torch.tensor(0.25))

    def forward(self, mem: torch.Tensor) -> torch.Tensor:
        mean_feat = mem.mean(dim=1)
        attn = torch.einsum("bld,qd->bql", mem, self.queries) / math.sqrt(mem.size(-1))
        pooled = torch.einsum("bql,bld->bqd", attn.softmax(dim=-1), mem).flatten(1)
        delta = self.mlp(torch.cat([mean_feat, pooled], dim=-1))
        return F.normalize(mean_feat + self.gate * delta, dim=-1)


def logits_to_probabilities(
    sims: np.ndarray,
    *,
    temperature: float = 18.0,
    other_margin: float = 0.35,
) -> np.ndarray:
    """Convert cosine similarities `(N, C)` to calibrated probabilities `(N, C + 1)` with trailing `other`."""
    n = sims.shape[0]
    if n == 0:
        return np.zeros((0, sims.shape[1] + 1), dtype=np.float32)
    other_col = np.full((n, 1), other_margin, dtype=np.float32)
    scaled = np.concatenate([sims.astype(np.float32, copy=False), other_col], axis=1) * float(temperature)
    scaled -= scaled.max(axis=1, keepdims=True)
    exps = np.exp(scaled)
    return (exps / exps.sum(axis=1, keepdims=True)).astype(np.float32)


class Han2IDSCharIDClassifier:
    """Drop-in 20k+ traditional/Ext-B character classifier sharing a `han2ids` visual encoder."""

    def __init__(
        self,
        charid_checkpoint: Path,
        *,
        han2ids_reader: Any,
        temperature: float = 18.0,
        other_margin: float = 0.35,
        batch_size: int = 128,
    ):
        state = torch.load(charid_checkpoint, map_location="cpu")
        self.device = str(han2ids_reader.device)
        self.encoder_model = han2ids_reader.model
        # Load fine-tuned tail blocks (blocks 10-11 + norm + memory_proj) onto a copy of encoder state
        # so the caller's IDS decoder weights remain untouched if shared.
        self._tail_state = state.get("encoder_tail") or {}
        self.head = ResidualAttentiveHead(d=384, num_queries=4).to(self.device)
        self.head.load_state_dict(state["head"])
        self.head.eval()

        proto_chars: list[str] = list(state["proto_chars"])
        self.classes: list[str] = [*proto_chars, "other"]
        self.proto_embs = state["proto_embs"].float().to(self.device)
        self.temperature = float(temperature)
        self.other_margin = float(other_margin)
        self.batch_size = int(batch_size)

    def _encode_crops(self, crops: Sequence[Image.Image]) -> np.ndarray:
        from han2ids.infer import variants

        if not crops:
            return np.zeros((0, self.proto_embs.size(0)), dtype=np.float32)

        # Temporarily swap in fine-tuned tail weights for char-ID encoding, restoring IDS weights afterward
        orig_tail: dict[str, torch.Tensor] = {}
        if self._tail_state:
            sd = self.encoder_model.state_dict()
            for k, v in self._tail_state.items():
                if k in sd:
                    orig_tail[k] = sd[k].detach().clone()
                    sd[k].copy_(v.to(sd[k].device, dtype=sd[k].dtype))

        try:
            self.encoder_model.eval()
            q_imgs = [variants(im)[0][1] for im in crops]
            sims_out: list[np.ndarray] = []
            use_cuda = self.device.startswith("cuda")
            for i in range(0, len(q_imgs), self.batch_size):
                batch = q_imgs[i : i + self.batch_size]
                arrs = [np.asarray(im, dtype=np.float32) / 255.0 for im in batch]
                x = torch.from_numpy(np.stack(arrs))[:, None, :, :].repeat(1, 3, 1, 1).to(self.device)
                x = (x - 0.5) / 0.5
                with torch.no_grad(), torch.amp.autocast("cuda", dtype=torch.bfloat16, enabled=use_cuda):
                    z = self.head(self.encoder_model.encode(x).float())
                    sims = (z @ self.proto_embs.T).float().cpu().numpy()
                sims_out.append(sims)
            return np.concatenate(sims_out, axis=0)
        finally:
            if orig_tail:
                sd = self.encoder_model.state_dict()
                for k, v in orig_tail.items():
                    sd[k].copy_(v)

    def probabilities_many(self, crops: Sequence[Image.Image]) -> np.ndarray:
        sims = self._encode_crops(crops)
        return logits_to_probabilities(sims, temperature=self.temperature, other_margin=self.other_margin)
