"""User-operated viewer for this lab's 1280x800 headless Reims display.

No network listener. QMP connections are short-lived so reims-ctl can still
query or stop the guest. Closing the viewer leaves the VM alone.
"""
import ctypes
import json
import os
from pathlib import Path
import socket
import tempfile
import time
import tkinter as tk


class Display:
    def __init__(self, name):
        endpoints = list(Path("tmp/reims-ctl").glob("*.qmp"))
        if len(endpoints) != 1:
            raise ValueError("Expected one private QMP socket. Check status or use view.")
        self.address = os.fsencode(endpoints[0].absolute())
        if len(self.address) >= 108:
            raise ValueError("QMP path too long")
        if self.request("query-name").get("name") != name:
            raise ValueError("Different VM on QMP socket")

    def request(self, command, **arguments):
        # CPython on Windows can create an AF_UNIX socket, but its connect()
        # does not accept the sockaddr_un string there. Use Winsock for that step.
        with socket.socket(1, socket.SOCK_STREAM, 0) as sock:
            ws = ctypes.WinDLL("ws2_32")
            addr = b"\x01\x00" + self.address.ljust(108, b"\x00")
            if ws.connect(ctypes.c_size_t(sock.fileno()), addr, len(addr)) != 0:
                raise ctypes.WinError(ws.WSAGetLastError())
            sock.settimeout(5)
            with sock.makefile("rb") as stream:
                if not json.loads(stream.readline()).get("QMP"):
                    raise OSError("Missing QMP greeting")
                for req in [{"execute": "qmp_capabilities"},
                            {"execute": command, "arguments": arguments}]:
                    sock.sendall(json.dumps(req).encode("ascii") + b"\n")
                    while True:
                        reply = json.loads(stream.readline())
                        if "event" not in reply:
                            break
                    if "error" in reply:
                        raise OSError(reply["error"]["desc"])
                return reply["return"]

    def frame(self, path):
        self.request("screendump", device="gfx", head=0, filename=str(path), format="png")
        return tk.PhotoImage(file=str(path), format="png")

    def send(self, events):
        self.request("input-send-event", device="gfx", head=0, events=events)


def pointer(x, y, width, height):
    def axis(value, size):
        return min(32767, max(0, round(value * 32767 / max(1, size - 1))))
    return [{"type": "abs", "data": {"axis": a, "value": axis(v, n)}}
            for a, v, n in [("x", x, width), ("y", y, height)]]


def button(code, down):
    return {"type": "btn", "data": {"button": code, "down": down}}


def key(code, down):
    return {"type": "key", "data": {"key": {"type": "qcode", "data": code}, "down": down}}


# US hardware keyboard layout. Only events delivered to this focused Tk
# window go to the guest. There are no global hooks, clipboard reads or logs.
KEYS = {
    8: "backspace", 9: "tab", 13: "ret", 16: "shift", 17: "ctrl", 18: "meta_l",
    20: "caps_lock", 27: "esc", 32: "spc", 33: "pgup", 34: "pgdn", 35: "end",
    36: "home", 37: "left", 38: "up", 39: "right", 40: "down", 46: "delete",
    186: "semicolon", 187: "equal", 188: "comma", 189: "minus", 190: "dot",
    191: "slash", 192: "grave_accent", 219: "bracket_left", 220: "backslash",
    221: "bracket_right", 222: "apostrophe",
    **{n: chr(n).lower() for n in [*range(48, 58), *range(65, 91)]},
    **{n: f"f{n - 111}" for n in range(112, 124)},
}
BUTTONS = {1: "left", 2: "middle", 3: "right"}


class Viewer:
    def __init__(self, window, display, path):
        self.window, self.display, self.path = window, display, path
        self.held, self.buttons = set(), set()
        self.pending = None
        self.label = tk.Label(window, bd=0, highlightthickness=0, bg="black")
        self.label.pack()
        window.title("Reims • arm27   |   Alt = ⌘   |   Close to disconnect")
        window.resizable(False, False)
        window.protocol("WM_DELETE_WINDOW", self.close)
        self.label.bind("<Motion>", self.motion)
        self.label.bind("<ButtonPress>", lambda e: self.click(e, True))
        self.label.bind("<ButtonRelease>", lambda e: self.click(e, False))
        self.label.bind("<MouseWheel>", self.wheel)
        window.bind("<KeyPress>", lambda e: self.press(e, True))
        window.bind("<KeyRelease>", lambda e: self.press(e, False))
        window.bind("<FocusOut>", self.release)

    def paint(self):
        self.image = self.display.frame(self.path)
        self.label.configure(image=self.image)
        self.window.update_idletasks()

    def tick(self):
        try:
            if self.pending:
                self.display.send(self.pending)
                self.pending = None
            if self.window.state() == "normal":
                self.paint()
            self.window.after(160, self.tick)
        except (OSError, ValueError, tk.TclError):
            self.window.title("Reims • disconnected — check VM status")
            self.close()

    def motion(self, event):
        self.pending = pointer(event.x, event.y, self.image.width(), self.image.height())

    def click(self, event, down):
        code = BUTTONS.get(event.num)
        if not code:
            return
        self.motion(event)
        self.display.send(self.pending + [button(code, down)])
        self.pending = None
        (self.buttons.add if down else self.buttons.discard)(code)

    def wheel(self, event):
        code = "wheel-up" if event.delta > 0 else "wheel-down"
        self.display.send([button(code, True)])
        self.display.send([button(code, False)])

    def press(self, event, down):
        code = KEYS.get(event.keycode)
        if code and (code in self.held) != down:
            self.display.send([key(code, down)])
            (self.held.add if down else self.held.discard)(code)

    def release(self, event=None):
        for code in list(self.held):
            self.display.send([key(code, False)])
            self.held.remove(code)
        for code in list(self.buttons):
            self.display.send([button(code, False)])
            self.buttons.remove(code)

    def close(self):
        try:
            self.release()
        finally:
            self.window.destroy()


def run(name, probe=False):
    start = time.perf_counter()
    display = Display(name)
    window = tk.Tk()
    window.withdraw()
    with tempfile.TemporaryDirectory(prefix="display-", dir="tmp") as temp:
        path = Path(temp).resolve() / "guest.png"
        viewer = Viewer(window, display, path)
        viewer.paint()
        if probe:
            print(f"QMP + decode {viewer.image.width()}x{viewer.image.height()}: "
                  f"{time.perf_counter() - start:.3f}s (no input)")
            viewer.close()
            return
        window.deiconify()
        window.after(160, viewer.tick)
        window.mainloop()
