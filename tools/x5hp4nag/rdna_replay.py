"""Replay pinned nullarc queue and memory tests with a synthetic X5 panel. CPU only."""
import argparse
import hashlib
from pathlib import Path
import subprocess
import tempfile

from panel import cached_edid, read_edid


FILES = {
    'src/amd/phx_topology.h': '28445bee8fc0f13a08aa52f114e4570ab6d6b8c068421dd10cf16023c06014d5',
    'src/amd/rdna3_dcn314_scanout.cpp': '57379cec3a1e65ee2144cb95490af9c0f1cf9f54ac551f0dd035ad90e0efa7e9',
    'src/amd/rdna3_dcn314_scanout.h': '2ecd962fffb783377bc492ed85b90872e4f2d66ad76a1253277116db7269fd3f',
    'src/amd/rdna3_ip_blocks.cpp': 'c6727ca23c98a623492c8f63590ad4a06b4bea99ca2a5e5e4bb91ad4f94c5f41',
    'src/amd/rdna3_ip_blocks.h': '243dc1f11957bd662ac8b1bd4cf25cfac6c600fc9334fa752f727507cf46c9fc',
    'src/amd/rdna3_ip_discovery.cpp': '32869bdfecf6b0ce1089a0e5ef39ff71d585fc24cf017338c1c2d1b06499fc8f',
    'src/amd/rdna3_ip_discovery.h': '9abc8446b7f1a23d2fae2fff4faf005eddeaf8648287752baad83a93c2e996a3',
    'src/amd/rdna3_rebar_uma.cpp': 'e91d6b828d8cea090f17b3e07de300ca79204dc78fbb23467705c175d9becf26',
    'src/amd/rdna3_rebar_uma.h': '0e8a7e88660129942072d5ba8d4ee9527be5503e585c805d52769ee27a5a32f6',
    'src/amd/rdna3_ucode_extract.h': 'c48abb0f9aaf3a3d29ba7365eb5fcdf7123ef7a40777cc4786f5db630b3b181c',
    'src/amd/rdna3_ucode_psp.h': '1fdab57eab460787a7d7fda808ab8d32298d51dc0d8b54997ae1e52a9460a7c1',
    'src/phxbringup/PhxGpuQueue.h': 'c719d777d9cfd35271d54d0a2000bb7119fd62853d41f1c105ef2e2d446a9cf4',
    'src/phxbringup/PhxNativeABI.h': 'cb37e93dcab4faf8c9e672ad04793f2e363ae1e815c9913251cebcff5cd42c90',
    'src/phxbringup/PhxPendingFences.h': '8296619ca8d4be10f5d9bb6814262d74ba74d28ee7740591591964c0687281b1',
    'tests/test_phx_gpu_queue.cpp': '766ce1dd232a5a32a785127d042b6cd5b221693e287465bbf8deddb4884767aa',
    'tests/test_phx_pending_fences.cpp': '63f20013f2f8e0dfc266248cba650c6bce94cdc8c197321a1cf168c149a4636e',
    'tests/test_phx_topology.cpp': 'aad14342730f6d40f2d6189bcf25b682f27be7a404aa4bdf5ff80ff5419cc948',
    'tests/test_rdna3_discovery_uma.cpp': '95522d613a210253227ae9749cab841a187c0a75be6bb955ce068e863499ba11',
    'tests/test_rdna3_ip_dcn.cpp': '858e8256ee994491ca05e66cd7b03ab4d1ee58753659866d575349c1687a9a8a',
}

CASES = {
    'phx_gpu_queue': [],
    'phx_pending_fences': [],
    'phx_topology': [],
    'rdna3_discovery_uma': ['ip_discovery', 'rebar_uma'],
    'rdna3_ip_dcn': ['ip_blocks', 'dcn314_scanout', 'rebar_uma'],
    'x5': ['dcn314_scanout', 'rebar_uma'],
}


def prepare(root, stage):
    for name, digest in FILES.items():
        src = (root / name).resolve(strict=True)
        if not src.is_relative_to(root):
            raise ValueError('Unexpected source target')
        data = src.read_bytes().replace(b'\r\n', b'\n')
        if hashlib.sha256(data).hexdigest() != digest:
            raise ValueError('Expected nullarc e1bbe9d input ' + name)
        dest = stage / name
        dest.parent.mkdir(exist_ok=True, parents=True)
        with dest.open('xb') as out:
            out.write(data)
    fixture = Path(__file__).with_name('rdna_fixture.cpp')
    (stage / 'tests/test_x5.cpp').write_bytes(fixture.read_bytes())


def arguments(modes):
    if sorted(t.refresh_mhz for t in modes) != [60000, 120000]:
        raise ValueError('Expected both BOE0D6C modes')
    for t in modes:
        if (t.width, t.height, t.h_total, t.v_total, t.h_front, t.h_sync, t.v_front, t.v_sync,
                t.h_positive, t.v_positive) != (2560, 1600, 2720, 1700, 48, 32, 6, 6, True, False):
            raise ValueError('Review the EDID before using this fixture')
        if t.pixel_clock_hz * 1000 != t.h_total * t.v_total * t.refresh_mhz:
            raise ValueError('Unexpected pixel clock')
    return [str(t.pixel_clock_hz) for t in sorted(modes, key=lambda t: t.refresh_mhz)]


def run(root, edid):
    clocks = arguments(read_edid(edid))
    with tempfile.TemporaryDirectory() as tmp:
        stage = Path(tmp).resolve()
        prepare(root.resolve(strict=True), stage)
        for case, extra in CASES.items():
            print('CPU simulation', case, flush=True)
            program = stage / (case + '.exe')
            subprocess.run(['clang++', '-std=c++17', '-O1', '-g', '-Wall', '-Wextra', '-Werror',
                            '-fsanitize=address,undefined', '-fno-sanitize-recover=all', '-fno-omit-frame-pointer',
                            '-Isrc', '-Isrc/amd', f'tests/test_{case}.cpp',
                            *(f'src/amd/rdna3_{s}.cpp' for s in extra), '-o', str(program)],
                           cwd=stage, check=True, timeout=120)
            subprocess.run([str(program)] + (clocks if case == 'x5' else []), cwd=stage, check=True, timeout=30)
        print('PASS', len(CASES), 'CPU simulations')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('nullarc', type=Path)
    parser.add_argument('--edid', type=Path)
    args = parser.parse_args()
    run(args.nullarc, args.edid.read_bytes() if args.edid else cached_edid())
