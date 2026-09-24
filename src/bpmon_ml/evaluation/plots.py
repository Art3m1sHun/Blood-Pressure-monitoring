"""Bland-Altman and scatter plots for estimate vs reference (cuff) BP.

matplotlib is imported lazily so the inference service never needs it.
"""

import numpy as np

from bpmon_ml.evaluation.metrics import agreement_stats, bland_altman


def bland_altman_plot(reference, estimate, label="SBP", ax=None):
    import matplotlib.pyplot as plt

    means, diffs, bias, lo, hi = bland_altman(reference, estimate)
    if ax is None:
        _, ax = plt.subplots(figsize=(6, 4.5))

    ax.scatter(means, diffs, s=14, alpha=0.7)
    ax.axhline(bias, color="C1", label=f"bias {bias:+.1f}")
    ax.axhline(lo, color="C3", linestyle="--", label=f"-1.96 SD {lo:+.1f}")
    ax.axhline(hi, color="C3", linestyle="--", label=f"+1.96 SD {hi:+.1f}")
    ax.set_xlabel(f"mean of cuff and estimate {label} (mmHg)")
    ax.set_ylabel(f"estimate - cuff {label} (mmHg)")
    ax.set_title(f"Bland-Altman, {label} (n={means.size})")
    ax.legend(loc="best", fontsize="small")
    return ax.figure


def scatter_plot(reference, estimate, label="SBP", ax=None):
    import matplotlib.pyplot as plt

    stats = agreement_stats(reference, estimate)
    ref = np.asarray(reference, dtype=np.float64).reshape(-1)
    est = np.asarray(estimate, dtype=np.float64).reshape(-1)
    if ax is None:
        _, ax = plt.subplots(figsize=(5, 5))

    lo = float(min(ref.min(), est.min())) - 5.0
    hi = float(max(ref.max(), est.max())) + 5.0
    ax.scatter(ref, est, s=14, alpha=0.7)
    ax.plot([lo, hi], [lo, hi], color="0.4", linestyle="--", label="y = x")
    ax.set_xlim(lo, hi)
    ax.set_ylim(lo, hi)
    ax.set_aspect("equal")
    ax.set_xlabel(f"cuff {label} (mmHg)")
    ax.set_ylabel(f"estimated {label} (mmHg)")
    ax.set_title(f"{label}: MAE {stats.mae:.1f}, ME {stats.mean_error:+.1f} "
                 f"± {stats.sd:.1f} mmHg (n={stats.n})")
    ax.legend(loc="upper left", fontsize="small")
    return ax.figure
