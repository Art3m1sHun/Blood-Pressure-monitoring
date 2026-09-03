"""
Vi du suy luan tren board (Raspberry Pi / bo nhung tuong tu) bang model BP
calibration-residual da xuat ONNX.

Dependency tren board: chi can numpy, scipy, onnxruntime (KHONG can PyTorch/XGBoost):
    pip install numpy scipy onnxruntime

Kien truc suy luan (xem README.md o thu muc goc de biet chi tiet/ly do):
    1. Doc 1 cua so tin hieu ECG + PPG THO, dai 10s, tan so lay mau 125Hz (1250 mau).
    2. Loc bang thong (hieu chinh) - day la buoc BAT BUOC, model duoc train tren tin
       hieu DA LOC, khong phai tin hieu tho:
         ECG: bandpass 0.5 - 40 Hz
         PPG: bandpass 0.5 - 8  Hz
    3. Trich 83 dac trung thu cong tu tin hieu da loc (thong ke bien do, dao ham bac 1/2,
       PAT, hinh thai xung PPG, HRV) - KHONG dung waveform tho, KHONG dung thong tin
       nhan khau hoc (tuoi/gioi tinh/BMI...).
    4. Chuan hoa dac trung (median-impute + z-score) bang thong so da luu san
       (preprocessing_stats.npz).
    5. Dua dac trung da chuan hoa qua 2 model ONNX (sbp_delta_model.onnx,
       dbp_delta_model.onnx) -> ra "phan chenh lech" (delta) so voi diem hieu chuan.
    6. BP_du_doan = BP_hieu_chuan_ca_nhan + delta_du_doan.
       - "BP hieu chuan" la 1 lan do huyet ap THAT (bang may do cuff y te) cho tung
         nguoi dung, nhap 1 lan khi bat dau su dung thiet bi.
       - Neu KHONG co diem hieu chuan (HAS_CALIB=False), model se fallback ve che do
         "population-only" (dung trung binh dan so lam moc) - do chinh xac se kem hon
         RAT NHIEU (xem gioi han trong README.md), khong khuyen nghi dung san pham that
         ma khong hieu chuan.

Cach dung:
    1. Copy toan bo thu muc `export_board/` (file .onnx, preprocessing_stats.npz,
       feature_order.json, va file nay) sang board.
    2. Do huyet ap that 1 lan (may do cuff) cho nguoi dung, dien vao CALIB_SBP/CALIB_DBP
       ben duoi, dat HAS_CALIB = True.
    3. Thay ham `read_ecg_ppg_window()` bang code doc that tu ADC/cam bien cua ban, tra
       ve (ecg_raw, ppg_raw) dang np.ndarray 1D, dai FS_HZ * WINDOW_SECONDS mau moi mang.
    4. Chay: python board_infer_example.py
"""

import json
import os

import numpy as np
from scipy.signal import butter, filtfilt, find_peaks
import onnxruntime as ort

# Standalone-script default only (bp_infer_service.py always passes an
# explicit export_dir, resolved via BP_MODEL_DIR -- see resolve_model_dir()
# there). model_ai/ itself holds no .onnx files, only per-model subdirs.
EXPORT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "PPG-ECG-model")

# np.trapezoid chi co tu NumPy >= 2.0; board co the chay numpy cu hon (VD Raspberry Pi
# OS mac dinh) chi co np.trapz (deprecated tu 2.0 nhung van con). Fallback de tuong thich
# ca 2 phia.
_trapezoid = getattr(np, "trapezoid", None) or np.trapz

# ==== Diem hieu chuan ca nhan (BAT BUOC de co do chinh xac nhu bao cao trong README) ====
# Do 1 lan bang may do huyet ap cuff chuan, dien vao day truoc khi dung san pham that.
HAS_CALIB = False
CALIB_SBP = None   # VD: 118.0
CALIB_DBP = None   # VD: 76.0


# ---------------------------------------------------------------------------
# Tien xu ly + trich dac trung -- PHAI khop chinh xac voi luc train
# (xem export_final_model.py / ECG_PPG_Calibrated_Model_FINAL.ipynb)
# ---------------------------------------------------------------------------

def butter_bandpass_filter(x, lowcut, highcut, fs, order=4):
    x = np.asarray(x, dtype=np.float64)
    nyq = 0.5 * fs
    b, a = butter(order, [lowcut / nyq, highcut / nyq], btype="band")
    return filtfilt(b, a, x)


def preprocess_signals(ecg, ppg, fs):
    ecg_f = butter_bandpass_filter(ecg, 0.5, 40.0, fs=fs)
    ppg_f = butter_bandpass_filter(ppg, 0.5, 8.0, fs=fs)
    return ecg_f.astype(np.float32), ppg_f.astype(np.float32)


