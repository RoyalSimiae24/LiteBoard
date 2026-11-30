"""Audio engine.

Signal flow
-----------
  real mic --(RNNoise + voice gate)--+
                                     +--> "virtual mic" output (VB-Cable Input)
  sounds -----------------------------+        -> games / Discord use "CABLE Output" as their mic
  sounds -----------------------------------> monitor output (your headphones)

Sounds are streamed from disk and decoded on the fly by FFmpeg (PyAV), so
there is no length limit and memory use stays flat no matter how long a
clip is. Everything is mixed as 32-bit float at 48 kHz (the native rate of
Windows audio and VB-Cable), so nothing is re-encoded or downsampled.
"""
import threading
import time
from collections import deque

import numpy as np

try:
    import sounddevice as sd
except OSError:  # PortAudio missing (only happens on dev machines)
    sd = None

import av

from . import denoise

SR = 48000
BLOCK = 480  # 10 ms


class Ring:
    """Small lock-protected ring buffer for (n, ch) float32 audio."""

    def __init__(self, ch, seconds=1.0, max_latency=0.06):
        self.ch = ch
        self.cap = int(SR * seconds)
        self.buf = np.zeros((self.cap, ch), dtype=np.float32)
        self.r = 0
        self.n = 0
        self.max_n = int(SR * max_latency)
        self.lock = threading.Lock()

    def write(self, x):
        with self.lock:
            m = len(x)
            if m >= self.cap:
                x = x[-self.cap:]
                m = len(x)
            w = (self.r + self.n) % self.cap
            first = min(m, self.cap - w)
            self.buf[w:w + first] = x[:first]
            if m > first:
                self.buf[:m - first] = x[first:]
            self.n += m
            # keep latency low: if the consumer fell behind, drop the oldest audio
            if self.n > self.max_n:
                drop = self.n - self.max_n // 2
                self.r = (self.r + drop) % self.cap
                self.n -= drop

    def read(self, m):
        out = np.zeros((m, self.ch), dtype=np.float32)
        with self.lock:
            k = min(m, self.n)
            first = min(k, self.cap - self.r)
            out[:first] = self.buf[self.r:self.r + first]
            if k > first:
                out[first:k] = self.buf[:k - first]
            self.r = (self.r + k) % self.cap
            self.n -= k
        return out

    def clear(self):
        with self.lock:
            self.r = self.n = 0


