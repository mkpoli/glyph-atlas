"""Unit tests for the open-vocabulary han2ids CosFace character-ID head."""

from __future__ import annotations

import numpy as np
import torch

from glyph_atlas.charid_han2ids import ResidualAttentiveHead, logits_to_probabilities


def test_residual_attentive_head_starts_at_mean_pool_and_normalizes():
    head = ResidualAttentiveHead(d=32, num_queries=4)
    head.eval()
    mem = torch.randn(3, 16, 32)
    out = head(mem)
    assert out.shape == (3, 32)
    norms = torch.linalg.norm(out, dim=-1)
    assert torch.allclose(norms, torch.ones(3), atol=1e-5)
    # Zero-initialized final MLP layer means initial output matches L2-normalized mean(mem)
    expected = torch.nn.functional.normalize(mem.mean(dim=1), dim=-1)
    assert torch.allclose(out, expected, atol=1e-5)


def test_logits_to_probabilities_adds_other_class_and_sums_to_one():
    sims = np.array([[0.85, 0.20, 0.10], [0.10, 0.15, 0.12]], dtype=np.float32)
    probs = logits_to_probabilities(sims, temperature=18.0, other_margin=0.35)
    assert probs.shape == (2, 4)
    assert np.allclose(probs.sum(axis=1), 1.0, atol=1e-5)
    # High-similarity row picks class 0; low-similarity row picks trailing `other` (index 3)
    assert int(np.argmax(probs[0])) == 0
    assert int(np.argmax(probs[1])) == 3
