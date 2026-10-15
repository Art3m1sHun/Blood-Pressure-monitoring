"""Suy luận SBP/DBP từ PPG trên board, độc lập với repo train.

Chỉ cần numpy, scipy và onnxruntime (xem requirements.txt).

Dùng dạng thư viện, chạy streaming trên board:
    from bp_infer import BPEstimator
    est = BPEstimator("models/n130")
    r = est.push_block(block, t_start)   # block: 1250 mẫu PPG thô @125 Hz (10 s); trả về dict hoặc None
    est.add_cuff(sbp, dbp, t_cuff)       # mỗi lần đo cuff (cùng đồng hồ với PPG)

Dùng dạng CLI, chạy cả file CSV:
    python bp_infer.py --ppg ppg.csv [--cuff cuff.csv] [--model models/n130] [--out ket_qua.csv]
    ppg.csv : cột thời gian (giây) và cột PPG (ppg | ppg_volts | ...). Lấy mẫu lệch nhịp thì tự nội suy về 125 Hz.
    cuff.csv: các cột t, sbp, dbp, mỗi dòng 1 lần đo. Nếu ppg.csv có sẵn cột sbp/dbp thì mỗi lần đổi giá trị
              được coi là 1 lần đo cuff (dùng --cuff-from-ppg).
"""
import argparse
import json
import time
from collections import deque
from pathlib import Path

import numpy as np
from scipy.signal import butter, find_peaks, resample_poly, sosfiltfilt, welch
from scipy.stats import skew

# ------------------------------------------------------------ hằng số: phải giống hệt lúc train (config.py)
FS = 125.0
BLOCK = 1250                     # 10 s
WIN = 1120                       # cửa sổ đưa vào model (8.96 s)
OFFSET = (BLOCK - WIN) // 2      # 65 mẫu
_SOS = butter(4, (0.7, 10.0), btype="band", fs=FS, output="sos")
PEAK_DIST_S = 0.3
SQI_TH = dict(skew_min=0.0, tsqi_min=0.8, snr_min=0.3, hr=(40, 180))
K_ANCHOR = 1                     # số cửa sổ PPG tốt làm mốc cho 1 lần đo cuff (K=1 ~ K=3 trên TEST: reports/K_ANCHOR_REPORT.md)
MAX_ANCHOR_GAP_S = 120.0         # cửa sổ mốc cách lần đo cuff ≤ 2 phút
MAX_DT_MIN = 240.0               # model train với Δt ≤ 240 phút
SBP_MAX = {"n130": 130.0, "full": 220.0}
PPG_COLS = ("ppg", "ppg_volts", "ppg_raw", "signal", "value")
TIME_COLS = ("t", "timestamp_s", "time", "time_s", "timestamp")


# ------------------------------------------------------------ tiền xử lý + SQI
def filt_ppg(x):
    return sosfiltfilt(_SOS, np.asarray(x, np.float64))


