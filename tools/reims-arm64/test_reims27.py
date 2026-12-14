import contextlib
import hashlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, call, patch

import fetch
import reims27 as lab
import viewer


class MemoryTests(unittest.TestCase):
    def test_commit_headroom_is_independent_of_physical_ram(self):
        def snapshot(buf):
            lab.ctypes.c_uint64.from_buffer(buf, 16).value = 16 * lab.GiB
            lab.ctypes.c_uint64.from_buffer(buf, 32).value = commit * lab.GiB
            return True

        with patch.object(lab.ctypes, "windll", create=True) as win, \
                patch.dict(lab.os.environ, REIMS_CTL_TCG_CACHE_MIB="1024"):
            win.kernel32.GlobalMemoryStatusEx.side_effect = snapshot
            commit = 2
            with self.assertRaisesRegex(OSError, "commit"):
                lab.resources(0)
            commit = 12
            lab.resources(0)


class Download(unittest.TestCase):
    def test_resume_rechecks_ranges_and_tail(self):
        payload = b"abcdefghi"
        sha = lambda b: hashlib.sha256(b).hexdigest()
        ranges = []

        def serve(request, timeout):
            span = request.get_header("Range").split("=")[-1]
            ranges.append(span)
            a, b = map(int, span.split("-"))
            response = io.BytesIO(payload[a:b+1])
            response.status = 206
            response.headers = {"Content-Range": f"bytes {span}/9"}
            return response

        with tempfile.TemporaryDirectory(dir=".") as root:
            out = Path(root) / "test.ipsw"
            out.with_suffix(".part").write_bytes(b"abcdxxxx?")
            out.with_suffix(".ranges").write_text(
                f"0 {sha(b'abcd')}\n1 {sha(b'efgh')}\ncorrupted\n", encoding="ascii")
            with patch.multiple(fetch, DEST=out, BLOCK=4, SIZE=9, SHA=sha(payload)), \
                    patch("urllib.request.urlopen", side_effect=serve), \
                    contextlib.redirect_stdout(io.StringIO()):
                fetch.download()
                fetch.download()
                self.assertCountEqual(ranges, ["4-7", "8-8"])
                self.assertEqual(out.read_bytes(), payload)
                out.write_bytes(b"damaged")
                with self.assertRaises(ValueError):
                    fetch.download()

    def test_wrong_response_never_written(self):
        with tempfile.TemporaryDirectory(dir=".") as root:
            part = Path(root) / "test.part"
            part.write_bytes(b"keep")
            def whole_file(*args, **kwargs):
                reply = io.BytesIO(b"evil")
                reply.status = 200
                return reply
            with patch("urllib.request.urlopen", side_effect=whole_file), patch("time.sleep"):
                with self.assertRaises(OSError):
                    fetch.download_block(part, 0)
            self.assertEqual(part.read_bytes(), b"keep")


