"""Cuff-anchored BP estimator (ONNX Runtime). Needs numpy, scipy, onnxruntime; no torch.

Usage:
    est = BPEstimator("models")
    est.set_cuff(x_anchor, sbp, dbp, t_seconds)   # x from preprocess.make_input, recorded when the cuff was read
    sbp, dbp = est.estimate(x_now, t_seconds)     # None if there is no valid cuff reading
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import onnxruntime as ort

import rpeak_channel

MAX_DT_MIN = 240.0          # the model was never trained on older cuff readings


class BPEstimator:
    def __init__(self, model_dir: str | Path, threads: int = 1):
        d = Path(model_dir)
        cfg = json.loads(next(d.glob("*config*.json")).read_text(encoding="utf-8"))
        self.mu = np.asarray(cfg["bp_mean_mmHg"], np.float32)
        self.sd = np.asarray(cfg["bp_std_mmHg"], np.float32)
        so = ort.SessionOptions()
        so.intra_op_num_threads = threads
        so.inter_op_num_threads = 1
        self.enc = ort.InferenceSession(str(next(d.glob("*encoder*.onnx"))), so, providers=["CPUExecutionProvider"])
        self.head = ort.InferenceSession(str(next(d.glob("*head*.onnx"))), so, providers=["CPUExecutionProvider"])
        self.r_channel = cfg.get("n_channels", 2) == 3      # model of experiment 61: ECG, PPG, time since R peak
        self.anchor = None

    def encode(self, x: np.ndarray) -> np.ndarray:
        """x: (1, 2, 1250) from preprocess.make_input."""
        if self.r_channel:
            x = rpeak_channel.add_channel(x)
        return self.enc.run(None, {"signal": x})[0]

    def set_cuff(self, x_anchor: np.ndarray, sbp: float, dbp: float, t_s: float) -> None:
        bpa = np.array([[sbp, dbp]], np.float32)
        self.anchor = (self.encode(x_anchor), bpa, float(t_s))

    def estimate_all(self, x: np.ndarray, t_s: float, anchors: list) -> np.ndarray:
        """BP (n_anchors, 2) of window x against each anchor tuple (z, cuff (1,2), t0); x is encoded only once."""
        z = self.encode(x)
        out = []
        for za, bpa, t0 in anchors:
            dtf = np.array([[np.log1p(min((t_s - t0) / 60.0, MAX_DT_MIN)) / np.log1p(MAX_DT_MIN)]], np.float32)
            delta = self.head.run(None, {"z_target": z, "z_anchor": za,
                                         "bp_anchor_norm": ((bpa - self.mu) / self.sd).astype(np.float32), "dt_feat": dtf})[0]
            out.append((bpa + delta * self.sd)[0])
        return np.asarray(out, np.float64)

    def estimate(self, x: np.ndarray, t_s: float) -> tuple[float, float] | None:
        if self.anchor is None:
            return None
        za, bpa, t0 = self.anchor
        dt = (t_s - t0) / 60.0
        if dt < 0 or dt > MAX_DT_MIN:
            return None
        dtf = np.array([[np.log1p(dt) / np.log1p(MAX_DT_MIN)]], np.float32)
        delta = self.head.run(None, {"z_target": self.encode(x), "z_anchor": za,
                                     "bp_anchor_norm": ((bpa - self.mu) / self.sd).astype(np.float32), "dt_feat": dtf})[0]
        bp = bpa + delta * self.sd
        return float(bp[0, 0]), float(bp[0, 1])
