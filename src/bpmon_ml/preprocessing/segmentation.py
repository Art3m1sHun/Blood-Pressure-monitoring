"""Beat-to-beat slicing of a PPG window into single pulses.

The 10 s windows themselves are cut by the gateway (src/dsp/window_buffer.c),
not here.
"""

from bpmon_ml.preprocessing.peaks import detect_ppg_peaks


def segment_pulses(ppg, fs):
    """Same beat-to-beat slicing extract_ppg_morphology uses internally,
    exposed so the PPG-only per-pulse features (APG, crest time,
    reflection index) can be computed on the same pulses."""
    ppeaks = detect_ppg_peaks(ppg, fs)
    if len(ppeaks) < 2:
        return []
    return [ppg[int(ppeaks[i]):int(ppeaks[i + 1])]
            for i in range(len(ppeaks) - 1) if ppeaks[i + 1] - ppeaks[i] > 5]