class Machine(unittest.TestCase):
    def test_input_interrupts_idle_refresh_only_once(self):
        obj = viewer.Viewer.__new__(viewer.Viewer)
        obj.window = Mock()
        obj.last_input = 1
        obj.timer = "old"
        with patch.object(viewer.time, "perf_counter", side_effect=[12, 12.03]):
            obj.activity()
            obj.activity()
        obj.window.after_cancel.assert_called_once_with("old")
        obj.window.after.assert_called_once_with(8, obj.tick)
        self.assertIs(obj.timer, obj.window.after.return_value)

    def test_viewer_period_accounts_for_decode_and_idle(self):
        self.assertEqual(viewer.refresh_delay(40, 0.1), 10)
        self.assertEqual(viewer.refresh_delay(40, 3), 125)
        self.assertEqual(viewer.refresh_delay(40, 10), 410)
        self.assertEqual(viewer.refresh_delay(500, 1), 8)

    def test_viewer_uses_temporary_file_or_png(self):
        with tempfile.TemporaryDirectory() as directory:
            if viewer.os.name == "nt":
                with patch.object(viewer.ctypes, "windll") as win:
                    mark = win.kernel32.SetFileAttributesW
                    mark.return_value = 1
                    path = viewer.frame_path(directory)
                    self.assertTrue(path.is_file())
                    self.assertEqual(path.suffix, ".ppm")
                    mark.assert_called_once_with(str(path), 0x100)
                    mark.return_value = 0
                    self.assertEqual(viewer.frame_path(directory).suffix, ".png")
            else:
                self.assertEqual(viewer.frame_path(directory).suffix, ".png")

    def test_changed_rows(self):
        old = viewer.HEADER + bytes(800 * viewer.PITCH)
        self.assertEqual(viewer.changed_rows(None, old), (0, old))
        self.assertIsNone(viewer.changed_rows(old, old))
        frame = bytearray(old)
        frame[len(viewer.HEADER) + 600 * viewer.PITCH] = 255
        y, delta = viewer.changed_rows(old, bytes(frame))
        self.assertEqual(y, 600)
        self.assertEqual(delta, b"P6\n1280 1\n255\n\xff" + bytes(viewer.PITCH-1))
        frame[len(viewer.HEADER)] = frame[-1] = 255
        self.assertEqual(viewer.changed_rows(old, bytes(frame)), (0, frame))
        with self.assertRaises(ValueError):
            viewer.changed_rows(old, b"wrong header")

    def test_pause_and_wake_are_bound_to_same_process(self):
        live = {"pid": 11, "state": "running", "headless": True}
        with tempfile.TemporaryDirectory(dir=".") as root, \
                patch.object(lab, "PARKED", Path(root) / "parked.pid"), \
                patch.object(lab, "pending_eacs", return_value=False), \
                patch.object(viewer, "Display") as connect:
            request = connect.return_value.request
            request.side_effect = [{"status": "running"}, {}, {"status": "paused"},
                                   {"status": "paused"}, {"status": "paused"}, {},
                                   {"status": "running"}]
            lab.manage_pause(live, True)
            self.assertEqual(lab.PARKED.read_text(), "11")
            with self.assertRaises(ValueError):
                lab.manage_pause(dict(live, pid=12), False)
            self.assertNotIn(call("cont"), request.call_args_list)
            lab.manage_pause(live, False)
            self.assertIn(call("cont"), request.call_args_list)
            self.assertFalse(lab.PARKED.exists())

    def test_no_wake_after_io_error(self):
        with patch.object(viewer, "Display") as connect:
            request = connect.return_value.request
            request.return_value = {"status": "io-error"}
            with self.assertRaises(ValueError):
                lab.manage_pause({"pid": 1, "state": "running", "headless": True}, False)
            request.assert_called_once_with("query-status")

    def test_no_pause_during_eacs(self):
        with patch.object(viewer, "Display") as connect, \
                patch.object(lab, "pending_eacs", return_value=True):
            request = connect.return_value.request
            request.return_value = {"status": "running"}
            with self.assertRaises(ValueError):
                lab.manage_pause({"pid": 1, "state": "running", "headless": True}, True)
            request.assert_called_once_with("query-status")

    def test_reconnect_never_reboots_live_vm(self):
        with patch.object(lab, "state", return_value={"state": "running", "headless": True}), \
                patch.object(lab, "start_vm") as start, patch.object(viewer, "run") as run:
            lab.open_view("ctl")
            start.assert_not_called()
            run.assert_called_once_with("arm27", probe=False)

    def test_probe_never_starts_a_stopped_vm(self):
        with patch.object(lab, "state", return_value={"state": "stopped"}), \
                patch.object(lab, "start_vm") as start:
            with self.assertRaises(ValueError):
                lab.open_view("ctl", probe=True)
            start.assert_not_called()

    def test_tablet_bounds(self):
        pos = viewer.pointer(-1, 800, 1280, 800)
        self.assertEqual([e["data"]["value"] for e in pos], [0, 32767])
        self.assertEqual(viewer.pointer(1279, 0, 1280, 800)[0]["data"]["value"], 32767)

    def test_open_only_starts_stopped_vm(self):
        with patch.object(lab, "state", side_effect=[{"state": "stopped"},
                                                     {"state": "running", "headless": True}]), \
                patch.object(lab, "start_vm") as start, patch.object(viewer, "run"):
            lab.open_view("ctl")
            start.assert_called_once_with("ctl", headless=True)

    def test_headless_diagnosis_keeps_guest_reboots(self):
        with patch.object(lab, "state", return_value={"state": "stopped"}), \
                patch.object(lab, "pending_eacs", return_value=False), \
                patch.object(lab, "check_command"), patch.object(lab, "resources"), \
                patch.object(lab, "invoke") as run:
            lab.start_vm("ctl", headless=True)
            run.assert_called_with("ctl", "start", "arm27", "--headless")
            with self.assertRaises(ValueError):
                lab.start_vm("ctl", first=True)

    def test_initial_boot_must_exit_on_reset(self):
        with patch.object(lab, "state", return_value={"state": "stopped"}), \
                patch.object(lab, "pending_eacs", return_value=True), \
                patch.object(lab, "check_command"), patch.object(lab, "resources"), \
                patch.object(lab, "invoke") as run:
            lab.start_vm("ctl", first=True)
            run.assert_called_with("ctl", "start", "arm27", "--headless", "--extra-args=-no-reboot")
            with self.assertRaises(ValueError):
                lab.start_vm("ctl")

    def test_bootstrap_waits_for_shutdown(self):
        live = {"state": "running", "headless": True, "pid": 42}
        with tempfile.TemporaryDirectory(dir=".") as root, \
                patch.object(lab, "VM", Path(root)), patch.object(lab, "start_vm") as start, \
                patch.object(lab, "state", side_effect=[live, live, {"state": "stopped"}]), \
                patch.object(lab, "invoke") as run, patch("time.sleep") as wait:
            lab.bootstrap("ctl", "restore")
            self.assertEqual(wait.call_count, 2)
            self.assertEqual(start.call_args_list, [call("ctl", first=True), call("ctl", headless=True)])
            run.assert_called_once_with("restore", "finish-eacs", Path(root).resolve())

    def test_bootstrap_aborts_on_pid_change(self):
        live = {"state": "running", "headless": True, "pid": 42}
        with tempfile.TemporaryDirectory(dir=".") as root, \
                patch.object(lab, "VM", Path(root)), patch.object(lab, "start_vm"), \
                patch.object(lab, "state", side_effect=[live, dict(live, pid=43)]), \
                patch.object(lab, "invoke") as run, patch("time.sleep"):
            with self.assertRaises(ValueError):
                lab.bootstrap("ctl", "restore")
            run.assert_not_called()

    def test_eacs_marker_pair(self):
        with tempfile.TemporaryDirectory(dir=".") as root, patch.object(lab, "VM", Path(root)):
            self.assertFalse(lab.pending_eacs())
            (lab.VM / "aux.pre-eacs").touch()
            with self.assertRaises(ValueError):
                lab.pending_eacs()
            (lab.VM / "isc.pre-eacs").touch()
            self.assertTrue(lab.pending_eacs())

    def test_running_or_unknown_fails_closed(self):
        for row in (None, {"state": "broken"}, {"state": "paused"}, {"state": "running"},
                    {"state": "stopped", "pid": 777}):
            with self.assertRaises(ValueError):
                lab.require_stopped(row)
        lab.require_stopped({"state": "stopped", "pid": None})

    def test_check_arm_and_no_forwarding(self):
        command = ("qemu-system-aarch64.exe -machine vmapple,uuid=0x1 -accel tcg,thread=multi "
                   "-object memory-backend-ram,share=on -device reims-graphics-pci")
        lab.check_command(command)
        for bad in [command.replace("aarch64", "x86_64"), command.replace("share=on", "share=off"),
                    command.replace("tcg,thread=multi", "whpx"), command + " hostfwd=tcp::22-:22"]:
            with self.assertRaises(ValueError):
                lab.check_command(bad)

    def test_cache_change_must_preserve_firmware_and_only_touch_one_option(self):
        stock = ("# version A\nqemu-system-aarch64.exe -machine vmapple,uuid=0x1 "
                 "-accel tcg,thread=multi -object memory-backend-ram,share=on "
                 "-device reims-graphics-pci -device loader,file=Config-one.cpio")
        new = stock.replace("version A", "version B").replace("multi", "multi,tb-size=1536")
        lab.verify_cache_command(stock, new, 1536)
        for bad in (stock, new.replace("one.cpio", "two.cpio"), new + " -accel tcg",
                    new.replace("1536", "2048"), new + " hostfwd=tcp::22-:22"):
            with self.assertRaises(ValueError):
                lab.verify_cache_command(stock, bad, 1536)

    def test_cache_controller_requires_local_digest_before_execution(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(lab, "invoke") as run:
            exe = Path(temp) / "reims-ctl-cache.exe"
            exe.write_bytes(b"changed")
            exe.with_suffix(".sha256").write_text("0"*64)
            with self.assertRaises(ValueError):
                lab.cache_controller(Path(temp) / "reims-ctl.exe", 1536)
            run.assert_not_called()

    def test_foreign_vm_is_rejected(self):
        with patch.object(lab, "invoke", return_value='[{"name":"arm27","dir":"somewhere_else"}]'):
            with self.assertRaises(ValueError):
                lab.state("ctl")


if __name__ == "__main__":
    unittest.main()
