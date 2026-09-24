"""
Vi du suy luan tren board (Raspberry Pi / bo nhung tuong tu) bang model PPG-ONLY
(khong dung ECG) calibration-residual da xuat ONNX.

Day la bien the PPG-only cua `PPG-ECG/export_board/board_infer_example.py` -- xem file do
va README.md muc 7 de biet dai y kien truc suy luan. Khac biet chinh so voi ban ECG+PPG:
    - Dau vao CHI can 1 cua so PPG THO 10s @ 125Hz (KHONG can ECG).
    - Khong co PAT (Pulse Arrival Time, can ECG) va HRV tu ECG (rr_*) -- thay vao do dung
      APG a-b-c-d-e ratios (dao ham bac 2 cua PPG, chi bao do cung dong mach), crest-time /
      reflection-index (hinh thai xung mo rong), dac trung pho tan so (dom_freq/
      harmonic_ratio/spectral_entropy) va HRV tu chinh dinh PPG (pp_*) de bu lai thong tin
      mat khi khong co ECG (xem README.md muc 9 va PPG/train_export_model.py).
    - 52 dac trung tin hieu (thay vi 83) + 7 dac trung nhan khau hoc OPTIONAL (giong het
      co che ben ECG+PPG) = 59 dac trung tong (feature_order.json).

Dependency tren board: chi can numpy, scipy, onnxruntime (KHONG can PyTorch/XGBoost):
    pip install numpy scipy onnxruntime

Cach dung:
    1. Copy toan bo thu muc `export_board/` (file .onnx, preprocessing_stats.npz,
       feature_order.json, va file nay) sang board.
    2. Do huyet ap that 1 lan (may do cuff) cho nguoi dung, dien vao CALIB_SBP/CALIB_DBP
       ben duoi, dat HAS_CALIB = True.
    3. Thay ham `read_ppg_window()` bang code doc that tu ADC/cam bien cua ban, tra ve
       ppg_raw dang np.ndarray 1D, dai FS_HZ * WINDOW_SECONDS mau.
    4. Chay: python board_infer_example.py
"""

import json
import os

import numpy as np
from scipy.signal import butter, filtfilt, find_peaks, welch
import onnxruntime as ort

EXPORT_DIR = os.path.dirname(os.path.abspath(__file__))

# np.trapezoid chi co tu NumPy >= 2.0; board co the chay numpy cu hon (VD Raspberry Pi OS
# mac dinh) chi co np.trapz (deprecated tu 2.0 nhung van con). Fallback de tuong thich ca 2.
_trapezoid = getattr(np, "trapezoid", None) or np.trapz

# ==== Diem hieu chuan ca nhan (BAT BUOC de co do chinh xac nhu bao cao trong README) ====
# Do 1 lan bang may do huyet ap cuff chuan, dien vao day truoc khi dung san pham that.
HAS_CALIB = False
CALIB_SBP = None   # VD: 118.0
CALIB_DBP = None   # VD: 76.0


# ---------------------------------------------------------------------------
# Tien xu ly + trich dac trung -- PHAI khop chinh xac voi luc train
# (xem PPG/train_export_model.py)
# ---------------------------------------------------------------------------

def butter_bandpass_filter(x, lowcut, highcut, fs, order=4):
    x = np.asarray(x, dtype=np.float64)
    nyq = 0.5 * fs
    b, a = butter(order, [lowcut / nyq, highcut / nyq], btype="band")
    return filtfilt(b, a, x)


def preprocess_ppg(ppg, fs):
    return butter_bandpass_filter(ppg, 0.5, 8.0, fs=fs).astype(np.float32)


def zero_crossing_rate(x):
    x = np.asarray(x)
    if x.size < 2:
        return 0.0
    return float(np.mean(np.diff(np.signbit(x)).astype(np.float32)))


def detect_ppg_peaks(ppg, fs):
    distance = int(0.3 * fs)
    height = np.mean(ppg) + 0.3 * np.std(ppg)
    peaks, _ = find_peaks(ppg, distance=distance, height=height)
    return peaks


