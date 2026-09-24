"""Agreement statistics between estimated and reference (cuff) blood pressure.

Error is always estimate - reference, in mmHg. Validation thresholds:
  - AAMI / ISO 81060-2: mean error within +/-5 mmHg and SD at most 8 mmHg.
  - BHS: grade from the share of absolute errors within 5 / 10 / 15 mmHg.

The shipped PPG-ECG model reports SBP MAE 9.70 mmHg; it does not meet
either standard and is for research/education only.

Inputs containing NaN/Inf are rejected rather than silently dropped: a
dropped pair would make the reported accuracy look better than it is.
"""

from dataclasses import dataclass

import numpy as np

AAMI_MAX_ABS_MEAN_ERROR = 5.0
AAMI_MAX_SD = 8.0

# (grade, min % within 5, 10, 15 mmHg), best grade first.
BHS_GRADES = (
    ("A", 60.0, 85.0, 95.0),
    ("B", 50.0, 75.0, 90.0),
    ("C", 40.0, 65.0, 85.0),
)


@dataclass(frozen=True)
class AgreementStats:
    n: int
    mean_error: float
    sd: float
    mae: float
    rmse: float
    pct_within_5: float
    pct_within_10: float
    pct_within_15: float

    @property
    def meets_aami(self):
        return abs(self.mean_error) <= AAMI_MAX_ABS_MEAN_ERROR and self.sd <= AAMI_MAX_SD

    @property
    def bhs_grade(self):
        cum = (self.pct_within_5, self.pct_within_10, self.pct_within_15)
        for grade, *limits in BHS_GRADES:
            if all(c >= limit for c, limit in zip(cum, limits)):
                return grade
        return "D"


def _paired(reference, estimate):
    ref = np.asarray(reference, dtype=np.float64).reshape(-1)
    est = np.asarray(estimate, dtype=np.float64).reshape(-1)
    if ref.shape != est.shape:
        raise ValueError(f"reference has {ref.size} values, estimate has {est.size}")
    if ref.size < 2:
        raise ValueError("need at least 2 paired measurements")
    if not (np.all(np.isfinite(ref)) and np.all(np.isfinite(est))):
        raise ValueError("reference/estimate contain NaN or Inf; clean the pairs explicitly")
    return ref, est


def agreement_stats(reference, estimate):
    """Summary statistics of estimate - reference. SD uses ddof=1."""
    ref, est = _paired(reference, estimate)
    err = est - ref
    abs_err = np.abs(err)
    return AgreementStats(
        n=int(err.size),
        mean_error=float(np.mean(err)),
        sd=float(np.std(err, ddof=1)),
        mae=float(np.mean(abs_err)),
        rmse=float(np.sqrt(np.mean(err ** 2))),
        pct_within_5=float(100.0 * np.mean(abs_err <= 5.0)),
        pct_within_10=float(100.0 * np.mean(abs_err <= 10.0)),
        pct_within_15=float(100.0 * np.mean(abs_err <= 15.0)),
    )


def bland_altman(reference, estimate):
    """(means, differences, bias, lower_loa, upper_loa) with 95% limits of
    agreement at bias +/- 1.96 SD."""
    ref, est = _paired(reference, estimate)
    means = (ref + est) / 2.0
    diffs = est - ref
    bias = float(np.mean(diffs))
    sd = float(np.std(diffs, ddof=1))
    return means, diffs, bias, bias - 1.96 * sd, bias + 1.96 * sd
