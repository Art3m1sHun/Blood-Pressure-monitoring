"""Toolkit-free acquisition and data-access layer for the GUI and tools.

bpmon_gui/ (PyQt5) drives the pipeline through it -- run bin/gateway, let it
fill current_session.db, read sensor_data for the live plot and bp_estimate
for the reading -- and tools/plot_data.py reuses the data access. See
bpmon_shared/core.py for the actual functions; nothing in this package may
import a GUI toolkit.
"""