class Voice:
    """One playing sound. A background thread decodes ~2 s ahead."""

    AHEAD = SR * 2

    def __init__(self, sound_id, path, gain=1.0, start=0.0, end=0.0):
        self.id = sound_id
        self.path = path
        self.gain = float(gain)
        self.start = max(0.0, float(start or 0))
        self.end = float(end or 0)
        self.chunks = deque()
        self.offset = 0
        self.buffered = 0
        self.lock = threading.Lock()
        self.decoded_all = False
        self.stopping = False
        self.dead = False
        self.played = 0
        self.duration = 0.0
        self.error = None
        self._fade = None
        threading.Thread(target=self._decode, daemon=True).start()

    # -- decoder thread -------------------------------------------------
    def _push(self, arr):
        with self.lock:
            self.chunks.append(arr)
            self.buffered += len(arr)

    def _decode(self):
        try:
            with av.open(self.path) as c:
                st = c.streams.audio[0]
                st.thread_type = "AUTO"
                if c.duration:
                    self.duration = c.duration / 1_000_000
                if self.end and self.end > self.start:
                    self.duration = self.end - self.start
                elif self.start:
                    self.duration = max(0.0, self.duration - self.start)
                if self.start > 0:
                    try:
                        c.seek(int(self.start * 1_000_000), any_frame=False)
                    except Exception:
                        pass
                rs = av.AudioResampler(format="flt", layout="stereo", rate=SR)
                pos = None
                limit = (self.end - self.start) if self.end > self.start else None
                emitted = 0

                def emit(frames):
                    nonlocal pos, emitted
                    for rf in frames:
                        a = rf.to_ndarray().reshape(-1, 2)
                        if pos is None:
                            pos = 0.0 if rf.time is None else rf.time
                        n = len(a)
                        t0 = pos
                        pos += n / SR
                        if t0 < self.start:  # seek lands on the frame before start
                            skip = int((self.start - t0) * SR)
                            a = a[skip:]
                        if limit is not None:
                            room = int(limit * SR) - emitted
                            if room <= 0:
                                return False
                            a = a[:room]
                        if len(a):
                            emitted += len(a)
                            self._push(np.ascontiguousarray(a, dtype=np.float32))
                        while self.buffered > self.AHEAD and not self.stopping:
                            time.sleep(0.02)
                        if self.stopping:
                            return False
                    return True

                for frame in c.decode(st):
                    if pos is None and frame.time is not None:
                        pos = frame.time
                    if not emit(rs.resample(frame)):
                        break
                else:
                    emit(rs.resample(None))
        except Exception as e:  # unreadable file etc.
            self.error = str(e)
        finally:
            self.decoded_all = True

    # -- audio thread ---------------------------------------------------
    def stop(self):
        if not self.stopping:
            self.stopping = True
            self._fade = True

    def read(self, m):
        out = np.zeros((m, 2), dtype=np.float32)
        got = 0
        with self.lock:
            while got < m and self.chunks:
                c = self.chunks[0]
                take = min(m - got, len(c) - self.offset)
                out[got:got + take] = c[self.offset:self.offset + take]
                got += take
                self.offset += take
                if self.offset >= len(c):
                    self.chunks.popleft()
                    self.offset = 0
            self.buffered -= got
        self.played += got
        if self._fade:
            out *= np.linspace(1.0, 0.0, m, dtype=np.float32)[:, None]
            self.dead = True
        elif got < m and self.decoded_all and not self.chunks:
            self.dead = True
        if self.gain != 1.0:
            out *= self.gain
        return out

    @property
    def position(self):
        return self.played / SR


DEFAULTS = {
    "mic_device": "",
    "cable_device": "",
    "monitor_device": "",
    "mic_enabled": True,
    "mic_muted": False,
    "denoise": True,
    "voice_gate": True,
    "gate_threshold": 0.6,
    "mic_gain": 1.0,
    "sounds_to_mic": 0.7,
    "sounds_to_monitor": 0.5,
    "press_again": "stop",  # "stop" or "restart"
    "overlap": True,
}


