"""RNNoise noise suppression via ctypes (no heavy wrapper deps).

The rnnoise library ships inside the `pyrnnoise` wheel. We only load its
native DLL and never import the pyrnnoise Python package (it drags in
large audio dependencies we don't need).
"""
import ctypes
import importlib.util
import os
import sys

import numpy as np

FRAME = 480  # rnnoise works on 10 ms frames at 48 kHz

_NAMES = {"win32": "rnnoise.dll", "darwin": "librnnoise.dylib"}
_LIBNAME = _NAMES.get(sys.platform, "librnnoise.so")


def _find_lib():
    dirs = []
    if getattr(sys, "frozen", False):
        base = getattr(sys, "_MEIPASS", os.path.dirname(sys.executable))
        dirs += [os.path.join(base, "pyrnnoise"), base, os.path.dirname(sys.executable)]
    try:
        spec = importlib.util.find_spec("pyrnnoise")
        if spec and spec.submodule_search_locations:
            dirs += list(spec.submodule_search_locations)
    except Exception:
        pass
    dirs.append(os.path.dirname(os.path.abspath(__file__)))
    for d in dirs:
        p = os.path.join(d, _LIBNAME)
        if os.path.exists(p):
            return p
    return None


_lib = None


def _load():
    global _lib
    if _lib is None:
        path = _find_lib()
        if not path:
            raise OSError("rnnoise library not found")
        lib = ctypes.CDLL(path)
        lib.rnnoise_create.argtypes = [ctypes.c_void_p]
        lib.rnnoise_create.restype = ctypes.c_void_p
        lib.rnnoise_destroy.argtypes = [ctypes.c_void_p]
        lib.rnnoise_process_frame.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_float),
            ctypes.POINTER(ctypes.c_float),
        ]
        lib.rnnoise_process_frame.restype = ctypes.c_float
        _lib = lib
    return _lib


def available():
    try:
        _load()
        return True
    except OSError:
        return False


class Denoiser:
    """Mono 48 kHz denoiser with an optional voice gate.

    The gate uses RNNoise's own voice probability: when no speech is
    detected for `hold` seconds the signal is faded out, which removes the
    low hiss RNNoise leaves behind (similar to what Krisp does).
    """

    def __init__(self):
        lib = _load()
        self._lib = lib
        self._st = lib.rnnoise_create(None)
        self._in = np.zeros(FRAME, dtype=np.float32)
        self._out = np.zeros(FRAME, dtype=np.float32)
        self._pin = self._in.ctypes.data_as(ctypes.POINTER(ctypes.c_float))
        self._pout = self._out.ctypes.data_as(ctypes.POINTER(ctypes.c_float))
        self.gate = True
        self.threshold = 0.6
        self.hold_frames = 25  # 250 ms
        self._hold = 0
        self._g = 1.0

    def close(self):
        if self._st:
            self._lib.rnnoise_destroy(self._st)
            self._st = None

    def __del__(self):
        try:
            self.close()
        except Exception:
            pass

    def process(self, frame):
        """frame: float32 [-1,1], length FRAME. Returns new float32 array."""
        np.multiply(frame, 32767.0, out=self._in)
        prob = self._lib.rnnoise_process_frame(self._st, self._pout, self._pin)
        out = self._out * (1.0 / 32767.0)
        if self.gate:
            if prob >= self.threshold:
                self._hold = self.hold_frames
            elif self._hold > 0:
                self._hold -= 1
            target = 1.0 if self._hold > 0 else 0.0
            if target != self._g or self._g not in (0.0, 1.0):
                # 10 ms ramp up, ~40 ms ramp down to avoid clicks
                step = 1.0 if target > self._g else 0.25
                end = self._g + (target - self._g) * step
                ramp = np.linspace(self._g, end, FRAME, dtype=np.float32)
                out *= ramp
                self._g = end if abs(end - target) > 1e-3 else target
            elif self._g == 0.0:
                out[:] = 0.0
        return out, prob
