"""LiteBoard entry point: wires the engine, hotkeys, YouTube, server and tray."""
import os
import sys
import threading
import webbrowser

if __package__ in (None, ""):
    sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    __package__ = "liteboard"

from liteboard.engine import Engine
from liteboard.hotkeys import HotkeyManager
from liteboard.library import Library
from liteboard.server import lan_ip, serve
from liteboard.youtube import YouTube

VERSION = "1.1.0"
DISCOVERY_PORT = 8766
GLOBAL_ACTIONS = ("stopall", "mute", "denoise")


def _num(v, lo, hi, default):
    try:
        return max(lo, min(hi, float(v)))
    except (TypeError, ValueError):
        return default


class App:
    def __init__(self):
        self.lib = Library()
        self.engine = Engine(self.lib.data["settings"])
        if "mic_device" not in self.lib.data["settings"]:
            self.lib.set_settings(self.engine.autodetect())
        self.hk = HotkeyManager(self.on_hotkey)
        self.yt = YouTube(self.lib, lambda s: self.reload_hotkeys())
        self.httpd = serve(self, int(self.lib.data.get("port", 8765)))
        self.port = self.httpd.server_address[1]
        self.ip = lan_ip()
        self.reload_hotkeys()
        self.engine.start()

    # -- actions -----------------------------------------------------------
    def reload_hotkeys(self):
        self.hk.set_bindings(self.lib.all_bindings())

    def play(self, sid):
        s = self.lib.get(sid)
        if not s:
            raise KeyError("sound")
        self.engine.play(sid, self.lib.path_of(s), s.get("gain", 1.0), s.get("start", 0), s.get("end", 0))

    def toggle(self, key):
        self.engine.update({key: not self.engine.s[key]})
        self.lib.set_settings({key: self.engine.s[key]})

    def on_hotkey(self, action):
        if action.startswith("play:"):
            try:
                self.play(action[5:])
            except KeyError:
                pass
        elif action == "stopall":
            self.engine.stop_all()
        elif action == "mute":
            self.toggle("mic_muted")
        elif action == "denoise":
            self.toggle("denoise")

    # -- API -----------------------------------------------------------------
    def api(self, name, d):
        e, lib = self.engine, self.lib
        if name == "play":
            self.play(d["id"])
        elif name == "stop":
            e.stop(d["id"]) if d.get("id") else e.stop_all()
        elif name == "stopall":
            e.stop_all()
        elif name == "settings":
            ch = {k: v for k, v in d.items() if k in e.s}
            for k in ("mic_gain", "sounds_to_mic", "sounds_to_monitor"):
                if k in ch:
                    ch[k] = _num(ch[k], 0, 3, e.s[k])
            if "gate_threshold" in ch:
                ch["gate_threshold"] = _num(ch["gate_threshold"], 0.05, 0.95, e.s["gate_threshold"])
            e.update(ch)
            lib.set_settings(ch)
        elif name == "restart_audio":
            e.restart()
        elif name == "sound/update":
            f = dict(d)
            if "gain" in f:
                f["gain"] = _num(f["gain"], 0, 3, 1.0)
                e.set_voice_gain(d["id"], f["gain"])
            for k in ("start", "end"):
                if k in f:
                    f[k] = _num(f[k], 0, 10**7, 0)
            if "hotkey" in f:
                f["hotkey"] = (f["hotkey"] or "").lower()
            s = lib.update(d["id"], f)
            if s is None:
                raise KeyError("sound")
            self.reload_hotkeys()
            return s
        elif name == "sound/delete":
            e.stop(d["id"])
            lib.delete(d["id"])
            self.reload_hotkeys()
        elif name == "sound/keep":
            e.stop(d["id"])
            return lib.keep(d["id"])
        elif name == "reorder":
            lib.reorder(d.get("ids", []))
        elif name == "youtube":
            url = (d.get("url") or "").strip()
            if not url.startswith(("http://", "https://")):
                raise ValueError("Paste a full link (https://...)")
            return {"job": self.yt.add(url, _num(d.get("start"), 0, 10**7, 0), _num(d.get("end"), 0, 10**7, 0))}
        elif name == "hotkeys":
            lib.set_global_hotkeys({k: (v or "").lower() for k, v in d.items() if k in GLOBAL_ACTIONS})
            self.reload_hotkeys()
        else:
            raise KeyError(name)
        return None

    def state(self, local=False):
        e = self.engine
        st = {
            "version": VERSION,
            "sounds": self.lib.sounds,
            "playing": e.playing(),
            "settings": e.s,
            "status": e.status,
            "ns_available": e.ns_available,
            "mic_level": round(e.mic_level, 3),
            "voice_prob": round(e.voice_prob, 2),
            "jobs": self.yt.list(),
            "hotkeys": self.lib.data["hotkeys"],
            "hotkey_errors": self.hk.failed,
            "hotkeys_supported": self.hk.enabled,
        }
        if local:  # only the PC gets to see the PIN / phone link
            st["phone_url"] = self.phone_url()
            st["pin"] = self.lib.data["pin"]
        return st

    def phone_url(self):
        return f"http://{self.ip}:{self.port}/?k={self.lib.data['pin']}"

    def qr_svg(self):
        try:
            import segno
            import io
            buf = io.BytesIO()
            segno.make(self.phone_url(), error="m").save(buf, kind="svg", scale=6, dark="#000", light="#fff", border=2)
            return buf.getvalue()
        except Exception:
            return "<svg xmlns='http://www.w3.org/2000/svg'/>"

    # -- run -------------------------------------------------------------------
    def open_panel(self):
        webbrowser.open(f"http://localhost:{self.port}/")

    def quit(self):
        try:
            self.engine.shutdown()
        finally:
            self.lib.clear_temp()
            threading.Thread(target=self.httpd.shutdown, daemon=True).start()

    def _discovery(self):
        """Answers the phone app's "is LiteBoard here?" broadcast on the Wi-Fi."""
        import json
        import socket
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            s.bind(("", DISCOVERY_PORT))
        except OSError:
            return
        reply = json.dumps({"app": "LiteBoard", "name": socket.gethostname(), "port": self.port}).encode()
        while True:
            try:
                data, addr = s.recvfrom(256)
                if data.strip() == b"LITEBOARD_DISCOVER":
                    s.sendto(reply, addr)
            except OSError:
                pass

    def run(self, open_browser=True):
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()
        threading.Thread(target=self._discovery, daemon=True).start()
        if open_browser:
            self.open_panel()
        try:
            import pystray
            from PIL import Image, ImageDraw
        except Exception:
            pystray = None
        if pystray is None:
            try:
                threading.Event().wait()
            except KeyboardInterrupt:
                self.quit()
            return
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        dr = ImageDraw.Draw(img)
        dr.rounded_rectangle((4, 4, 60, 60), 14, fill=(124, 92, 255))
        for i, h in enumerate((18, 34, 26, 40, 22)):
            x = 14 + i * 8
            dr.rounded_rectangle((x, 32 - h // 2, x + 4, 32 + h // 2), 2, fill="white")

        def on_quit(icon, _):
            self.quit()
            icon.stop()

        menu = pystray.Menu(
            pystray.MenuItem("Open LiteBoard", lambda i, _: self.open_panel(), default=True),
            pystray.MenuItem("Stop all sounds", lambda i, _: self.engine.stop_all()),
            pystray.MenuItem("Mute mic", lambda i, _: self.toggle("mic_muted"),
                             checked=lambda _: bool(self.engine.s["mic_muted"])),
            pystray.MenuItem("Quit", on_quit),
        )
        pystray.Icon("LiteBoard", img, "LiteBoard", menu).run()


def single_instance():
    """Returns False if LiteBoard is already running (Windows)."""
    if sys.platform != "win32":
        return True
    import ctypes
    ctypes.windll.kernel32.CreateMutexW(None, False, "LiteBoard_single_instance")
    return ctypes.windll.kernel32.GetLastError() != 183


def main():
    if not single_instance():
        webbrowser.open("http://localhost:8765/")
        return
    App().run(open_browser="--hidden" not in sys.argv)


if __name__ == "__main__":
    main()