def zero_crossing_rate(x):
    x = np.asarray(x)
    if x.size < 2:
        return 0.0
    return float(np.mean(np.diff(np.signbit(x)).astype(np.float32)))


def detect_rpeaks(ecg, fs):
    distance = int(0.3 * fs)
    height = np.mean(ecg) + 0.5 * np.std(ecg)
    peaks, _ = find_peaks(ecg, distance=distance, height=height)
    return peaks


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


def compute_pat_features(ecg, ppg, fs):
    rpeaks = detect_rpeaks(ecg, fs)
    ppeaks = detect_ppg_peaks(ppg, fs)
    pats = []
    j = 0
    for pp in ppeaks:
        while j + 1 < len(rpeaks) and rpeaks[j + 1] < pp:
            j += 1
        if j < len(rpeaks) and rpeaks[j] < pp:
            pats.append((pp - rpeaks[j]) / fs)
    if not pats:
        return {"pat_mean": np.nan, "pat_std": np.nan, "pat_median": np.nan, "num_pat": 0.0}
    pats = np.asarray(pats, dtype=np.float32)
    return {"pat_mean": float(np.mean(pats)), "pat_std": float(np.std(pats)),
            "pat_median": float(np.median(pats)), "num_pat": float(len(pats))}


def normalize_01(x):
    x = np.asarray(x, dtype=np.float32)
    if x.size == 0:
        return x
    mn, mx = float(np.min(x)), float(np.max(x))
    if mx - mn < 1e-6:
        return np.zeros_like(x)
    return (x - mn) / (mx - mn)


def pulse_width_at_level(pulse, level, fs):
    x = normalize_01(pulse)
    idx = np.where(x >= level)[0]
    if idx.size < 2:
        return np.nan
    return float(idx[-1] - idx[0]) / fs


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

    def safe_mean(arr):
        arr = np.asarray(arr, dtype=np.float32)
        return float(np.nanmean(arr)) if arr.size and np.any(np.isfinite(arr)) else np.nan

    pw25, pw50, pw75, areas, slopes = [], [], [], [], []
    for pulse in pulses:
        pw25.append(pulse_width_at_level(pulse, 0.25, fs))
        pw50.append(pulse_width_at_level(pulse, 0.50, fs))
        pw75.append(pulse_width_at_level(pulse, 0.75, fs))
        x_norm = normalize_01(pulse)
        areas.append(float(_trapezoid(x_norm)))
        if len(x_norm) > 3:
            slopes.append(float(np.max(np.gradient(x_norm))))
    return {"hr_ppg": hr_ppg, "pw25": safe_mean(pw25), "pw50": safe_mean(pw50),
            "pw75": safe_mean(pw75), "area_mean": safe_mean(areas),
            "slope_up_mean": safe_mean(slopes)}


def compute_hrv_features(ecg, ppg, fs):
    rpeaks = detect_rpeaks(ecg, fs)
    ppeaks = detect_ppg_peaks(ppg, fs)

    def rr_stats(peaks):
        if len(peaks) < 3:
            return np.nan, np.nan, np.nan, np.nan
        rr = np.diff(peaks) / fs
        rr = rr[(rr > 0.2) & (rr < 2.5)]
        if len(rr) < 2:
            return np.nan, np.nan, np.nan, np.nan
        rr_mean = float(np.mean(rr))
        rr_std = float(np.std(rr))
        rmssd = float(np.sqrt(np.mean(np.diff(rr) ** 2))) if len(rr) > 2 else np.nan
        cv = rr_std / rr_mean if rr_mean > 1e-6 else np.nan
        return rr_mean, rr_std, rmssd, cv

    rr_mean, rr_std, rmssd, rr_cv = rr_stats(rpeaks)
    pp_mean, pp_std, pp_rmssd, _ = rr_stats(ppeaks)
    return {"rr_mean": rr_mean, "rr_std": rr_std, "rmssd": rmssd, "rr_cv": rr_cv,
            "pp_mean": pp_mean, "pp_std": pp_std, "pp_rmssd": pp_rmssd}


# The exact, ordered feature list extract_handcrafted_for_sample() below
# produces. Generated from the same building blocks as that function (rather
# than transcribed by hand) so the two cannot silently drift apart.
_STATS_SUFFIXES = ("mean", "std", "max", "min", "p25", "p50", "p75", "msq", "mabs", "ptp", "zcr")


def _stats_feature_names(prefix):
    return [f"{prefix}_{suffix}" for suffix in _STATS_SUFFIXES]


