"""Readers for Windows' own numbers, through ctypes: no driver, no admin rights.

GPU temperature: D3DKMT (gdi32), what Task Manager shows -- any vendor whose driver
reports it. CPU usage: per-core idle/kernel/user times from NtQuerySystemInformation
(ntdll). Each read takes well under a millisecond. The DLLs are loaded inside the
functions so the module imports on any system. Plain ctypes types only: the
packaged Lumea may not carry ctypes.wintypes (its own code never imports it).
"""

import ctypes


class SensorError(Exception):
    """A reader can't read; the message is shown on the status line as is."""


# ---- GPU: D3DKMT ------------------------------------------------------------------

_KMTQAITYPE_ADAPTERPERFDATA = 62


class _Luid(ctypes.Structure):
    _fields_ = [("LowPart", ctypes.c_uint32), ("HighPart", ctypes.c_long)]


class _AdapterInfo(ctypes.Structure):
    _fields_ = [("hAdapter", ctypes.c_uint32), ("AdapterLuid", _Luid), ("NumOfSources", ctypes.c_ulong),
                ("bPrecisePresentRegionsPreferred", ctypes.c_int)]


class _EnumAdapters2(ctypes.Structure):
    _fields_ = [("NumAdapters", ctypes.c_ulong), ("pAdapters", ctypes.POINTER(_AdapterInfo))]


class _PerfData(ctypes.Structure):
    _fields_ = [("PhysicalAdapterIndex", ctypes.c_uint32), ("MemoryFrequency", ctypes.c_uint64),
                ("MaxMemoryFrequency", ctypes.c_uint64), ("MaxMemoryFrequencyOC", ctypes.c_uint64),
                ("MemoryBandwidth", ctypes.c_uint64), ("PCIEBandwidth", ctypes.c_uint64),
                ("FanRPM", ctypes.c_ulong), ("Power", ctypes.c_ulong), ("Temperature", ctypes.c_ulong),
                ("PowerStateOverride", ctypes.c_ubyte)]


class _QueryAdapterInfo(ctypes.Structure):
    _fields_ = [("hAdapter", ctypes.c_uint32), ("Type", ctypes.c_int), ("pPrivateDriverData", ctypes.c_void_p),
                ("PrivateDriverDataSize", ctypes.c_uint)]


class _CloseAdapter(ctypes.Structure):
    _fields_ = [("hAdapter", ctypes.c_uint32)]


class GpuTemp:
    """The graphics cards that report a temperature; read() gives the hottest."""

    def __init__(self):
        self._gdi = ctypes.WinDLL("gdi32")
        enum = _EnumAdapters2(0, None)
        if self._gdi.D3DKMTEnumAdapters2(ctypes.byref(enum)) != 0:      # first call: the count
            raise SensorError("No graphics card reports its temperature.")
        adapters = (_AdapterInfo * enum.NumAdapters)()
        enum.pAdapters = adapters
        if self._gdi.D3DKMTEnumAdapters2(ctypes.byref(enum)) != 0:
            raise SensorError("No graphics card reports its temperature.")
        self._all = [a.hAdapter for a in adapters[:enum.NumAdapters]]   # every handle gets closed
        self._handles = [h for h in self._all if self._query(h) is not None]
        if not self._handles:
            self.close()
            raise SensorError("No graphics card reports its temperature.")

    def _query(self, handle):
        """The adapter's temperature in °C, or None if it doesn't report one."""
        perf = _PerfData()
        query = _QueryAdapterInfo(handle, _KMTQAITYPE_ADAPTERPERFDATA, ctypes.cast(ctypes.byref(perf), ctypes.c_void_p),
                                  ctypes.sizeof(perf))
        if self._gdi.D3DKMTQueryAdapterInfo(ctypes.byref(query)) != 0:
            return None
        return perf.Temperature / 10

    def read(self):
        temps = [self._query(h) for h in self._handles]
        if None in temps:
            raise SensorError("The graphics card stopped reporting its temperature.")
        return max(temps)

    def close(self):
        for handle in self._all:
            self._gdi.D3DKMTCloseAdapter(ctypes.byref(_CloseAdapter(handle)))
        self._all = self._handles = []


# ---- CPU: NtQuerySystemInformation --------------------------------------------------

_SYSTEM_PROCESSOR_PERFORMANCE_INFORMATION = 8
_MAX_CORES = 64                                   # one processor group: what this class reports


class _CoreTimes(ctypes.Structure):
    _fields_ = [("IdleTime", ctypes.c_int64), ("KernelTime", ctypes.c_int64), ("UserTime", ctypes.c_int64),
                ("DpcTime", ctypes.c_int64), ("InterruptTime", ctypes.c_int64), ("InterruptCount", ctypes.c_ulong)]


def cpu_times():
    """(idle, kernel, user) per logical processor, in 100 ns units."""
    buf = (_CoreTimes * _MAX_CORES)()
    returned = ctypes.c_ulong()
    status = ctypes.WinDLL("ntdll").NtQuerySystemInformation(
        _SYSTEM_PROCESSOR_PERFORMANCE_INFORMATION, buf, ctypes.sizeof(buf), ctypes.byref(returned))
    if status != 0:
        raise SensorError("Windows didn't give the CPU usage.")
    return [(c.IdleTime, c.KernelTime, c.UserTime) for c in buf[:returned.value // ctypes.sizeof(_CoreTimes)]]
