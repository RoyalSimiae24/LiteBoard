"""Temporary YouTube (and other site) sounds via yt-dlp.

Uses the official standalone yt-dlp.exe (downloaded on first use into
data/bin) so it can update itself whenever YouTube changes things, without
you rebuilding LiteBoard. Audio is saved in its original format (usually
Opus ~130-160 kbps) with no re-encoding, so there's no extra quality loss.
"""
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import uuid

YTDLP_URL = "https://github.com/yt-dlp/yt-dlp/releases/latest/download/yt-dlp.exe"


class YouTube:
    def __init__(self, lib, on_ready):
        self.lib = lib
        self.on_ready = on_ready
        self.jobs = {}  # id -> {url, status, error}
        self.lock = threading.Lock()
        self._updated = 0

    def _exe(self):
        if sys.platform == "win32":
            p = os.path.join(self.lib.bin_dir, "yt-dlp.exe")
            if not os.path.exists(p):
                tmp = p + ".part"
                urllib.request.urlretrieve(YTDLP_URL, tmp)
                os.replace(tmp, p)
                self._updated = time.time()
            elif time.time() - self._updated > 86400:
                self._updated = time.time()
                try:
                    subprocess.run([p, "-U"], capture_output=True, timeout=60, creationflags=0x08000000)
                except Exception:
                    pass
            return [p]
        exe = shutil.which("yt-dlp")
        return [exe] if exe else [sys.executable, "-m", "yt_dlp"]

    def add(self, url, start=0, end=0):
        jid = uuid.uuid4().hex[:8]
        with self.lock:
            self.jobs[jid] = {"id": jid, "url": url, "status": "downloading", "error": ""}
        threading.Thread(target=self._run, args=(jid, url, start, end), daemon=True).start()
        return jid

    def _run(self, jid, url, start, end):
        job = self.jobs[jid]
        try:
            out_tmpl = os.path.join(self.lib.temp_dir, f"{jid}.%(ext)s")
            cmd = self._exe() + [
                "--no-playlist", "--no-warnings", "--no-progress",
                "-f", "bestaudio/best",
                "-o", out_tmpl,
                "--no-simulate", "--print", "title", "--print", "after_move:filepath",
                url,
            ]
            kw = {"creationflags": 0x08000000} if sys.platform == "win32" else {}
            r = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=900, **kw)
            lines = [l for l in r.stdout.splitlines() if l.strip()]
            if r.returncode != 0 or len(lines) < 2 or not os.path.exists(lines[-1]):
                err = (r.stderr or r.stdout).strip().splitlines()
                raise RuntimeError(err[-1] if err else "download failed")
            title, path = lines[0], lines[-1]
            s = self.lib.add_temp(title, path, url, start, end)
            job["status"] = "done"
            job["sound"] = s["id"]
            self.on_ready(s)
        except Exception as e:
            job["status"] = "error"
            job["error"] = str(e)[:300]
        finally:
            threading.Timer(30, lambda: self.jobs.pop(jid, None)).start()

    def list(self):
        with self.lock:
            return list(self.jobs.values())
