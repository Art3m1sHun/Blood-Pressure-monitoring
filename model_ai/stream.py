"""Streaming blood-pressure estimator: raw 125 Hz ECG + PPG in, one result per 10 s window out.

Needs numpy, scipy, onnxruntime. A window is processed once 10 s of past context and 1 s after its end are available.
Cuff anchoring (design inherited from Blood-pressure-estimate/PPG-only/deploy/bp_infer.py): a cuff reading becomes the
anchor using the good-quality window closest to the reading time (within 2 minutes); it only applies to later windows.
All anchors of the last 240 minutes are used: one prediction per anchor, averaged with weights BLEND_ALPHA^age
(newest = 1), as adopted in experiment 41.
ppg_delay_s delays PPG against ECG (past samples only) to match the alignment of the training data; 0 for data recorded
like PulseDB, device tools take the value of device.json (see device_ppg_delay).

    est = StreamingBP("models")
    est.add_cuff(sbp, dbp, t_cuff)          # t in seconds on the same clock as the signal
    for result in est.push(ecg_chunk, ppg_chunk):
        print(result)
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np

import preprocess as pp
import runtime
import sqi

PAST = int(pp.PAST_S * pp.FS)
AHEAD = int(pp.LOOKAHEAD_S * pp.FS)
WIN = pp.WIN
MAX_ANCHOR_GAP_S = 120.0        # anchor window within this distance of the cuff reading
INVERTED_AFTER = 3              # consecutive shape failures before warning about PPG polarity
BLEND_ALPHA = 0.25              # weight of each older cuff reading relative to the next newer one


def device_ppg_delay() -> float:
    """PPG delay (s) of the sensor this package is used with, from device.json next to this file (0 if absent)."""
    f = Path(__file__).resolve().parent / "device.json"
    return float(json.loads(f.read_text(encoding="utf-8"))["ppg_delay_s"]) if f.exists() else 0.0


class StreamingBP:
    def __init__(self, model_dir: str | Path, threads: int = 1, t0: float = 0.0, ppg_delay_s: float = 0.0):
        if not 0.0 <= ppg_delay_s <= 2.0:
            raise ValueError(f"PPG delay must be between 0 and 2 s, got {ppg_delay_s}")
        self.delay = int(round(ppg_delay_s * pp.FS))
        d = Path(model_dir)
        if not d.is_absolute():
            d = Path(__file__).resolve().parent / d
        self.model = runtime.BPEstimator(d, threads)
        self.intervals = json.loads((d / "intervals.json").read_text(encoding="utf-8"))
        assert self.intervals["alpha"] == BLEND_ALPHA, "intervals.json was computed for another blend weight"
        self.anchors: list[tuple] = []                       # (encoding, cuff (1,2), window start time), oldest first
        self.pending: list[tuple[float, float, float]] = []
        self.good: list[tuple[float, np.ndarray]] = []       # (window start time, model input) of recent usable windows
        self.shape_fail = 0
        self.reset(t0)

    def reset(self, t0: float) -> None:
        """Call after a gap in the signal. The cuff anchors are kept; filter context is rebuilt."""
        self.ecg = np.empty(0)
        self.ppg = np.empty(0)
        self.buf_t0 = float(t0)          # time of the first buffered sample
        self.next_start = PAST           # buffer index where the next window starts
        self.held = None                 # PPG samples waiting in the delay line

    def add_cuff(self, sbp: float, dbp: float, t_cuff: float) -> None:
        if not (50 <= sbp <= 260 and 25 <= dbp <= 160 and dbp < sbp):
            raise ValueError(f"implausible cuff reading {sbp}/{dbp}")
        self.pending.append((float(t_cuff), float(sbp), float(dbp)))

    def push(self, ecg, ppg) -> list[dict]:
        ecg, ppg = np.asarray(ecg, np.float64), np.asarray(ppg, np.float64)
        if ecg.shape != ppg.shape or ecg.ndim != 1:
            raise ValueError("ECG and PPG chunks must be 1-D and of equal length")
        if self.delay and len(ppg):
            if self.held is None:                                    # start of a recording or after a gap
                self.held = np.full(self.delay, ppg[0])
            joined = np.concatenate([self.held, ppg])
            ppg, self.held = joined[:len(ppg)], joined[len(ppg):]
        self.ecg, self.ppg = np.concatenate([self.ecg, ecg]), np.concatenate([self.ppg, ppg])
        out = []
        while len(self.ecg) >= self.next_start + WIN + AHEAD:
            a, b = self.next_start - PAST, self.next_start + WIN + AHEAD
            out.append(self._window(self.ecg[a:b], self.ppg[a:b], self.buf_t0 + self.next_start / pp.FS))
            self.next_start += WIN
            drop = self.next_start - PAST
            self.ecg, self.ppg = self.ecg[drop:], self.ppg[drop:]
            self.buf_t0 += drop / pp.FS
            self.next_start -= drop
        return out

    def _window(self, ecg_buf, ppg_buf, t) -> dict:
        res = dict(t_start=t, status="", reasons=[], warnings=[], sbp=None, dbp=None, sbp_lo=None, sbp_hi=None,
                   dbp_lo=None, dbp_hi=None, dt_min=None, n_cuffs=0)
        bad, info = sqi.assess(ecg_buf, ppg_buf, AHEAD)
        res.update(hr=info.get("ecg_hr"))
        x = None if bad else pp.make_input(ecg_buf, ppg_buf, AHEAD)
        self.shape_fail = self.shape_fail + 1 if "ppg_shape_or_inverted" in bad else 0
        if self.shape_fail >= INVERTED_AFTER:
            res["warnings"].append("PPG may be inverted (systolic peaks must point up)")
        if x is not None:
            self.good.append((t, x))
        self.good = [(s, v) for s, v in self.good if t - s <= 2 * MAX_ANCHOR_GAP_S]

        if x is None:
            res.update(status="bad_signal", reasons=bad or ["unusable_input"])
        elif not self.anchors:
            res["status"] = "no_cuff"
        else:
            self._estimate(res, x, t)
        self._activate_cuffs(t)      # after predicting, so an anchor never applies to the window that activated it
        return res

    def _estimate(self, res: dict, x: np.ndarray, t: float) -> None:
        past = [a for a in self.anchors if a[2] < t]
        if not past:
            res["status"] = "anchor"
            return
        use = [a for a in past if (t - a[2]) / 60.0 <= runtime.MAX_DT_MIN]
        if not use:
            res.update(status="cuff_expired", reasons=["cuff reading older than 240 minutes"])
            return
        weights = BLEND_ALPHA ** np.arange(len(use) - 1, -1, -1, dtype=float)      # newest anchor is last
        bp = weights @ self.model.estimate_all(x, t, use) / weights.sum()
        dt = (t - use[-1][2]) / 60.0
        res.update(status="ok", sbp=float(bp[0]), dbp=float(bp[1]), dt_min=dt, n_cuffs=len(use))
        for key in ("one" if len(use) == 1 else "several", "one"):                  # fall back to the wider table
            row = next(b for b in self.intervals[key] if dt <= b["dt_max"])
            if "sbp" in row:
                break
        for name, v in zip(("sbp", "dbp"), bp):
            res[f"{name}_lo"], res[f"{name}_hi"] = float(v - row[name]["half_width"]), float(v + row[name]["half_width"])
        if dt > 30:
            res["warnings"].append("cuff reading older than 30 minutes: expect larger error")

    def _activate_cuffs(self, t_now: float) -> None:
        keep = []
        for t_cuff, sbp, dbp in self.pending:
            if t_now + 10.0 <= t_cuff:               # wait for the window that covers the reading
                keep.append((t_cuff, sbp, dbp))
                continue
            near = [(abs(s + 5.0 - t_cuff), s, v) for s, v in self.good if abs(s + 5.0 - t_cuff) <= MAX_ANCHOR_GAP_S]
            if near:
                _, s, v = min(near, key=lambda r: (r[0], -r[1]))      # tie: the window that starts at the reading
                self.model.set_cuff(v, sbp, dbp, s)
                self.anchors = sorted(self.anchors + [self.model.anchor], key=lambda a: a[2])
            elif t_now - t_cuff <= MAX_ANCHOR_GAP_S:
                keep.append((t_cuff, sbp, dbp))      # no usable window yet; dropped after 2 minutes
        self.pending = keep
        self.anchors = [a for a in self.anchors if (t_now - a[2]) / 60.0 <= 2 * runtime.MAX_DT_MIN]