def compute_hr_from_peaks(peaks, fs):
    if len(peaks) < 2:
        return np.nan
    rr = np.diff(peaks) / fs
    if np.any(rr <= 0):
        return np.nan
    return float(60.0 / np.mean(rr))


def normalize_01(x):
    x = np.asarray(x, dtype=np.float32)
    if x.size == 0:
        return x
    mn, mx = float(np.min(x)), float(np.max(x))
    if mx - mn < 1e-6:
        return np.zeros_like(x)
    return (x - mn) / (mx - mn)


def pulse_width_at_level(pulse, level=0.5):
    x = normalize_01(pulse)
    idx = np.where(x >= level)[0]
    if idx.size < 2:
        return np.nan
    return float(idx[-1] - idx[0])


def _safe_mean(a):
    a = np.asarray(a, dtype=np.float32)
    return float(np.nanmean(a)) if a.size and np.any(np.isfinite(a)) else np.nan


def extract_ppg_morphology(ppg, fs):
    ppeaks = detect_ppg_peaks(ppg, fs)
    hr_ppg = compute_hr_from_peaks(ppeaks, fs)
    empty = {"hr_ppg": hr_ppg, "pw25": np.nan, "pw50": np.nan, "pw75": np.nan,
             "area_mean": np.nan, "slope_up_mean": np.nan}
    if len(ppeaks) < 2:
        return empty
    pulses = [ppg[int(ppeaks[i]):int(ppeaks[i + 1])]
              for i in range(len(ppeaks) - 1) if ppeaks[i + 1] - ppeaks[i] > 5]
    if not pulses:
        return empty
    pw25, pw50, pw75, areas, slopes = [], [], [], [], []
    for pulse in pulses:
        pw25.append(pulse_width_at_level(pulse, 0.25) / fs)
        pw50.append(pulse_width_at_level(pulse, 0.50) / fs)
        pw75.append(pulse_width_at_level(pulse, 0.75) / fs)
        x_norm = normalize_01(pulse)
        areas.append(float(_trapezoid(x_norm)))
        if len(x_norm) > 3:
            slopes.append(float(np.max(np.gradient(x_norm))))
    return {"hr_ppg": hr_ppg, "pw25": _safe_mean(pw25), "pw50": _safe_mean(pw50),
            "pw75": _safe_mean(pw75), "area_mean": _safe_mean(areas),
            "slope_up_mean": _safe_mean(slopes)}


def extract_ppg_morphology_ext(ppg, fs):
    """Crest time (chan xung -> dinh tam thu) va reflection index (bien do song phan xa
    nua sau chu ky, chuan hoa theo bien do dinh) -- 2 dac trung hinh thai kinh dien khi
    khong co ECG."""
    ppeaks = detect_ppg_peaks(ppg, fs)
    empty = {"crest_time_mean": np.nan, "crest_time_ratio_mean": np.nan, "reflection_idx_mean": np.nan}
    if len(ppeaks) < 2:
        return empty
    crest_times, crest_ratios, refl_idxs = [], [], []
    for i in range(len(ppeaks) - 1):
        s, e = int(ppeaks[i]), int(ppeaks[i + 1])
        if e - s < 10:
            continue
        seg = ppg[s:e]
        foot_rel = int(np.argmin(seg))
        period = e - s
        if period - foot_rel <= 0:
            continue
        crest_time = (period - foot_rel) / fs
        crest_times.append(crest_time)
        crest_ratios.append(crest_time / (period / fs))
        tail = seg[foot_rel:]
        if len(tail) > 5:
            tail_norm = normalize_01(tail)
            late = tail_norm[int(len(tail_norm) * 0.5):]
            if late.size:
                refl_idxs.append(float(np.max(late)))
    return {"crest_time_mean": _safe_mean(crest_times),
            "crest_time_ratio_mean": _safe_mean(crest_ratios),
            "reflection_idx_mean": _safe_mean(refl_idxs)}


