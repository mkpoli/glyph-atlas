"""Learned 4-feature page-layout head for outer-margin running titles (柱) and page numbers (ノンブル)."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import numpy as np

FEATURES = ("is_outermost", "extra_gap", "smaller_font", "shorter_col")


def extract_features(cuts: list[dict], width: int, height: int) -> np.ndarray:
    """Compute per-box page-layout features from detected boxes on a spread.

    Features:
    - is_outermost: 1.0 if in the outermost vertical column of its half-page, else 0.0
    - extra_gap: max(0, gap_to_nearest_inner_main_col / median_col_spacing - 1.15)
    - smaller_font: max(0, 0.95 - col_median_size / page_median_main_size)
    - shorter_col: max(0, 0.85 - col_length / median_col_length)
    """
    _ = height
    n = len(cuts)
    feats = np.zeros((n, 4), dtype=np.float32)
    if n == 0:
        return feats

    mid = width / 2.0
    sizes = np.array(
        [np.sqrt(max(1.0, (c["box"][2] - c["box"][0]) * (c["box"][3] - c["box"][1]))) for c in cuts],
        dtype=np.float64,
    )
    main_only = [i for i, c in enumerate(cuts) if c.get("role") == "main"]
    med_sz = float(np.median(sizes[main_only])) if len(main_only) >= 10 else float(np.median(sizes))

    for half in (0, 1):
        idxs = [i for i, c in enumerate(cuts) if ((c["box"][0] + c["box"][2]) * 0.5 < mid) == (half == 0)]
        nr_idxs = [i for i in idxs if cuts[i].get("role") != "ruby"]
        if len(nr_idxs) < 5:
            continue
        cxs = np.array([(cuts[i]["box"][0] + cuts[i]["box"][2]) * 0.5 for i in nr_idxs], dtype=np.float64)
        order = np.argsort(cxs)
        cols: list[dict] = []
        for oi in order:
            idx = nr_idxs[int(oi)]
            cx = float(cxs[int(oi)])
            if cols and abs(cx - cols[-1]["cx"]) < med_sz * 0.58:
                cols[-1]["idxs"].append(idx)
                cols[-1]["cx"] = float(
                    np.mean([(cuts[j]["box"][0] + cuts[j]["box"][2]) * 0.5 for j in cols[-1]["idxs"]])
                )
            else:
                cols.append({"cx": cx, "idxs": [idx]})

        for col in cols:
            col["med_sz"] = float(np.median([sizes[j] for j in col["idxs"]]))
        col_lens = [len(col["idxs"]) for col in cols]
        long_lens = [length for length in col_lens if length >= 4]
        med_len = max(4.0, float(np.median(long_lens)) if long_lens else float(np.median(col_lens)))

        col_xs = [col["cx"] for col in cols]
        spacings = [
            col_xs[k + 1] - col_xs[k]
            for k in range(len(col_xs) - 1)
            if len(cols[k]["idxs"]) >= 4 and len(cols[k + 1]["idxs"]) >= 4
        ]
        med_sp = float(np.median(spacings)) if spacings else med_sz * 1.45

        outer_ci = 0 if half == 0 else (len(cols) - 1)
        body_cis = [ci for ci, col in enumerate(cols) if len(col["idxs"]) >= max(4, round(0.45 * med_len))]
        first_body = body_cis[0] if body_cis else outer_ci
        last_body = body_cis[-1] if body_cis else outer_ci
        for ci, col in enumerate(cols):
            cx = col["cx"]
            if half == 0:
                is_outer = 1.0 if (ci == outer_ci or ci < first_body) else 0.0
                inner_cols = [cols[k]["cx"] for k in range(ci + 1, len(cols)) if len(cols[k]["idxs"]) >= 4]
                gap = (min(inner_cols) - cx) / max(1.0, med_sp) if inner_cols else 0.0
            else:
                is_outer = 1.0 if (ci == outer_ci or ci > last_body) else 0.0
                inner_cols = [cols[k]["cx"] for k in range(ci) if len(cols[k]["idxs"]) >= 4]
                gap = (cx - max(inner_cols)) / max(1.0, med_sp) if inner_cols else 0.0
            extra_gap = max(0.0, min(3.0, gap - 1.15))
            smaller = max(0.0, 0.95 - col["med_sz"] / max(1.0, med_sz))
            shorter = max(0.0, 0.85 - len(col["idxs"]) / med_len)
            for idx in col["idxs"]:
                feats[idx, 0] = is_outer
                feats[idx, 1] = extra_gap
                feats[idx, 2] = smaller
                feats[idx, 3] = shorter
    return feats


@dataclass(frozen=True)
class HeaderHead:
    """Linear logistic classifier over standardized outer-margin layout features."""

    mean: tuple[float, float, float, float]
    std: tuple[float, float, float, float]
    weight: tuple[float, float, float, float]
    bias: float
    threshold: float = 0.50

    @classmethod
    def load(cls, path: Path) -> HeaderHead:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(
            mean=tuple(float(v) for v in data["mean"]),
            std=tuple(max(1e-4, float(v)) for v in data["std"]),
            weight=tuple(float(v) for v in data["weight"]),
            bias=float(data["bias"]),
            threshold=float(data.get("threshold", 0.50)),
        )

    def save(self, path: Path) -> None:
        payload = {
            "features": list(FEATURES),
            "mean": list(self.mean),
            "std": list(self.std),
            "weight": list(self.weight),
            "bias": self.bias,
            "threshold": self.threshold,
        }
        Path(path).write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    def probabilities(self, cuts: list[dict], width: int, height: int) -> np.ndarray:
        if not cuts:
            return np.zeros((0,), dtype=np.float32)
        feats = extract_features(cuts, width, height)
        mu = np.asarray(self.mean, dtype=np.float32)
        sd = np.asarray(self.std, dtype=np.float32)
        w = np.asarray(self.weight, dtype=np.float32)
        logits = ((feats - mu) / sd) @ w + self.bias
        return 1.0 / (1.0 + np.exp(-np.clip(logits, -30.0, 30.0)))

    def apply(self, cuts: list[dict], width: int, height: int) -> list[dict]:
        """Promote outer-margin running titles and page numbers to role='header' in place."""
        probs = self.probabilities(cuts, width, height)
        for cut, prob in zip(cuts, probs, strict=True):
            if cut.get("role") != "ruby" and float(prob) >= self.threshold:
                cut["role"] = "header"
                cut["header_score"] = float(prob)
        return cuts

    @classmethod
    def fit(cls, pages: list[tuple[list[dict], int, int]], *, pos_weight: float = 12.0, l2: float = 0.05) -> HeaderHead:
        """Fit logistic weights on verified training pages using L-BFGS."""
        import torch

        xs: list[np.ndarray] = []
        ys: list[float] = []
        for cuts, width, height in pages:
            feats = extract_features(cuts, width, height)
            for cut, fv in zip(cuts, feats, strict=True):
                if cut.get("role") == "ruby":
                    continue
                xs.append(fv)
                ys.append(1.0 if cut.get("role") == "header" else 0.0)
        if not xs:
            raise ValueError("No training boxes provided to fit HeaderHead")

        x_tr = torch.tensor(np.asarray(xs), dtype=torch.float32)
        y_tr = torch.tensor(np.asarray(ys), dtype=torch.float32)
        mu = x_tr.mean(0)
        sd = x_tr.std(0).clamp_min(1e-4)
        x_norm = (x_tr - mu) / sd

        w = torch.zeros(4, requires_grad=True)
        bias = torch.zeros(1, requires_grad=True)
        opt = torch.optim.LBFGS([w, bias], lr=0.5, max_iter=100)
        pw = torch.tensor(pos_weight, dtype=torch.float32)

        def closure() -> torch.Tensor:
            opt.zero_grad()
            logits = x_norm @ w + bias
            loss = torch.nn.functional.binary_cross_entropy_with_logits(logits, y_tr, pos_weight=pw)
            loss = loss + l2 * (w**2).sum()
            loss.backward()
            return loss

        opt.step(closure)
        return cls(
            mean=tuple(float(v) for v in mu.tolist()),
            std=tuple(float(v) for v in sd.tolist()),
            weight=tuple(float(v) for v in w.detach().tolist()),
            bias=float(bias.detach().item()),
            threshold=0.50,
        )