SUPPORTED_FEATURE_NAMES = (
    _stats_feature_names("ecg")
    + _stats_feature_names("ppg")
    + _stats_feature_names("decg")
    + _stats_feature_names("dppg")
    + _stats_feature_names("d2ecg")
    + _stats_feature_names("d2ppg")
    + [
        "pat_mean", "pat_std", "pat_median", "num_pat",
        "hr_ppg", "pw25", "pw50", "pw75", "area_mean", "slope_up_mean",
        "rr_mean", "rr_std", "rmssd", "rr_cv",
        "pp_mean", "pp_std", "pp_rmssd",
    ]
)


def extract_handcrafted_for_sample(ecg_f, ppg_f, fs):
    ecg = np.asarray(ecg_f, dtype=np.float32)
    ppg = np.asarray(ppg_f, dtype=np.float32)
    decg = np.gradient(ecg)
    dppg = np.gradient(ppg)
    d2ecg = np.gradient(decg)
    d2ppg = np.gradient(dppg)

    def stats_block(x):
        x = np.asarray(x, dtype=np.float32)
        return [float(np.mean(x)), float(np.std(x)), float(np.max(x)), float(np.min(x)),
                float(np.percentile(x, 25)), float(np.percentile(x, 50)), float(np.percentile(x, 75)),
                float(np.mean(x ** 2)), float(np.mean(np.abs(x))), float(np.ptp(x)),
                zero_crossing_rate(x)]

    feats = (stats_block(ecg) + stats_block(ppg) + stats_block(decg) + stats_block(dppg) +
              stats_block(d2ecg) + stats_block(d2ppg))
    pat = compute_pat_features(ecg, ppg, fs)
    morph = extract_ppg_morphology(ppg, fs)
    hrv = compute_hrv_features(ecg, ppg, fs)
    feats += [pat["pat_mean"], pat["pat_std"], pat["pat_median"], pat["num_pat"],
              morph["hr_ppg"], morph["pw25"], morph["pw50"], morph["pw75"],
              morph["area_mean"], morph["slope_up_mean"],
              hrv["rr_mean"], hrv["rr_std"], hrv["rmssd"], hrv["rr_cv"],
              hrv["pp_mean"], hrv["pp_std"], hrv["pp_rmssd"]]
    return np.asarray(feats, dtype=np.float32)


# ---------------------------------------------------------------------------
# Predictor: nap model + stats, chay suy luan cho 1 cua so 10s
# ---------------------------------------------------------------------------

