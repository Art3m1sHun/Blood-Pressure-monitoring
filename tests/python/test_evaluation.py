"""Checks bpmon_ml.evaluation against hand-computed values.

Run directly: python tests/python/test_evaluation.py
"""

import math
import os
import sys

import numpy as np

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(REPO_ROOT, "src"))

from bpmon_ml.evaluation.metrics import agreement_stats, bland_altman  # noqa: E402

FAILURES = []


def check(cond, what):
    if not cond:
        FAILURES.append(what)
        print(f"    FAIL {what}")


def close(a, b):
    return math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-12)


def test_agreement_stats_by_hand():
    ref = [120.0, 130.0, 110.0, 140.0]
    est = [124.0, 124.0, 110.0, 152.0]      # errors +4, -6, 0, +12
    s = agreement_stats(ref, est)
    check(s.n == 4, "n")
    check(close(s.mean_error, 2.5), f"mean_error {s.mean_error}")
    # deviations 1.5, -8.5, -2.5, 9.5 -> squares sum 171, /3
    check(close(s.sd, math.sqrt(171.0 / 3.0)), f"sd {s.sd}")
    check(close(s.mae, 5.5), f"mae {s.mae}")
    check(close(s.rmse, math.sqrt(196.0 / 4.0)), f"rmse {s.rmse}")
    check(close(s.pct_within_5, 50.0), "within 5")
    check(close(s.pct_within_10, 75.0), "within 10")
    check(close(s.pct_within_15, 100.0), "within 15")
    check(s.bhs_grade == "B", f"50/75/100% meets B (50/75/90), got {s.bhs_grade}")
    check(s.meets_aami, "aami: |ME| 2.5 <= 5 and SD 7.55 <= 8")


def test_grades_and_aami_failure():
    ref = np.full(20, 120.0)
    s = agreement_stats(ref, ref + np.array([1.0] * 19 + [20.0]))
    check(s.bhs_grade == "A", f"95% within 5 should be A, got {s.bhs_grade}")

    s = agreement_stats(ref, ref + 9.7)
    check(not s.meets_aami, "ME 9.7 must fail AAMI")


def test_bland_altman():
    means, diffs, bias, lo, hi = bland_altman([100.0, 110.0, 120.0], [102.0, 110.0, 124.0])
    check(np.allclose(means, [101.0, 110.0, 122.0]), "means")
    check(np.allclose(diffs, [2.0, 0.0, 4.0]), "diffs")
    check(close(bias, 2.0), "bias")
    check(close(hi - bias, 1.96 * 2.0) and close(bias - lo, 1.96 * 2.0), "limits of agreement")


def test_garbage_is_rejected():
    for ref, est, what in (
        ([120.0, float("nan")], [120.0, 121.0], "NaN"),
        ([120.0, 121.0], [120.0], "length mismatch"),
        ([120.0], [121.0], "single pair"),
    ):
        try:
            agreement_stats(ref, est)
        except ValueError:
            continue
        check(False, f"{what} must raise ValueError")


def test_plots_render():
    try:
        import matplotlib
    except ModuleNotFoundError:
        print("    (matplotlib missing: plot test skipped)")
        return
    matplotlib.use("Agg")
    from bpmon_ml.evaluation.plots import bland_altman_plot, scatter_plot

    ref = [118.0, 125.0, 132.0, 110.0]
    est = [121.0, 122.0, 140.0, 111.0]
    check(bland_altman_plot(ref, est).axes, "bland-altman figure")
    check(scatter_plot(ref, est, label="DBP").axes, "scatter figure")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_") and callable(fn):
            print(name)
            fn()
    print(f"{len(FAILURES)} failure(s)")
    sys.exit(1 if FAILURES else 0)