def compute_apg_ratios(ppg, fs):
    """Dao ham bac 2 cua PPG (APG/SDPTG) co dang song a-b-c-d-e (Takazawa et al.) --
    b/a, c/a, d/a, e/a la chi bao do cung dong mach kinh dien, thay the cho PAT khi
    khong co ECG."""
    ppeaks = detect_ppg_peaks(ppg, fs)
    empty = {"apg_ba": np.nan, "apg_ca": np.nan, "apg_da": np.nan, "apg_ea": np.nan}
    if len(ppeaks) < 2:
        return empty
    dppg = np.gradient(ppg)
    d2ppg = np.gradient(dppg)
    ratios = {"b": [], "c": [], "d": [], "e": []}
    labels = ['a', 'b', 'c', 'd', 'e']
    for i in range(len(ppeaks) - 1):
        s, e = int(ppeaks[i]), int(ppeaks[i + 1])
        if e - s < 10:
            continue
        seg = ppg[s:e]
        foot_rel = int(np.argmin(seg))
        foot = s + foot_rel
        seg2 = d2ppg[foot:e]
        if len(seg2) < 8:
            continue
        pk_pos, _ = find_peaks(seg2)
        pk_neg, _ = find_peaks(-seg2)
        events = sorted([(int(idx), 1, float(seg2[idx])) for idx in pk_pos] +
                         [(int(idx), -1, float(seg2[idx])) for idx in pk_neg])
        if not events:
            continue
        start_i = next((k for k, ev in enumerate(events) if ev[1] == 1), None)
        if start_i is None:
            continue
        seq = events[start_i:start_i + 5]
        if len(seq) < 2:
            continue
        vals = [ev[2] for ev in seq]
        a_val = vals[0]
        if abs(a_val) < 1e-6:
            continue
        for lbl, v in zip(labels[1:1 + len(vals) - 1], vals[1:]):
            ratios[lbl].append(v / a_val)
    return {"apg_ba": _safe_mean(ratios["b"]), "apg_ca": _safe_mean(ratios["c"]),
            "apg_da": _safe_mean(ratios["d"]), "apg_ea": _safe_mean(ratios["e"])}


def compute_spectral_features(ppg, fs):
    f, psd = welch(ppg, fs=fs, nperseg=min(256, len(ppg)))
    if psd.sum() <= 0 or not np.isfinite(psd.sum()):
        return {"dom_freq": np.nan, "harmonic_ratio": np.nan, "spectral_entropy": np.nan}
    dom_idx = int(np.argmax(psd))
    dom_freq = float(f[dom_idx])
    band = 0.15
    def band_energy(center):
        m = (f >= center - band) & (f <= center + band)
        return float(psd[m].sum()) if m.any() else 0.0
    e1 = band_energy(dom_freq)
    e2 = band_energy(2 * dom_freq)
    harmonic_ratio = e2 / e1 if e1 > 1e-9 else np.nan
    p = psd / psd.sum()
    p = p[p > 0]
    spectral_entropy = float(-np.sum(p * np.log(p)) / np.log(len(p))) if len(p) > 1 else np.nan
    return {"dom_freq": dom_freq, "harmonic_ratio": harmonic_ratio, "spectral_entropy": spectral_entropy}


def compute_ppg_hrv_features(ppg, fs):
    ppeaks = detect_ppg_peaks(ppg, fs)
    if len(ppeaks) < 3:
        return {"pp_mean": np.nan, "pp_std": np.nan, "pp_rmssd": np.nan}
    pp = np.diff(ppeaks) / fs
    pp = pp[(pp > 0.2) & (pp < 2.5)]
    if len(pp) < 2:
        return {"pp_mean": np.nan, "pp_std": np.nan, "pp_rmssd": np.nan}
    pp_mean = float(np.mean(pp)); pp_std = float(np.std(pp))
    pp_rmssd = float(np.sqrt(np.mean(np.diff(pp) ** 2))) if len(pp) > 2 else np.nan
    return {"pp_mean": pp_mean, "pp_std": pp_std, "pp_rmssd": pp_rmssd}


