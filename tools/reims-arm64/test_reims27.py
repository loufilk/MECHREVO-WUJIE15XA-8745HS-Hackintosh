import contextlib
import hashlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import fetch
import reims27 as lab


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

    def test_foreign_vm_is_rejected(self):
        with patch.object(lab, "invoke", return_value='[{"name":"arm27","dir":"somewhere_else"}]'):
            with self.assertRaises(ValueError):
                lab.state("ctl")


if __name__ == "__main__":
    unittest.main()
