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
    4. Chay (sau `pip install -e .`): python -m bpmon_ml.models.calib_residual
"""

import json
import os

import numpy as np
import onnxruntime as ort

from bpmon_ml.features.demographics import KNOWN_DEMO_FEATURES, extract_demographic_features
from bpmon_ml.features.ecg_ppg import SUPPORTED_FEATURE_NAMES, extract_handcrafted_for_sample
from bpmon_ml.features.ppg_only import KNOWN_PPG_SIGNAL_FEATURES, extract_ppg_signal_features
from bpmon_ml.preprocessing.filters import butter_bandpass_filter, preprocess_signals

# Standalone-script default only (infer_service.py always passes an
# explicit export_dir, resolved via BP_MODEL_DIR -- see resolve_model_dir()
# there). models/ itself holds no .onnx files, only per-model subdirs.
EXPORT_DIR = os.path.normpath(os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "..", "..", "..", "models", "PPG-ECG-model"))

# ==== Diem hieu chuan ca nhan (BAT BUOC de co do chinh xac nhu bao cao trong README) ====
# Do 1 lan bang may do huyet ap cuff chuan, dien vao day truoc khi dung san pham that.
HAS_CALIB = False
CALIB_SBP = None   # VD: 118.0
CALIB_DBP = None   # VD: 76.0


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

        # Three known input layouts. Anything else would silently be fed the
        # wrong vector and return a confident, meaningless number, so fail
        # here instead, in __init__, per this class's own contract above.
        #   ecg_ppg      : 83 ECG+PPG features (models exported before 2026-09-24)
        #   ecg_ppg_demo : the same 83 + 7 demographic features
        #   ppg_only     : 52 PPG features + 7 demographic features
        signal_names = meta.get("signal_feature_names")
        demo_names = meta.get("demo_feature_names")
        demo_ok = demo_names is not None and set(demo_names) <= KNOWN_DEMO_FEATURES
        if list(self.feature_names) == SUPPORTED_FEATURE_NAMES:
            self.mode = "ecg_ppg"
        elif demo_ok and signal_names is not None and list(signal_names) == SUPPORTED_FEATURE_NAMES:
            self.mode = "ecg_ppg_demo"
        elif demo_ok and signal_names is not None and set(signal_names) <= KNOWN_PPG_SIGNAL_FEATURES:
            self.mode = "ppg_only"
        else:
            raise NotImplementedError(
                f"{export_dir}: feature_order.json mo ta {self.n_feature} dac trung "
                f"('{meta.get('input', '?')}') ma calib_residual.py khong biet cach "
                f"tinh -- khong khop bo {len(SUPPORTED_FEATURE_NAMES)} dac trung ECG+PPG "
                f"(co hoac khong co nhan khau hoc) lan bo dac trung PPG-only da biet. "
                f"Model nay can mot bo trich dac trung rieng, chua duoc trien khai."
            )
        self.uses_demographics = self.mode != "ecg_ppg"
        self.signal_feature_names = (
            list(signal_names) if self.uses_demographics else list(self.feature_names)
        )
        self.demo_feature_names = list(demo_names) if self.uses_demographics else []
        if set(self.signal_feature_names) | set(self.demo_feature_names) != set(self.feature_names):
            raise ValueError(
                f"{export_dir}: feature_names khong bang signal_feature_names + "
                f"demo_feature_names trong feature_order.json."
            )
        self.expected_len = int(round(self.fs * self.window_seconds))

        stats = np.load(stats_path)
        self.calib_sbp_mu = float(stats["calib_sbp_mu"])
        self.calib_sbp_sd = float(stats["calib_sbp_sd"])
        self.calib_dbp_mu = float(stats["calib_dbp_mu"])
        self.calib_dbp_sd = float(stats["calib_dbp_sd"])

        # feat_med/mu/std cover the signal features only; the demographic
        # features are normalized separately via the demo_*_mu/sd scalars.
        self.feat_med = stats["feat_med"].astype(np.float32)
        self.feat_mu = stats["feat_mu"].astype(np.float32)
        self.feat_std = stats["feat_std"].astype(np.float32)
        if self.feat_med.shape[0] != len(self.signal_feature_names):
            raise ValueError(
                f"preprocessing_stats.npz ({self.feat_med.shape[0]} dac trung) khong khop "
                f"{len(self.signal_feature_names)} dac trung tin hieu trong feature_order.json "
                f"-- 2 file co the tu 2 lan export khac nhau, hay export lai dong bo."
            )

        self.demo_stats = None
        if self.uses_demographics:
            try:
                self.demo_stats = {
                    key: float(stats[key])
                    for key in (
                        "demo_age_mu", "demo_age_sd",
                        "demo_bmi_mu", "demo_bmi_sd",
                        "demo_height_mu", "demo_height_sd",
                        "demo_weight_mu", "demo_weight_sd",
                    )
                }
            except KeyError as exc:
                raise ValueError(
                    f"preprocessing_stats.npz thieu thong so chuan hoa nhan khau hoc ({exc}) "
                    f"can thiet cho model nay."
                ) from exc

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

    def build_input(self, ecg_raw, ppg_raw, patient=None):
        """The normalized [1, n_feature] vector the ONNX models take, built
        exactly as at training time: signal features median-imputed and
        z-scored with preprocessing_stats.npz, demographic features (if the
        model has them) appended as-is, all in feature_order.json's order.

        ecg_raw, ppg_raw: raw (unfiltered) 1D windows. ECG is not read in
        ppg_only mode, even though the wire protocol always delivers it.
        """
        ppg_raw = self._check_raw_signal(ppg_raw, "PPG")

        if self.mode == "ppg_only":
            ppg_f = butter_bandpass_filter(ppg_raw, 0.5, 8.0, fs=self.fs).astype(np.float32)
            feats = extract_ppg_signal_features(ppg_f, self.fs)
            signal_raw = np.asarray(
                [feats[name] for name in self.signal_feature_names], dtype=np.float32
            )
        else:
            ecg_raw = self._check_raw_signal(ecg_raw, "ECG")
            # Buoc "hieu chinh" tin hieu -- BAT BUOC, model duoc train tren tin hieu da loc.
            ecg_f, ppg_f = preprocess_signals(ecg_raw, ppg_raw, self.fs)
            signal_raw = extract_handcrafted_for_sample(ecg_f, ppg_f, self.fs)

        imp = np.where(np.isfinite(signal_raw), signal_raw, self.feat_med)
        signal_norm = ((imp - self.feat_mu) / self.feat_std).astype(np.float32)
        if not self.uses_demographics:
            return signal_norm[None, :]

        all_feats = dict(zip(self.signal_feature_names, signal_norm))
        all_feats.update(extract_demographic_features(patient, self.demo_stats))
        # Assemble by name in feature_order.json's declared order, so a
        # reordered JSON cannot silently desync from this vector.
        return np.asarray(
            [all_feats[name] for name in self.feature_names], dtype=np.float32
        )[None, :]

    def predict(self, ecg_raw, ppg_raw, has_calib=False, calib_sbp=None, calib_dbp=None,
                patient=None):
        """ecg_raw, ppg_raw: np.ndarray 1D THO (chua loc), dai fs*window_seconds mau.

        `patient`: chi dung khi model co dac trung nhan khau hoc
        (self.uses_demographics) -- xem extract_demographic_features().

        Tra ve dict {"sbp": float, "dbp": float, "has_calib": bool}. Nem ValueError/
        FileNotFoundError neu du lieu dau vao khong hop le (xem cac ham _check_*).
        """
        feats_norm = self.build_input(ecg_raw, ppg_raw, patient)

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
