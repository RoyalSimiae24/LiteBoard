"""Sound library + settings, stored next to the app (portable)."""
import json
import os
import re
import secrets
import shutil
import sys
import threading
import uuid

AUDIO_EXT = {".mp3", ".wav", ".ogg", ".opus", ".flac", ".m4a", ".aac", ".webm", ".wma", ".mp4", ".mkv", ".aiff", ".aif"}


def base_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class Library:
    def __init__(self, root=None):
        self.root = root or os.path.join(base_dir(), "data")
        self.sounds_dir = os.path.join(self.root, "sounds")
        self.temp_dir = os.path.join(self.root, "temp")
        self.bin_dir = os.path.join(self.root, "bin")
        for d in (self.sounds_dir, self.temp_dir, self.bin_dir):
            os.makedirs(d, exist_ok=True)
        self.cfg_path = os.path.join(self.root, "config.json")
        self.lock = threading.RLock()
        self.data = {"sounds": [], "settings": {}, "hotkeys": {}, "pin": "", "port": 8765}
        if os.path.exists(self.cfg_path):
            try:
                with open(self.cfg_path, encoding="utf-8") as f:
                    self.data.update(json.load(f))
            except Exception:
                pass
        if not self.data.get("pin"):
            self.data["pin"] = f"{secrets.randbelow(10**6):06d}"
        # temp (YouTube) sounds never survive a restart
        self.data["sounds"] = [s for s in self.data["sounds"] if not s.get("temp")]
        self.clear_temp()
        self.save()

    def clear_temp(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)
        os.makedirs(self.temp_dir, exist_ok=True)

    def save(self):
        with self.lock:
            data = dict(self.data)
            data["sounds"] = [s for s in self.data["sounds"] if not s.get("temp")]
            tmp = self.cfg_path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
            os.replace(tmp, self.cfg_path)

    # -- sounds ---------------------------------------------------------
    @property
    def sounds(self):
        return self.data["sounds"]

    def get(self, sid):
        for s in self.sounds:
            if s["id"] == sid:
                return s
        return None

    def path_of(self, s):
        return s["file"] if os.path.isabs(s["file"]) else os.path.join(self.sounds_dir, s["file"])

    @staticmethod
    def _safe(name):
        name = re.sub(r"[^\w\-. ()\[\]]+", "_", name).strip(" .") or "sound"
        return name[:120]

    def add_bytes(self, filename, data):
        stem, ext = os.path.splitext(self._safe(os.path.basename(filename)))
        if ext.lower() not in AUDIO_EXT:
            raise ValueError("Unsupported file type")
        fn = f"{stem}{ext}"
        i = 1
        while os.path.exists(os.path.join(self.sounds_dir, fn)):
            fn = f"{stem} ({i}){ext}"
            i += 1
        with open(os.path.join(self.sounds_dir, fn), "wb") as f:
            f.write(data)
        return self._add(stem, fn)

    def add_temp(self, title, path, url, start=0, end=0):
        return self._add(title, path, temp=True, url=url, start=start, end=end)

    def _add(self, name, file, temp=False, url="", start=0, end=0):
        s = {"id": uuid.uuid4().hex[:10], "name": name[:80], "file": file, "gain": 1.0,
             "hotkey": "", "start": start, "end": end, "temp": temp, "url": url, "color": ""}
        with self.lock:
            self.sounds.append(s)
            self.save()
        return s

    def update(self, sid, fields):
        allowed = {"name", "gain", "hotkey", "start", "end", "color"}
        with self.lock:
            s = self.get(sid)
            if not s:
                return None
            for k, v in fields.items():
                if k in allowed:
                    s[k] = v
            self.save()
            return s

    def keep(self, sid):
        """Turn a temporary YouTube sound into a permanent one."""
        with self.lock:
            s = self.get(sid)
            if not s or not s.get("temp"):
                return s
            src = s["file"]
            ext = os.path.splitext(src)[1]
            fn = self._safe(s["name"]) + ext
            i = 1
            while os.path.exists(os.path.join(self.sounds_dir, fn)):
                fn = f"{self._safe(s['name'])} ({i}){ext}"
                i += 1
            shutil.move(src, os.path.join(self.sounds_dir, fn))
            s["file"] = fn
            s["temp"] = False
            self.save()
            return s

    def delete(self, sid):
        with self.lock:
            s = self.get(sid)
            if not s:
                return
            self.data["sounds"] = [x for x in self.sounds if x["id"] != sid]
            try:
                os.remove(self.path_of(s))
            except OSError:
                pass
            self.save()

    def reorder(self, ids):
        with self.lock:
            order = {sid: i for i, sid in enumerate(ids)}
            self.sounds.sort(key=lambda s: order.get(s["id"], 1e9))
            self.save()

    # -- settings / hotkeys ----------------------------------------------
    def set_settings(self, d):
        with self.lock:
            self.data["settings"].update(d)
            self.save()

    def set_global_hotkeys(self, d):
        with self.lock:
            self.data["hotkeys"].update(d)
            self.save()

    def all_bindings(self):
        b = {}
        for action, combo in self.data["hotkeys"].items():
            if combo:
                b[combo.lower()] = action
        for s in self.sounds:
            if s.get("hotkey"):
                b[s["hotkey"].lower()] = "play:" + s["id"]
        return b
