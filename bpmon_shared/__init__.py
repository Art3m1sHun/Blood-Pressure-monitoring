"""Toolkit-free acquisition and data-access layer.

Reads current_session.db (sensor_data, bp_estimate) written by bin/gateway.
tools/oled_display.py uses it to show the latest reading. See
bpmon_shared/core.py for the functions; nothing here may import a GUI toolkit.
"""
