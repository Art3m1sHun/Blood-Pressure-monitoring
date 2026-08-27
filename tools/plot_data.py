import sys
from pathlib import Path

# Run as `python tools/plot_data.py` from anywhere, cwd included -- Python
# only puts this script's own directory on sys.path, not REPO_ROOT, so
# bpmon_shared has to be added explicitly.
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import matplotlib
matplotlib.use("TkAgg")

import numpy as np
import matplotlib.pyplot as plt
from matplotlib.animation import FuncAnimation
from collections import deque
import threading
import time

from bpmon_shared.core import fetch_estimates, fetch_samples

#--------------------------------
# CONFIG
#--------------------------------
WINDOW_SIZE    = 500   # samples displayed at once
FETCH_INTERVAL = 0.05  # DB poll interval in seconds (20 Hz)
PLOT_INTERVAL  = 50    # animation redraw interval in ms

#--------------------------------
# SHARED BUFFER (thread-safe)
#--------------------------------
ecg_buf = deque(maxlen=WINDOW_SIZE)
ppg_buf = deque(maxlen=WINDOW_SIZE)
buf_lock = threading.Lock()
last_id = 0
last_bp_id = 0

# Latest model estimate, shown in the figure title.
latest_bp = {"sbp": None, "dbp": None, "status": None}

#--------------------------------
# DB FETCH THREAD
#--------------------------------
def fetch_thread():
    global last_id, last_bp_id

    while True:
        try:
            rows = fetch_samples(last_id, 200)

            if rows:
                with buf_lock:
                    for sample_id, _seconds, ecg, ppg in rows:
                        ecg_buf.append(ecg)
                        ppg_buf.append(ppg)
                    last_id = rows[-1][0]

            estimates = fetch_estimates(last_bp_id)

            if estimates:
                latest = estimates[-1]
                latest_bp["sbp"] = latest.sbp
                latest_bp["dbp"] = latest.dbp
                latest_bp["status"] = latest.status
                last_bp_id = latest.row_id

        except Exception as e:
            print(f"DB error: {e}")

        time.sleep(FETCH_INTERVAL)

#--------------------------------
# FIGURE
#--------------------------------
fig, (ax_ecg, ax_ppg) = plt.subplots(2, 1, figsize=(10, 6))
fig.patch.set_facecolor('white')

ax_ecg.set_facecolor('white')
ax_ecg.set_title("ECG", color='black')
ax_ecg.set_ylabel("Amplitude (V)", color='black')
ax_ecg.tick_params(colors='black')
ax_ecg.set_xlim(0, WINDOW_SIZE)
ax_ecg.grid(False)

ax_ppg.set_facecolor('white')
ax_ppg.set_title("PPG", color='black')
ax_ppg.set_ylabel("Amplitude (V)", color='black')
ax_ppg.set_xlabel("Sample", color='black')
ax_ppg.tick_params(colors='black')
ax_ppg.set_xlim(0, WINDOW_SIZE)
ax_ppg.grid(False)

line_ecg, = ax_ecg.plot([], [], color='red',   lw=1)
line_ppg, = ax_ppg.plot([], [], color='green', lw=1)

#--------------------------------
# ANIMATION UPDATE
#--------------------------------
def update(frame):
    with buf_lock:
        if len(ecg_buf) < 2:
            return line_ecg, line_ppg

        ecg = np.array(ecg_buf)
        ppg = np.array(ppg_buf)

    x = np.arange(len(ecg))

    line_ecg.set_data(x, ecg)
    line_ppg.set_data(x, ppg)

    # The traces are band-passed now, so they sit around zero with a much
    # smaller amplitude than the raw ADC counts. A fixed +/-0.5 V pad would
    # flatten them into a line; scale to the data instead.
    def limits(y):
        lo, hi = float(y.min()), float(y.max())
        pad = max((hi - lo) * 0.15, 1e-3)
        return lo - pad, hi + pad

    ax_ecg.set_ylim(*limits(ecg))
    ax_ppg.set_ylim(*limits(ppg))

    if latest_bp["sbp"] is not None:
        fig.suptitle(
            f"SBP {latest_bp['sbp']:.0f} / DBP {latest_bp['dbp']:.0f} mmHg"
            f"   ({latest_bp['status']})",
            fontsize=13,
        )
    else:
        fig.suptitle("Waiting for the first estimate (~10 s)...", fontsize=11)

    return line_ecg, line_ppg

#--------------------------------
# START
#--------------------------------
t = threading.Thread(target=fetch_thread, daemon=True)
t.start()

# blit=False: the update rescales the axes and rewrites the title every frame,
# and blitting only redraws the artists it is handed -- with blit=True the
# y-limits and the BP readout would never actually appear on screen.
ani = FuncAnimation(fig,
                    update,
                    interval=PLOT_INTERVAL,
                    blit=False,
                    cache_frame_data=False)

plt.tight_layout()
plt.show()
