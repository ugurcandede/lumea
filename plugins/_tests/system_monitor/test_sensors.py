"""sensors.py against this PC's Windows: CPU times and the GPU temperature."""

import os
import sys
import time

import pytest

from plugins.system_monitor import sensors

pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="Windows readers")


def test_cpu_times_one_entry_per_logical_processor():
    t = sensors.cpu_times()
    assert len(t) == min(os.cpu_count(), 64)
    assert all(len(c) == 3 and c[1] >= c[0] >= 0 for c in t)   # kernel time includes idle


def test_cpu_times_move_forward():
    a = sensors.cpu_times()
    time.sleep(0.2)
    b = sensors.cpu_times()
    assert sum(x[1] + x[2] for x in b) > sum(x[1] + x[2] for x in a)


def test_gpu_temp_reads_a_plausible_value():
    try:
        gpu = sensors.GpuTemp()
    except sensors.SensorError:
        pytest.skip("no GPU here reports a temperature")
    try:
        assert 10 <= gpu.read() <= 120
    finally:
        gpu.close()
        gpu.close()                                  # twice is harmless