def ppg_sqi(w):
    amp = np.percentile(w, 95) - np.percentile(w, 5)
    peaks, _ = find_peaks(w, distance=int(PEAK_DIST_S * FS), prominence=0.3 * amp)
    hr = float(60.0 * FS / np.median(np.diff(peaks))) if len(peaks) >= 2 else 0.0
    ts = 0.0                                                     # tSQI: tương quan từng nhịp với nhịp trung bình
    if len(peaks) >= 3:
        half = int(np.median(np.diff(peaks)) // 2)
        beats = np.array([w[p - half:p + half] for p in peaks if p - half >= 0 and p + half <= len(w)])
        if len(beats) >= 2:
            tmpl = beats.mean(0)
            ts = float(np.nanmean([np.corrcoef(b, tmpl)[0, 1] for b in beats]))
    sn = 0.0                                                     # SNR: công suất quanh f tim + 2 hài / 0.5–10 Hz
    if hr > 0:
        f, p = welch(w, fs=FS, nperseg=min(len(w), 512))
        band = (f >= 0.5) & (f <= 10)
        sig = np.zeros_like(f, bool)
        for k in (1, 2, 3):
            sig |= np.abs(f - k * hr / 60.0) <= 0.2
        tot = p[band].sum()
        sn = float(p[band & sig].sum() / tot) if tot > 0 else 0.0
    return dict(skew=float(skew(w)), tsqi=ts, snr=sn, hr_ppg=hr)


def prep_block(block):
    """1250 mẫu thô -> (cửa sổ z-score float32 hoặc None, SQI)."""
    w = filt_ppg(block)[OFFSET:OFFSET + WIN]
    q = ppg_sqi(w)
    ok = (q["skew"] > SQI_TH["skew_min"] and q["tsqi"] >= SQI_TH["tsqi_min"] and q["snr"] >= SQI_TH["snr_min"]
          and SQI_TH["hr"][0] <= q["hr_ppg"] <= SQI_TH["hr"][1])
    sd = w.std()
    if not ok or sd < 1e-6:
        return None, q
    return ((w - w.mean()) / sd).astype(np.float32), q


def to_125hz(x, fs):
    if abs(fs - FS) <= 0.01:
        return np.asarray(x, np.float64)
    up, down = 125 * 1000, int(round(fs * 1000))
    g = np.gcd(up, down)
    return resample_poly(x, up // g, down // g)


# ------------------------------------------------------------ bộ ước lượng streaming
class BPEstimator:
    def __init__(self, model_dir="models/n130", threads=1, device_offset=False):
        d = Path(model_dir)
        if not d.is_absolute():
            d = Path(__file__).resolve().parent / d
        import onnxruntime as ort
        so = ort.SessionOptions()
        so.intra_op_num_threads = threads
        self.enc = ort.InferenceSession(str(d / "encoder.onnx"), so, providers=["CPUExecutionProvider"])
        self.head = ort.InferenceSession(str(d / "head.onnx"), so, providers=["CPUExecutionProvider"])
        self.conf = json.loads((d / "conformal.json").read_text(encoding="utf-8"))
        self.sbp_max = SBP_MAX.get(d.name, 220.0)
        # offset theo thiết bị (fit trên phiên cảm biến thật, tools/fit_device_offset.py): BP = BP_model − offset
        self.offset = {"P3": {"sbp": 0.0, "dbp": 0.0}, "P4": {"sbp": 0.0, "dbp": 0.0}}
        if device_offset:
            self.offset = json.loads((d / "device_offset.json").read_text(encoding="utf-8"))["offset_mmHg"]
        self.recent = deque()            # (t_mid, t_end, z) các cửa sổ tốt trong 2 phút gần nhất
        self.pending = []                # lần đo cuff chưa đủ cửa sổ mốc
        self.anchor = None               # mốc đang dùng: dict(t_end, z, sbp, dbp)

    # -- mốc hiệu chuẩn
    def add_cuff(self, sbp, dbp, t_cuff):
        """Ghi nhận 1 lần đo cuff. Mốc được kích hoạt khi có đủ K_ANCHOR cửa sổ PPG tốt trong ±2 phút quanh t_cuff."""
        self.pending.append(dict(t=float(t_cuff), sbp=float(sbp), dbp=float(dbp)))
        self._try_anchor()

    def _try_anchor(self, t_now=None):
        keep = []
        for c in self.pending:
            near = [r for r in self.recent if abs(r[0] - c["t"]) <= MAX_ANCHOR_GAP_S]
            if len(near) >= K_ANCHOR:
                near = sorted(near, key=lambda r: abs(r[0] - c["t"]))[:K_ANCHOR]
                self.anchor = dict(t_end=max(r[1] for r in near), z=np.mean([r[2] for r in near], 0),
                                   sbp=c["sbp"], dbp=c["dbp"], t_cuff=c["t"])
            elif t_now is None or t_now - c["t"] <= MAX_ANCHOR_GAP_S:
                keep.append(c)                       # còn chờ cửa sổ tốt (quá 2 phút thì bỏ lần đo này)
        self.pending = keep

    # -- 1 khối 10 s
    def push_block(self, block, t_start):
        """block: 1250 mẫu PPG thô @125 Hz bắt đầu ở t_start (giây). Trả dict kết quả của cửa sổ này."""
        assert len(block) == BLOCK, f"cần {BLOCK} mẫu @125 Hz"
        t0 = t_start + OFFSET / FS
        t1 = t0 + WIN / FS
        w, q = prep_block(block)
        res = dict(t_start=t0, t_end=t1, sqi_ok=w is not None, **q)
        if w is None:
            res["canh_bao"] = "chất lượng PPG kém: không dự đoán"
            return res
        z = self.enc.run(None, {"ppg": w[None]})[0]                          # (1, S, 64)
        a = self.anchor if self.anchor is not None and self.anchor["t_end"] <= t0 else None
        flags = []
        if a is not None:
            dt = (t0 - a["t_end"]) / 60.0
            za, bpa, has = a["z"], [a["sbp"], a["dbp"]], 1.0
            res.update(mode="P4", dt_min=dt, sbp_anchor=a["sbp"], dbp_anchor=a["dbp"])
            if a["sbp"] > self.sbp_max:
                flags.append(f"cuff SBP {a['sbp']:.0f} > {self.sbp_max:.0f}: ngoài phạm vi model")
            if dt > MAX_DT_MIN:
                flags.append(f"{dt:.0f} phút từ lần hiệu chuẩn: nên đo cuff lại")
            key = "P4_30min" if dt <= 30 else "P4_60min" if dt <= 60 else "P4_once"
        else:
            dt, za, bpa, has, key = 0.0, np.zeros_like(z[0]), [0.0, 0.0], 0.0, "P3"
            res["mode"] = "P3"
            flags.append("chưa hiệu chuẩn: sai số lớn, chỉ tham khảo")
        bp, sg = self.head.run(None, dict(z_t=z, z_a=za[None].astype(np.float32),
                                          bp_a=np.array([bpa], np.float32), dt_min=np.array([dt], np.float32),
                                          has=np.array([has], np.float32)))
        for j, b in enumerate(("sbp", "dbp")):
            c = self.conf[key][b]
            hw = c["q"] if c["method"] == "abs" else c["q"] * float(sg[0, j])
            v = float(bp[0, j]) - self.offset[res["mode"]][b]
            res.update({b: v, f"{b}_lo": v - hw, f"{b}_hi": v + hw, f"{b}_sigma": float(sg[0, j])})
        res["canh_bao"] = "; ".join(flags)
        # cập nhật bộ đệm cửa sổ tốt (sau khi dự đoán -> nhân quả) và thử kích hoạt mốc đang chờ
        self.recent.append(((t0 + t1) / 2, t1, z[0]))
        while self.recent and t1 - self.recent[0][0] > 2 * MAX_ANCHOR_GAP_S:
            self.recent.popleft()
        self._try_anchor(t_now=t1)
        return res


# ------------------------------------------------------------ CLI cho file CSV
def load_csv(path):
    import pandas as pd
    df = pd.read_csv(path)
    df.columns = [c.strip().lower() for c in df.columns]
    pcol = next((c for c in PPG_COLS if c in df), None)
    tcol = next((c for c in TIME_COLS if c in df), None)
    if pcol is None:
        raise SystemExit(f"CSV phải có 1 trong các cột {PPG_COLS}")
    x = df[pcol].interpolate(limit_direction="both").to_numpy(np.float64)
    if tcol is None:
        return df, x, 0.0, FS
    t = df[tcol].to_numpy(np.float64)
    fs = (len(t) - 1) / (t[-1] - t[0])
    d = np.diff(t)
    if d.std() > 0.05 * d.mean():                                   # lệch nhịp -> nội suy lên lưới đều
        x = np.interp(t[0] + np.arange(int((t[-1] - t[0]) * fs) + 1) / fs, t, x)
    return df, x, float(t[0]), fs


def main():
    import pandas as pd
    ap = argparse.ArgumentParser()
    ap.add_argument("--ppg", required=True)
    ap.add_argument("--cuff", default=None)
    ap.add_argument("--cuff-from-ppg", action="store_true", help="lấy lần đo cuff từ cột sbp/dbp trong file PPG")
    ap.add_argument("--model", default="models/n130")
    ap.add_argument("--out", default="ket_qua_bp.csv")
    ap.add_argument("--device-offset", action="store_true",
                    help="trừ offset theo thiết bị trong <model>/device_offset.json (mới fit trên 2 người)")
    args = ap.parse_args()

    df, x, t0, fs = load_csv(args.ppg)
    x = to_125hz(x, fs)
    if args.cuff:
        cuff = pd.read_csv(args.cuff)
    elif args.cuff_from_ppg:
        ch = df[["sbp", "dbp"]].ne(df[["sbp", "dbp"]].shift()).any(axis=1)
        tcol = next(c for c in TIME_COLS if c in df)
        cuff = df.loc[ch, [tcol, "sbp", "dbp"]].rename(columns={tcol: "t"})
    else:
        cuff = pd.DataFrame(columns=["t", "sbp", "dbp"])
    cuff = cuff.sort_values("t").to_numpy(np.float64)

    est = BPEstimator(args.model, device_offset=args.device_offset)
    rows, ci, lat = [], 0, []
    for b in range(len(x) // BLOCK):
        ts = t0 + b * BLOCK / FS
        while ci < len(cuff) and cuff[ci, 0] <= ts + BLOCK / FS:   # lần đo cuff xảy ra trong/trước khối này
            est.add_cuff(cuff[ci, 1], cuff[ci, 2], cuff[ci, 0])
            ci += 1
        tic = time.perf_counter()
        rows.append(est.push_block(x[b * BLOCK:(b + 1) * BLOCK], ts))
        lat.append(time.perf_counter() - tic)
    out = pd.DataFrame(rows)
    num = out.select_dtypes("number").columns
    out[num] = out[num].round(2)
    out.to_csv(args.out, index=False)
    p = out[out["sbp"].notna()] if "sbp" in out else out.iloc[:0]
    print(f"{len(out)} cửa sổ, {len(p)} có dự đoán; độ trễ/khối trung vị {1000 * np.median(lat):.1f} ms")
    if len(p):
        print(f"SBP {p.sbp.median():.1f}, DBP {p.dbp.median():.1f} (trung vị) -> {Path(args.out).resolve()}")


if __name__ == "__main__":
    main()
