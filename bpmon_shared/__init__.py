"""Toolkit-free acquisition and data-access layer shared by both GUIs.

bpmon_gui/ (PyQt5) and patient_gui.py (Tkinter) both drive the same
pipeline -- run bin/gateway, let it fill current_session.db, read
sensor_data for the live plot and bp_estimate for the reading -- and both
import this package for it instead of keeping their own copies. See
bpmon_shared/core.py for the actual functions; nothing in this package may
import a GUI toolkit.
"""
