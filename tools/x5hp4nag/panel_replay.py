"""Replay two cached BOE modes against pinned nullarc code on a CPU with simulated MMIO."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import tempfile

from panel import cached_edid, read_edid


FILES = {
    'src/phxaccel/accel/phxfb.cpp': '7c05ad5a2a97e63bafb32d396e652cc2e2462dfe7653716570f460071455e4e6',
    'src/phxaccel/accel/phx_panel_timing.h': '940cf03cada4fc876733dfae95a0b6112d6324baceb781c2e19b0d99f872859b',
    'tests/upstream34_panel_callbacks.cpp': 'ca5bbcae7dead55cbed361c9817ce0f69116dcc82ab7ef87943c4254d4e516f7',
    'tests/test_upstream34_panel_timing.cpp': '3ee21aa69e1d02d5e496c4af1b3bf17068fd78e85b5e6456052167559d6adcfd',
}


def method(source, signature):
    start = source.index(signature)
    depth = 1
    end = source.index('{', start) + 1
    while depth:
        depth += (source[end] == '{') - (source[end] == '}')
        end += 1
    return source[start:end].replace(' override', '')


def inputs(root, stage):
    for name, digest in FILES.items():
        src = (root / name).resolve(strict=True)
        if not src.is_relative_to(root):
            raise ValueError('File outside source tree')
        data = src.read_bytes().replace(b'\r\n', b'\n')
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError('Use the pinned nullarc source with LF endings: ' + name)
        dest = stage / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    source = (stage / 'src/phxaccel/accel/phxfb.cpp').read_text(encoding='utf-8')
    harness = (stage / 'tests/upstream34_panel_callbacks.cpp').read_text(encoding='utf-8')
    for slot, signature in [('REFRESH', 'void measureRefresh()'),
                            ('TIMING', 'IOReturn getTimingInfoForDisplayMode(')]:
        harness = harness.replace('// ACTUAL_' + slot + '_METHOD', method(source, signature))
    # MinGW does not provide BSD bzero. This shim is confined to the CPU test double.
    return '#ifdef _WIN32\n#define bzero(p,n) std::memset(p,0,n)\n#endif\n' + harness


def with_panel(harness, modes):
    by_rate = {t.refresh_mhz: t for t in modes}
    if sorted(by_rate) != [60000, 120000] or len(modes) != 2:
        raise ValueError('Unexpected refresh list')
    t = by_rate[120000]
    if (t.synthetic_otg() != by_rate[60000].synthetic_otg() or
            (t.h_total, t.v_total, t.h_front, t.h_sync, t.v_front, t.v_sync,
             t.h_positive, t.v_positive, t.pixel_clock_hz, by_rate[60000].pixel_clock_hz)
            != (2720, 1700, 48, 32, 6, 6, True, False, 554880000, 277440000)):
        raise ValueError('Review this timing against the panel before replaying')
    # Only change the fixture and its expectations. No driver method is edited.
    constructor = harness.index('const uint32_t values[] = {') + len('const uint32_t values[] = {')
    end = harness.index('};', constructor)
    values = ','.join(hex(v) for v in t.synthetic_otg())
    setup = harness[:constructor] + values + harness[end:harness.index('int main()')]
    tests = harness[harness.index('int main()'):]
    for old, new in [('1694', str(t.v_total)), ('552921600', str(t.pixel_clock_hz)),
                     ('verticalBlanking == 94', 'verticalBlanking == 100'),
                     ('verticalSyncOffset == 3', 'verticalSyncOffset == 6'),
                     ('&& !t.horizontalSyncConfig', '&& t.horizontalSyncConfig == kIOSyncPositivePolarity')]:
        if old not in tests:
            raise ValueError('Unexpected upstream fixture')
        tests = tests.replace(old, new)
    return setup + tests


def run(root, edid):
    with tempfile.TemporaryDirectory() as directory:
        stage = Path(directory).resolve()
        harness = inputs(root.resolve(strict=True), stage)
        panel = with_panel(harness, read_edid(edid))
        for name, content in [('tests/test_upstream34_panel_timing', None), ('original', harness), ('boe', panel)]:
            print('CPU only:', name, flush=True)
            file = stage / (name + '.cpp')
            if content:
                file.write_text(content, encoding='utf-8')
            program = stage / 'test.exe'
            subprocess.run(['clang++', '-std=c++17', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-omit-frame-pointer',
                            '-Isrc/phxaccel', str(file), '-o', str(program)], cwd=stage, check=True, timeout=120)
            subprocess.run([str(program)], cwd=stage, check=True, timeout=30)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('nullarc', type=Path)
    parser.add_argument('--edid', type=Path)
    args = parser.parse_args()
    run(args.nullarc, args.edid.read_bytes() if args.edid else cached_edid())
