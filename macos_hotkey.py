"""Register one macOS shortcut without monitoring other applications' keystrokes."""
import ctypes as C
from ctypes.util import find_library

# Carbon virtual key codes (physical ANSI positions for letters and digits).
KEYS = {
    "a": 0, "s": 1, "d": 2, "f": 3, "h": 4, "g": 5, "z": 6, "x": 7,
    "c": 8, "v": 9, "b": 11, "q": 12, "w": 13, "e": 14, "r": 15,
    "t": 16, "y": 17, "1": 18, "2": 19, "3": 20, "4": 21, "6": 22,
    "5": 23, "9": 25, "7": 26, "8": 28, "0": 29, "o": 31, "u": 32,
    "i": 34, "p": 35, "l": 37, "j": 38, "k": 40, "n": 45, "m": 46,
    "tab": 48, "space": 49, "f1": 122, "f2": 120, "f3": 99, "f4": 118,
    "f5": 96, "f6": 97, "f7": 98, "f8": 100, "f9": 101, "f10": 109,
    "f11": 103, "f12": 111,
}
MODIFIERS = {"cmd": 1 << 8, "shift": 1 << 9, "option": 1 << 11, "ctrl": 1 << 12}
ALIASES = {"command": "cmd", "control": "ctrl", "alt": "option"}


def parse_hotkey(spec):
    parts = [part.strip().lower() for part in spec.split("+")]
    modifiers = {ALIASES.get(part, part) for part in parts[:-1]}
    if not modifiers or not modifiers <= MODIFIERS.keys() or parts[-1] not in KEYS:
        raise ValueError(f"Invalid shortcut {spec!r}")
    return KEYS[parts[-1]], sum(MODIFIERS[mod] for mod in modifiers)


class EventType(C.Structure):
    _fields_ = [("event_class", C.c_uint32), ("event_kind", C.c_uint32)]


class HotKeyID(C.Structure):
    _fields_ = [("signature", C.c_uint32), ("identifier", C.c_uint32)]


HOTKEY_RELEASED = 6
HANDLER = C.CFUNCTYPE(C.c_int32, C.c_void_p, C.c_void_p, C.c_void_p)


class Hotkey:
    def __init__(self, key, modifiers, callback):
        self.carbon = carbon = C.CDLL(find_library("Carbon"))
        carbon.GetApplicationEventTarget.argtypes = []
        carbon.GetApplicationEventTarget.restype = C.c_void_p
        carbon.InstallEventHandler.argtypes = [
            C.c_void_p, HANDLER, C.c_uint32, C.POINTER(EventType), C.c_void_p,
            C.POINTER(C.c_void_p),
        ]
        carbon.RegisterEventHotKey.argtypes = [
            C.c_uint32, C.c_uint32, HotKeyID, C.c_void_p, C.c_uint32, C.POINTER(C.c_void_p),
        ]
        carbon.UnregisterEventHotKey.argtypes = [C.c_void_p]
        carbon.RemoveEventHandler.argtypes = [C.c_void_p]
        self.registration = C.c_void_p()
        self.handler = C.c_void_p()

        @HANDLER
        def on_release(_next_handler, _event, _data):
            callback()
            return 0

        self.on_release = on_release
        target = carbon.GetApplicationEventTarget()
        keyboard = int.from_bytes(b"keyb", "big")
        released = EventType(keyboard, HOTKEY_RELEASED)
        status = carbon.InstallEventHandler(target, on_release, 1, C.byref(released),
                                            None, C.byref(self.handler))
        if not status:
            status = carbon.RegisterEventHotKey(
                key, modifiers, HotKeyID(int.from_bytes(b"SmPo", "big"), 1),
                target, 0, C.byref(self.registration),
            )
        if status:
            self.close()
            raise OSError(f"Could not register shortcut (macOS status {status})")

    def close(self):
        if self.registration:
            self.carbon.UnregisterEventHotKey(self.registration)
            self.registration = C.c_void_p()
        if self.handler:
            self.carbon.RemoveEventHandler(self.handler)
            self.handler = C.c_void_p()