class CalibResidualBPPredictor:
    """Du doan SBP/DBP tu 1 cua so ECG+PPG bang mo hinh calibration-residual.

    Neu khoi tao/nap file that bai (thieu file, sai dinh dang...) se nem loi ngay
    trong __init__ thay vi that bai am tham luc predict().
    """

    def __init__(self, export_dir=EXPORT_DIR):
        feat_order_path = os.path.join(export_dir, "feature_order.json")
        stats_path = os.path.join(export_dir, "preprocessing_stats.npz")
        sbp_onnx_path = os.path.join(export_dir, "sbp_delta_model.onnx")
        dbp_onnx_path = os.path.join(export_dir, "dbp_delta_model.onnx")
        for p in (feat_order_path, stats_path, sbp_onnx_path, dbp_onnx_path):
            if not os.path.isfile(p):
                raise FileNotFoundError(
                    f"Thieu file can thiet: {p}. Hay chay export_final_model.py truoc, "
                    f"hoac kiem tra da copy du 4 file (2 .onnx + stats.npz + feature_order.json) "
                    f"vao thu muc nay chua."
                )

        with open(feat_order_path, encoding="utf-8") as f:
            meta = json.load(f)
        self.feature_names = meta["feature_names"]
        self.n_feature = int(meta["n_feature"])
        self.fs = float(meta["fs_hz"])
        self.window_seconds = float(meta["window_seconds"])

        # extract_handcrafted_for_sample() below always computes the fixed
        # ECG+PPG feature set (SUPPORTED_FEATURE_NAMES) -- it does not branch
        # on feature_order.json. A model exported with a different feature
        # set (e.g. a PPG-only model with APG/spectral/demographic features)
        # would silently be fed the wrong vector and return a confident,
        # meaningless number. Fail here instead, in __init__, per this
        # class's own contract above.
        if list(self.feature_names) != SUPPORTED_FEATURE_NAMES:
            raise NotImplementedError(
                f"{export_dir}: feature_order.json mo ta {self.n_feature} dac trung "
                f"('{meta.get('input', '?')}') ma extract_handcrafted_for_sample() "
                f"trong board_infer_example.py khong tinh duoc -- ham do chi tinh dung "
                f"bo {len(SUPPORTED_FEATURE_NAMES)} dac trung ECG+PPG. Model nay can mot "
                f"bo trich dac trung rieng, chua duoc trien khai."
            )
        self.expected_len = int(round(self.fs * self.window_seconds))

        stats = np.load(stats_path)
        self.feat_med = stats["feat_med"].astype(np.float32)
        self.feat_mu = stats["feat_mu"].astype(np.float32)
        self.feat_std = stats["feat_std"].astype(np.float32)
        self.calib_sbp_mu = float(stats["calib_sbp_mu"])
        self.calib_sbp_sd = float(stats["calib_sbp_sd"])
        self.calib_dbp_mu = float(stats["calib_dbp_mu"])
        self.calib_dbp_sd = float(stats["calib_dbp_sd"])
        if self.feat_med.shape[0] != self.n_feature:
            raise ValueError(
                f"preprocessing_stats.npz ({self.feat_med.shape[0]} dac trung) khong khop "
                f"feature_order.json ({self.n_feature} dac trung) -- 2 file co the tu 2 lan "
                f"export khac nhau, hay export lai dong bo."
            )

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
        # Kiem tra diem hieu chuan nam trong khoang sinh ly hop le -- nhap sai (VD go
        # nham don vi, dao thu tu SBP/DBP) se lam lech TOAN BO du doan ve sau, nen bat
        # loi ngay thay vi im lang cho ra ket qua sai.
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

    def predict(self, ecg_raw, ppg_raw, has_calib=False, calib_sbp=None, calib_dbp=None):
        """ecg_raw, ppg_raw: np.ndarray 1D THO (chua loc), dai fs*window_seconds mau.

        Tra ve dict {"sbp": float, "dbp": float, "has_calib": bool}. Nem ValueError/
        FileNotFoundError neu du lieu dau vao khong hop le (xem cac ham _check_*).
        """
        ecg_raw = self._check_raw_signal(ecg_raw, "ECG")
        ppg_raw = self._check_raw_signal(ppg_raw, "PPG")

        # Buoc "hieu chinh" tin hieu -- BAT BUOC, model duoc train tren tin hieu da loc.
        ecg_f, ppg_f = preprocess_signals(ecg_raw, ppg_raw, self.fs)

        feats_raw = extract_handcrafted_for_sample(ecg_f, ppg_f, self.fs)
        imp = np.where(np.isfinite(feats_raw), feats_raw, self.feat_med)
        feats_norm = ((imp - self.feat_mu) / self.feat_std).astype(np.float32)[None, :]

        calib_sbp_v, calib_dbp_v = self._resolve_calibration_point(has_calib, calib_sbp, calib_dbp)

        delta_sbp = float(self.sess_sbp.run(None, {self._input_name_sbp: feats_norm})[0].reshape(-1)[0])
        delta_dbp = float(self.sess_dbp.run(None, {self._input_name_dbp: feats_norm})[0].reshape(-1)[0])

        sbp_pred = calib_sbp_v + delta_sbp
        dbp_pred = calib_dbp_v + delta_dbp
        # Kep ve khoang sinh ly hop le, phong truong hop dac trung bat thuong khien
        # model ngoai suy ra gia tri vo ly (VD am, hoac qua 300 mmHg).
        sbp_pred = float(np.clip(sbp_pred, 40.0, 300.0))
        dbp_pred = float(np.clip(dbp_pred, 20.0, 200.0))
        if dbp_pred >= sbp_pred:
            # An toan: dam bao SBP > DBP mot cach hop ly ve mat sinh ly, du hiem khi
            # xay ra voi model da duoc kiem chung.
            dbp_pred = sbp_pred - 5.0

        return {"sbp": sbp_pred, "dbp": dbp_pred, "has_calib": bool(has_calib)}


def read_ecg_ppg_window(fs_hz, window_seconds):
    """THAY THE bang code doc that tu ADC/cam bien tren board. O day chi tra ve du lieu
    gia lap de script chay doc lap duoc (KHONG dung de suy luan that)."""
    n = int(fs_hz * window_seconds)
    t = np.arange(n) / fs_hz
    ecg = np.sin(2 * np.pi * 1.2 * t) + 0.05 * np.random.randn(n)
    ppg = np.sin(2 * np.pi * 1.2 * t - 0.3) + 0.05 * np.random.randn(n)
    return ecg.astype(np.float32), ppg.astype(np.float32)


if __name__ == "__main__":
    predictor = CalibResidualBPPredictor()
    ecg_raw, ppg_raw = read_ecg_ppg_window(predictor.fs, predictor.window_seconds)
    result = predictor.predict(ecg_raw, ppg_raw, has_calib=HAS_CALIB,
                                calib_sbp=CALIB_SBP, calib_dbp=CALIB_DBP)
    print(f"Du doan: SBP={result['sbp']:.1f} mmHg  DBP={result['dbp']:.1f} mmHg  "
          f"(has_calib={result['has_calib']})")
