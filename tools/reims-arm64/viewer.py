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


def socket_name(spelling):
    """Match reims-ctl's FNV-1a name for a Windows canonical directory."""
    value = 0xcbf29ce484222325
    for byte in spelling.encode('utf-8', 'surrogatepass'):
        value = ((value ^ byte) * 0x100000001b3) & 0xffffffffffffffff
    return f'{value:016x}.qmp'


def socket_path(name):
    endpoints = list(Path('tmp/reims-ctl').glob('*.qmp'))
    if len(endpoints) == 1:
        return endpoints[0]
    # Stale sockets from a previous Windows boot can share this directory.
    # Never pick the first or newest file and never unlink a socket here.
    if endpoints and os.name == 'nt' and name and name == Path(name).name and name not in ('.', '..'):
        matches = set()
        root = Path.cwd().resolve()
        for base in (root, root/'runs'):
            folder = (base/name).resolve()
            if folder.parent != base or not (folder/'vm.toml').is_file():
                continue
            wanted = socket_name('\\\\?\\' + str(folder))
            matches.update(p for p in endpoints if p.name == wanted)
        if len(matches) == 1:
            return matches.pop()
    raise ValueError('Expected one private QMP socket for this VM. Check status.')


class Display:
    def __init__(self, name):
        self.address = os.fsencode(socket_path(name).absolute())
        if len(self.address) >= 108:
            raise ValueError("QMP path too long")
        if self.request("query-name").get("name") != name:
            raise ValueError("Different VM on QMP socket")
        self.name = name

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
        fmt = path.suffix[1:]
        self.request("screendump", device="gfx", head=0, filename=str(path), format=fmt)
        return tk.PhotoImage(file=str(path), format=fmt)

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


def frame_path(directory):
    # Mark the shared scratch file as temporary before QEMU opens it. The OS can
    # cache writes until deletion. Under memory pressure it may still page them.
    path = Path(directory).resolve() / "guest.ppm"
    path.touch()
    if os.name == "nt" and ctypes.windll.kernel32.SetFileAttributesW(str(path), 0x100):
        return path
    return path.with_suffix(".png")


def refresh_delay(elapsed_ms, idle_s):
    # Include the actual capture + Tk decode in each period.
    period = 50 if idle_s < 3 else 165 if idle_s < 10 else 450
    return max(8, int(period - elapsed_ms))


HEADER = b"P6\n1280 800\n255\n"
PITCH = 1280 * 3


def changed_rows(previous, current):
    """Only send changed scanlines to Tk. Fall back on other QMP layouts."""
    if len(current) != len(HEADER) + PITCH * 800 or not current.startswith(HEADER):
        raise ValueError("Unexpected PPM layout")
    if previous is None:
        return 0, current
    if current == previous:
        return None
    top, end = 0, 800
    while top < end:
        pos = len(HEADER) + top * PITCH
        if previous[pos:pos + PITCH] != current[pos:pos + PITCH]:
            break
        top += 1
    while end > top:
        pos = len(HEADER) + (end-1) * PITCH
        if previous[pos:pos + PITCH] != current[pos:pos + PITCH]:
            break
        end -= 1
    if top == 0 and end == 800:
        return 0, current
    data = current[len(HEADER) + top * PITCH:len(HEADER) + end * PITCH]
    return top, f"P6\n1280 {end-top}\n255\n".encode("ascii") + data


class Viewer:
    def __init__(self, window, display, path):
        self.window, self.display, self.path = window, display, path
        self.held, self.buttons = set(), set()
        self.pending = None
        self.timer = None
        self.previous = None
        self.image = None
        self.last_change = 0
        self.partial = path.suffix == ".ppm"
        self.last_input = time.perf_counter()
        self.label = tk.Label(window, bd=0, highlightthickness=0, bg="black")
        self.label.pack()
        window.title(f"Reims • {display.name}   |   Alt = ⌘   |   Close to disconnect")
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
        if self.partial:
            self.display.request("screendump", device="gfx", head=0,
                                 filename=str(self.path), format="ppm")
            data = self.path.read_bytes()
            try:
                patch = changed_rows(self.previous, data)
                if patch is None:
                    return
                y, payload = patch
                if self.image is None:
                    self.image = tk.PhotoImage(width=1280, height=800)
                    self.label.configure(image=self.image)
                self.image.tk.call(self.image.name, "put", payload, "-format", "ppm", "-to", 0, y)
                self.previous = data
                self.last_change = time.perf_counter()
            except (ValueError, tk.TclError):
                self.partial = False
                self.previous = None
        if not self.partial:
            self.image = self.display.frame(self.path)
            self.label.configure(image=self.image)
        self.window.update_idletasks()

    def tick(self):
        self.timer = None
        started = time.perf_counter()
        try:
            if self.pending:
                self.display.send(self.pending)
                self.pending = None
            if self.window.state() == "normal":
                self.paint()
            now = time.perf_counter()
            # Keep up with animation even when the pointer is still.
            idle = 0 if now - self.last_change < .36 else now - self.last_input
            delay = refresh_delay((now - started) * 1000, idle)
            self.timer = self.window.after(delay, self.tick)
        except (OSError, ValueError, tk.TclError):
            self.window.title("Reims • disconnected — check VM status")
            self.close()

    def activity(self):
        # Never wait through the idle interval for the first new input.
        now = time.perf_counter()
        if self.timer is not None and now - self.last_input >= 3:
            self.window.after_cancel(self.timer)
            self.timer = self.window.after(8, self.tick)
        self.last_input = now

    def motion(self, event):
        self.activity()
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
        self.activity()
        code = "wheel-up" if event.delta > 0 else "wheel-down"
        self.display.send([button(code, True)])
        self.display.send([button(code, False)])

    def press(self, event, down):
        self.activity()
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
        path = frame_path(temp)
        viewer = Viewer(window, display, path)
        viewer.paint()
        if probe:
            print(f"QMP + decode {viewer.image.width()}x{viewer.image.height()}: "
                  f"{time.perf_counter() - start:.3f}s (no input)")
            viewer.close()
            return
        window.deiconify()
        viewer.timer = window.after(50, viewer.tick)
        window.mainloop()