class Engine:
    def __init__(self, settings=None):
        self.s = dict(DEFAULTS)
        if settings:
            self.s.update({k: v for k, v in settings.items() if k in DEFAULTS})
        self.voices = []
        self.vlock = threading.Lock()
        self.mic_ring = Ring(1)
        self.mon_ring = Ring(2, max_latency=0.1)
        self.streams = {}
        self.status = {"mic": "off", "cable": "off", "monitor": "off", "error": ""}
        self.denoiser = None
        self.mic_level = 0.0
        self.voice_prob = 0.0
        self._mic_acc = np.zeros(0, dtype=np.float32)
        self.ns_available = denoise.available()

    # -- devices ---------------------------------------------------------
    @staticmethod
    def _hostapi_index():
        if sd is None:
            return None
        for i, h in enumerate(sd.query_hostapis()):
            if "WASAPI" in h["name"]:
                return i
        return None

    def devices(self):
        if sd is None:
            return {"inputs": [], "outputs": []}
        api = self._hostapi_index()
        ins, outs = [], []
        for d in sd.query_devices():
            if api is not None and d["hostapi"] != api:
                continue
            if d["max_input_channels"] > 0:
                ins.append(d["name"])
            if d["max_output_channels"] > 0:
                outs.append(d["name"])
        return {"inputs": ins, "outputs": outs}

    def autodetect(self):
        """First run: default mic, default speakers/headphones, and VB-Cable if installed."""
        if sd is None:
            return {}
        devs = self.devices()
        pick = {}
        try:
            di, do = sd.default.device
            api = self._hostapi_index()
            if api is not None:
                h = sd.query_hostapis(api)
                di, do = h.get("default_input_device", di), h.get("default_output_device", do)
            if di is not None and di >= 0:
                pick["mic_device"] = sd.query_devices(di)["name"]
            if do is not None and do >= 0:
                name = sd.query_devices(do)["name"]
                if "CABLE" not in name.upper():
                    pick["monitor_device"] = name
        except Exception:
            pass
        for n in devs["outputs"]:
            if n.upper().startswith("CABLE INPUT"):
                pick["cable_device"] = n
                break
        self.s.update(pick)
        return pick

    def _find(self, name, kind):
        if not name or sd is None:
            return None
        api = self._hostapi_index()
        key = "max_input_channels" if kind == "in" else "max_output_channels"
        for i, d in enumerate(sd.query_devices()):
            if d["name"] == name and d[key] > 0 and (api is None or d["hostapi"] == api):
                return i, d
        return None

    def _extra(self):
        if sd is not None and self._hostapi_index() is not None:
            try:
                return sd.WasapiSettings(auto_convert=True)
            except TypeError:
                return None
        return None

    # -- lifecycle ---------------------------------------------------------
    def update(self, changes):
        restart_keys = {"mic_device", "cable_device", "monitor_device", "mic_enabled"}
        need = any(k in restart_keys and self.s.get(k) != v for k, v in changes.items())
        for k, v in changes.items():
            if k in DEFAULTS:
                self.s[k] = v
        if self.s["denoise"] and self.denoiser is None and self.ns_available:
            self.denoiser = denoise.Denoiser()
        if self.denoiser:
            self.denoiser.gate = bool(self.s["voice_gate"])
            self.denoiser.threshold = float(self.s["gate_threshold"])
        if need:
            self.restart()

    def restart(self):
        self.close_streams()
        self.start()

    def close_streams(self):
        for st in self.streams.values():
            try:
                st.stop()
                st.close()
            except Exception:
                pass
        self.streams = {}
        self.status.update(mic="off", cable="off", monitor="off")

    def start(self):
        self.status["error"] = ""
        if sd is None:
            self.status["error"] = "Audio system not available"
            return
        extra = self._extra()
        errs = []
        cable = self._find(self.s["cable_device"], "out")
        mon = self._find(self.s["monitor_device"], "out")
        mic = self._find(self.s["mic_device"], "in") if self.s["mic_enabled"] else None
        self.mic_ring.clear()
        self.mon_ring.clear()

        if mic and cable:
            idx, d = mic
            err = None
            if self.s["denoise"] and self.ns_available and self.denoiser is None:
                self.denoiser = denoise.Denoiser()
                self.denoiser.gate = bool(self.s["voice_gate"])
                self.denoiser.threshold = float(self.s["gate_threshold"])
            for try_ch in (1, min(2, d["max_input_channels"])):
                try:
                    st = sd.InputStream(device=idx, channels=try_ch, samplerate=SR, blocksize=BLOCK,
                                        dtype="float32", latency="low", callback=self._mic_cb,
                                        extra_settings=extra)
                    st.start()
                    self.streams["mic"] = st
                    self.status["mic"] = "on"
                    break
                except Exception as e:
                    err = e
            else:
                errs.append(f"Mic: {err}")

        for key, dev, cb in (("cable", cable, self._cable_cb), ("monitor", mon, self._monitor_cb)):
            if not dev:
                continue
            idx, d = dev
            ch = min(2, d["max_output_channels"])
            try:
                st = sd.OutputStream(device=idx, channels=ch, samplerate=SR, blocksize=BLOCK,
                                     dtype="float32", latency="low", callback=cb,
                                     extra_settings=extra)
                st.start()
                self.streams[key] = st
                self.status[key] = "on"
            except Exception as e:
                errs.append(f"{key}: {e}")
        self.status["error"] = " | ".join(errs)

    def shutdown(self):
        self.stop_all()
        time.sleep(0.05)
        self.close_streams()

    # -- playback control ----------------------------------------------------
    def play(self, sound_id, path, gain=1.0, start=0.0, end=0.0):
        with self.vlock:
            existing = [v for v in self.voices if v.id == sound_id and not v.stopping]
            if existing:
                for v in existing:
                    v.stop()
                if self.s["press_again"] == "stop":
                    return False
            if not self.s["overlap"]:
                for v in self.voices:
                    v.stop()
            self.voices.append(Voice(sound_id, path, gain, start, end))
        return True

    def stop(self, sound_id):
        with self.vlock:
            for v in self.voices:
                if v.id == sound_id:
                    v.stop()

    def stop_all(self):
        with self.vlock:
            for v in self.voices:
                v.stop()

    def playing(self):
        with self.vlock:
            return [
                {"id": v.id, "pos": round(v.position, 1), "dur": round(v.duration, 1), "error": v.error}
                for v in self.voices if not v.dead and not v.stopping
            ]

    def set_voice_gain(self, sound_id, gain):
        with self.vlock:
            for v in self.voices:
                if v.id == sound_id:
                    v.gain = float(gain)

    # -- callbacks (audio threads: keep these lean) ----------------------
    def _mix(self, m):
        with self.vlock:
            vs = list(self.voices)
        if not vs:
            return None
        acc = np.zeros((m, 2), dtype=np.float32)
        for v in vs:
            acc += v.read(m)
        with self.vlock:
            self.voices = [v for v in self.voices if not v.dead]
        return acc

    def _mic_cb(self, indata, frames, t, status):
        x = indata[:, 0] if indata.shape[1] == 1 else indata.mean(axis=1)
        x = x.astype(np.float32, copy=False)
        if self.s["mic_gain"] != 1.0:
            x = x * float(self.s["mic_gain"])
        self.mic_level = float(np.abs(x).max()) if len(x) else 0.0
        if self.s["denoise"] and self.denoiser is not None:
            acc = np.concatenate([self._mic_acc, x]) if len(self._mic_acc) else x
            outs = []
            i = 0
            while i + denoise.FRAME <= len(acc):
                y, p = self.denoiser.process(acc[i:i + denoise.FRAME])
                self.voice_prob = p
                outs.append(y)
                i += denoise.FRAME
            self._mic_acc = acc[i:].copy()
            if not outs:
                return
            x = np.concatenate(outs) if len(outs) > 1 else outs[0]
        self.mic_ring.write(x[:, None])

    def _cable_cb(self, outdata, frames, t, status):
        snd = self._mix(frames)
        mic = self.mic_ring.read(frames)[:, 0]
        if self.s["mic_muted"] or not self.s["mic_enabled"]:
            mic[:] = 0.0
        out = np.repeat(mic[:, None], 2, axis=1)
        if snd is not None:
            out += snd * float(self.s["sounds_to_mic"])
            if "monitor" in self.streams:
                self.mon_ring.write(snd * float(self.s["sounds_to_monitor"]))
        np.clip(out, -1.0, 1.0, out=out)
        if outdata.shape[1] == 1:
            outdata[:, 0] = out.mean(axis=1)
        else:
            outdata[:, :2] = out
            if outdata.shape[1] > 2:
                outdata[:, 2:] = 0

    def _monitor_cb(self, outdata, frames, t, status):
        if "cable" in self.streams:
            out = self.mon_ring.read(frames)
        else:  # no virtual mic chosen: monitor drives playback itself
            snd = self._mix(frames)
            out = np.zeros((frames, 2), dtype=np.float32) if snd is None else snd * float(self.s["sounds_to_monitor"])
        np.clip(out, -1.0, 1.0, out=out)
        if outdata.shape[1] == 1:
            outdata[:, 0] = out.mean(axis=1)
        else:
            outdata[:, :2] = out
            if outdata.shape[1] > 2:
                outdata[:, 2:] = 0
