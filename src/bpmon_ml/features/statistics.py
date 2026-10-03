"""The 11-value amplitude-statistics block applied to each signal and its
first/second derivatives, shared by both feature sets."""

import numpy as np

STATS_SUFFIXES = ("mean", "std", "max", "min", "p25", "p50", "p75", "msq", "mabs", "ptp", "zcr")


def stats_feature_names(prefix):
    return [f"{prefix}_{suffix}" for suffix in STATS_SUFFIXES]


def zero_crossing_rate(x):
    x = np.asarray(x)
    if x.size < 2:
        return 0.0
    return float(np.mean(np.diff(np.signbit(x)).astype(np.float32)))


def stats_block(x):
    """The 11 values STATS_SUFFIXES names, in that order."""
    x = np.asarray(x, dtype=np.float32)
    return [float(np.mean(x)), float(np.std(x)), float(np.max(x)), float(np.min(x)),
            float(np.percentile(x, 25)), float(np.percentile(x, 50)), float(np.percentile(x, 75)),
            float(np.mean(x ** 2)), float(np.mean(np.abs(x))), float(np.ptp(x)),
            zero_crossing_rate(x)]