def extract_handcrafted_for_sample(ppg_f, fs):
    ppg = np.asarray(ppg_f, dtype=np.float32)
    dppg = np.gradient(ppg)
    d2ppg = np.gradient(dppg)

    def stats_block(x):
        x = np.asarray(x, dtype=np.float32)
        return [float(np.mean(x)), float(np.std(x)), float(np.max(x)), float(np.min(x)),
                float(np.percentile(x, 25)), float(np.percentile(x, 50)), float(np.percentile(x, 75)),
                float(np.mean(x ** 2)), float(np.mean(np.abs(x))), float(np.ptp(x)),
                zero_crossing_rate(x)]

    feats = stats_block(ppg) + stats_block(dppg) + stats_block(d2ppg)
    apg = compute_apg_ratios(ppg, fs)
    morph = extract_ppg_morphology(ppg, fs)
    morph_ext = extract_ppg_morphology_ext(ppg, fs)
    hrv = compute_ppg_hrv_features(ppg, fs)
    spec = compute_spectral_features(ppg, fs)
    feats += [apg["apg_ba"], apg["apg_ca"], apg["apg_da"], apg["apg_ea"]]
    feats += [morph["hr_ppg"], morph["pw25"], morph["pw50"], morph["pw75"],
              morph["area_mean"], morph["slope_up_mean"]]
    feats += [morph_ext["crest_time_mean"], morph_ext["crest_time_ratio_mean"], morph_ext["reflection_idx_mean"]]
    feats += [hrv["pp_mean"], hrv["pp_std"], hrv["pp_rmssd"]]
    feats += [spec["dom_freq"], spec["harmonic_ratio"], spec["spectral_entropy"]]
    return np.asarray(feats, dtype=np.float32)


def _gender_to_float(gender):
    """gender: 'M'/'F' (khong phan biet hoa/thuong) hoac None. Tra ve 1.0/0.0/nan."""
    if gender is None:
        return np.nan
    s = str(gender).strip().upper()
    if s == "M":
        return 1.0
    if s == "F":
        return 0.0
    return np.nan


def extract_demo_features(stats, age=None, gender=None, bmi=None, height=None, weight=None):
    """7 dac trung nhan khau hoc, chuan hoa bang thong so da luu (preprocessing_stats.npz).
    Tham so nao khong co (None) se tu dong duoc coi la "thieu" (has_age/has_body=0), giong
    het cach xu ly du lieu thieu luc train."""
    age_v = np.nan if age is None else float(age)
    gender_v = _gender_to_float(gender)
    bmi_v = np.nan if bmi is None else float(bmi)
    height_v = np.nan if height is None else float(height)
    weight_v = np.nan if weight is None else float(weight)

    out = np.zeros(7, dtype=np.float32)
    has_age = np.isfinite(age_v) and np.isfinite(gender_v)
    has_body = np.isfinite(bmi_v) and np.isfinite(height_v) and np.isfinite(weight_v)
    if has_age:
        out[0] = (age_v - stats["demo_age_mu"]) / stats["demo_age_sd"]
        out[1] = 1.0
        out[2] = gender_v
    if has_body:
        out[3] = (bmi_v - stats["demo_bmi_mu"]) / stats["demo_bmi_sd"]
        out[4] = (height_v - stats["demo_height_mu"]) / stats["demo_height_sd"]
        out[5] = (weight_v - stats["demo_weight_mu"]) / stats["demo_weight_sd"]
        out[6] = 1.0
    return out


# ---------------------------------------------------------------------------
# Predictor: nap model + stats, chay suy luan cho 1 cua so 10s
# ---------------------------------------------------------------------------

