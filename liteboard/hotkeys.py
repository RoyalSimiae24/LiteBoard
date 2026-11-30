"""Global hotkeys using the Win32 RegisterHotKey API.

Why this doesn't lag your games: apps like Voicemod install a low-level
keyboard hook (WH_KEYBOARD_LL). Windows then routes EVERY keystroke through
that app before your game sees it, so any hiccup in the app = input delay.
RegisterHotKey is different: Windows itself watches for the exact combos
and only tells us when one is pressed. Every other key goes straight to the
game, untouched.

Trade-off: a registered combo is "owned" by LiteBoard, so the game won't
receive that one combo. Use keys your games don't need (numpad, F13-F24,
or Ctrl+Alt+something).
"""
import ctypes
import sys
import threading

MODS = {"ctrl": 0x2, "alt": 0x1, "shift": 0x4, "win": 0x8}
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
WM_APP_RELOAD = 0x8001

VK = {f"f{i}": 0x6F + i for i in range(1, 25)}
VK.update({f"num{i}": 0x60 + i for i in range(10)})
VK.update({chr(c).lower(): c for c in range(ord("A"), ord("Z") + 1)})
VK.update({str(i): 0x30 + i for i in range(10)})
VK.update({
    "num*": 0x6A, "num+": 0x6B, "num-": 0x6D, "num.": 0x6E, "num/": 0x6F,
    "space": 0x20, "pgup": 0x21, "pgdn": 0x22, "end": 0x23, "home": 0x24,
    "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28,
    "insert": 0x2D, "delete": 0x2E, "pause": 0x13, "scrolllock": 0x91,
    "-": 0xBD, "=": 0xBB, "[": 0xDB, "]": 0xDD, ";": 0xBA, "'": 0xDE,
    ",": 0xBC, ".": 0xBE, "/": 0xBF, "`": 0xC0, "\\": 0xDC,
})


def parse(combo):
    """'ctrl+alt+num1' -> (mods, vk) or None."""
    if not combo:
        return None
    parts = [p.strip().lower() for p in combo.replace(" ", "").split("+") if p.strip()]
    # allow "num+" as a key: "ctrl+num+" splits into ['ctrl','num'] -> fix up
    if combo.lower().endswith("num+"):
        parts = [p for p in parts if p != "num"] + ["num+"]
    mods, key = 0, None
    for p in parts:
        if p in MODS:
            mods |= MODS[p]
        elif p in VK:
            key = VK[p]
        else:
            return None
    return (mods, key) if key else None


class HotkeyManager:
    def __init__(self, on_hotkey):
        self.on_hotkey = on_hotkey
        self.bindings = {}  # combo -> action string
        self.failed = []
        self._tid = None
        self._ready = threading.Event()
        self.enabled = sys.platform == "win32"
        if self.enabled:
            threading.Thread(target=self._loop, daemon=True).start()
            self._ready.wait(2)

    def set_bindings(self, bindings):
        """bindings: {combo: action}. Re-registers everything."""
        self.bindings = {k: v for k, v in bindings.items() if k}
        if self.enabled and self._tid:
            ctypes.windll.user32.PostThreadMessageW(self._tid, WM_APP_RELOAD, 0, 0)

    def _loop(self):
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._tid = kernel32.GetCurrentThreadId()
        msg = wintypes.MSG()
        # force creation of this thread's message queue
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        self._ready.set()
        ids = {}

        def register():
            for i in list(ids):
                user32.UnregisterHotKey(None, i)
            ids.clear()
            self.failed = []
            for n, (combo, action) in enumerate(self.bindings.items(), start=1):
                p = parse(combo)
                if not p:
                    self.failed.append(combo)
                    continue
                if user32.RegisterHotKey(None, n, p[0] | MOD_NOREPEAT, p[1]):
                    ids[n] = action
                else:  # already taken by another program
                    self.failed.append(combo)

        register()
        while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                action = ids.get(msg.wParam)
                if action:
                    threading.Thread(target=self.on_hotkey, args=(action,), daemon=True).start()
            elif msg.message == WM_APP_RELOAD:
                register()