class PPGOnlyCalibResidualBPPredictor:
    """Du doan SBP/DBP tu 1 cua so PPG (KHONG can ECG) bang mo hinh calibration-residual.

    Neu khoi tao/nap file that bai (thieu file, sai dinh dang...) se nem loi ngay trong
    __init__ thay vi that bai am tham luc predict().
    """

    def __init__(self, export_dir=EXPORT_DIR):
        feat_order_path = os.path.join(export_dir, "feature_order.json")
        stats_path = os.path.join(export_dir, "preprocessing_stats.npz")
        sbp_onnx_path = os.path.join(export_dir, "sbp_delta_model.onnx")
        dbp_onnx_path = os.path.join(export_dir, "dbp_delta_model.onnx")
        for p in (feat_order_path, stats_path, sbp_onnx_path, dbp_onnx_path):
            if not os.path.isfile(p):
                raise FileNotFoundError(
                    f"Thieu file can thiet: {p}. Hay chay PPG/train_export_model.py truoc, "
                    f"hoac kiem tra da copy du 4 file (2 .onnx + stats.npz + feature_order.json) "
                    f"vao thu muc nay chua."
                )

        with open(feat_order_path, encoding="utf-8") as f:
            meta = json.load(f)
        self.feature_names = meta["feature_names"]
        self.n_feature = int(meta["n_feature"])
        self.fs = float(meta["fs_hz"])
        self.window_seconds = float(meta["window_seconds"])
        self.expected_len = int(round(self.fs * self.window_seconds))

        stats = np.load(stats_path)
        self.feat_med = stats["feat_med"].astype(np.float32)
        self.feat_mu = stats["feat_mu"].astype(np.float32)
        self.feat_std = stats["feat_std"].astype(np.float32)
        self.calib_sbp_mu = float(stats["calib_sbp_mu"])
        self.calib_sbp_sd = float(stats["calib_sbp_sd"])
        self.calib_dbp_mu = float(stats["calib_dbp_mu"])
        self.calib_dbp_sd = float(stats["calib_dbp_sd"])
        # n_demo_feature > 0 <=> model production hien tai can them 7 dac trung nhan khau
        # hoc (age_z, has_age, gender, bmi_z, height_z, weight_z, has_body) ngoai 52 dac
        # trung tin hieu -- kiem tra qua feature_order.json thay vi hard-code, de script
        # nay van chay dung neu so dac trung tin hieu thay doi trong ban export sau.
        self.n_demo_feature = self.n_feature - self.feat_med.shape[0]
        if self.n_demo_feature not in (0, 7):
            raise ValueError(
                f"preprocessing_stats.npz ({self.feat_med.shape[0]} dac trung tin hieu) khong "
                f"khop feature_order.json ({self.n_feature} dac trung, ky vong +0 hoac +7 nhan "
                f"khau hoc) -- 2 file co the tu 2 lan export khac nhau, hay export lai dong bo."
            )
        self._demo_stats = stats if self.n_demo_feature == 7 else None

        self.sess_sbp = ort.InferenceSession(sbp_onnx_path, providers=["CPUExecutionProvider"])
        self.sess_dbp = ort.InferenceSession(dbp_onnx_path, providers=["CPUExecutionProvider"])
        self._input_name_sbp = self.sess_sbp.get_inputs()[0].name
        self._input_name_dbp = self.sess_dbp.get_inputs()[0].name

    def _check_raw_signal(self, x, name):
        x = np.asarray(x, dtype=np.float64).reshape(-1)
        if x.size != self.expected_len:
            raise ValueError(
                f"{name}: do dai {x.size} mau, can dung {self.expected_len} mau "
                f"({self.window_seconds:.0f}s @ {self.fs:.0f}Hz). Kiem tra lai cau hinh ADC/buffer."
            )
        if not np.all(np.isfinite(x)):
            raise ValueError(f"{name}: chua gia tri NaN/Inf -- kiem tra ket noi cam bien/dien cuc.")
        if np.ptp(x) < 1e-6:
            raise ValueError(
                f"{name}: tin hieu phang (khong doi, ptp~0) -- cam bien co the bi long/mat tiep xuc."
            )
        return x

    def _resolve_calibration_point(self, has_calib, calib_sbp, calib_dbp):
        """Tra ve (sbp_calib, dbp_calib) dung lam moc de cong delta vao.

        Neu khong co hieu chuan ca nhan -> roi ve trung binh dan so cua tap train
        (che do "population-only"): van chay duoc nhung do chinh xac kem hon DANG KE,
        xem muc "Gioi han" trong README.md o thu muc goc repo.
        """
        if not has_calib:
            return self.calib_sbp_mu, self.calib_dbp_mu
        if calib_sbp is None or calib_dbp is None:
            raise ValueError("has_calib=True nhung calib_sbp/calib_dbp la None.")
        calib_sbp = float(calib_sbp)
        calib_dbp = float(calib_dbp)
        if not (70.0 <= calib_sbp <= 250.0):
            raise ValueError(f"calib_sbp={calib_sbp} ngoai khoang sinh ly hop le (70-250 mmHg).")
        if not (40.0 <= calib_dbp <= 150.0):
            raise ValueError(f"calib_dbp={calib_dbp} ngoai khoang sinh ly hop le (40-150 mmHg).")
        if calib_dbp >= calib_sbp:
            raise ValueError(
                f"calib_dbp ({calib_dbp}) >= calib_sbp ({calib_sbp}) -- co the da nhap "
                f"nham thu tu 2 gia tri."
            )
        return calib_sbp, calib_dbp

    def predict(self, ppg_raw, has_calib=False, calib_sbp=None, calib_dbp=None,
                age=None, gender=None, bmi=None, height=None, weight=None):
        """ppg_raw: np.ndarray 1D THO (chua loc), dai fs*window_seconds mau.
        age/gender/bmi/height/weight: OPTIONAL, chi dung neu model production can them dac
        trung nhan khau hoc (self.n_demo_feature==7) -- truyen None neu khong co.

        Tra ve dict {"sbp": float, "dbp": float, "has_calib": bool}. Nem ValueError/
        FileNotFoundError neu du lieu dau vao khong hop le (xem cac ham _check_*).
        """
        ppg_raw = self._check_raw_signal(ppg_raw, "PPG")

        # Buoc "hieu chinh" tin hieu -- BAT BUOC, model duoc train tren tin hieu da loc.
        ppg_f = preprocess_ppg(ppg_raw, self.fs)

        feats_raw = extract_handcrafted_for_sample(ppg_f, self.fs)
        imp = np.where(np.isfinite(feats_raw), feats_raw, self.feat_med)
        feats_norm = ((imp - self.feat_mu) / self.feat_std).astype(np.float32)

        if self.n_demo_feature == 7:
            demo_norm = extract_demo_features(self._demo_stats, age=age, gender=gender,
                                               bmi=bmi, height=height, weight=weight)
            feats_norm = np.concatenate([feats_norm, demo_norm])
        feats_norm = feats_norm[None, :]

        calib_sbp_v, calib_dbp_v = self._resolve_calibration_point(has_calib, calib_sbp, calib_dbp)

        delta_sbp = float(self.sess_sbp.run(None, {self._input_name_sbp: feats_norm})[0].reshape(-1)[0])
        delta_dbp = float(self.sess_dbp.run(None, {self._input_name_dbp: feats_norm})[0].reshape(-1)[0])

        sbp_pred = calib_sbp_v + delta_sbp
        dbp_pred = calib_dbp_v + delta_dbp
        sbp_pred = float(np.clip(sbp_pred, 40.0, 300.0))
        dbp_pred = float(np.clip(dbp_pred, 20.0, 200.0))
        if dbp_pred >= sbp_pred:
            dbp_pred = sbp_pred - 5.0

        return {"sbp": sbp_pred, "dbp": dbp_pred, "has_calib": bool(has_calib)}


def read_ppg_window(fs_hz, window_seconds):
    """THAY THE bang code doc that tu ADC/cam bien tren board. O day chi tra ve du lieu gia
    lap de script chay doc lap duoc (KHONG dung de suy luan that)."""
    n = int(fs_hz * window_seconds)
    t = np.arange(n) / fs_hz
    ppg = np.sin(2 * np.pi * 1.2 * t - 0.3) + 0.05 * np.random.randn(n)
    return ppg.astype(np.float32)


if __name__ == "__main__":
    predictor = PPGOnlyCalibResidualBPPredictor()
    ppg_raw = read_ppg_window(predictor.fs, predictor.window_seconds)
    result = predictor.predict(ppg_raw, has_calib=HAS_CALIB,
                                calib_sbp=CALIB_SBP, calib_dbp=CALIB_DBP)
    print(f"Du doan: SBP={result['sbp']:.1f} mmHg  DBP={result['dbp']:.1f} mmHg  "
          f"(has_calib={result['has_calib']})")
