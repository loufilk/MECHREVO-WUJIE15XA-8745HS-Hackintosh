"""Read BOE0D6C base EDID timings. No serial output, driver installation or display writes."""
from dataclasses import asdict, dataclass
from pathlib import Path
import argparse
import json

MODEL = 'BOE0D6C'


@dataclass(frozen=True)
class Timing:
    width: int
    height: int
    h_total: int
    v_total: int
    h_front: int
    h_sync: int
    v_front: int
    v_sync: int
    h_positive: bool
    v_positive: bool
    pixel_clock_hz: int

    @property
    def refresh_mhz(self):
        pixels = self.h_total * self.v_total
        return (self.pixel_clock_hz * 1000 + pixels // 2) // pixels

    def synthetic_otg(self):
        """DCN 3.1.4, scan starts at sync. CPU fixture only, no MMIO addresses."""
        def axis(active, total, front, sync, positive):
            start = total - front
            return (total - 1, start | ((start - active) << 16), sync << 16, int(not positive))
        return (*axis(self.width, self.h_total, self.h_front, self.h_sync, self.h_positive),
                *axis(self.height, self.v_total, self.v_front, self.v_sync, self.v_positive),
                1, 0, 0)

    def report(self):
        return asdict(self) | {'refresh_millihertz': self.refresh_mhz}


def decode_dtd(row):
    if len(row) != 18:
        raise ValueError('Truncated detailed timing descriptor')
    clock = int.from_bytes(row[:2], 'little') * 10000
    if not clock:
        return None
    # Fixed progressive panel with separate digital sync, no stereo or border.
    if row[17] & 0xf9 != 0x18 or any(row[15:17]):
        raise ValueError('Unsupported sync, stereo, border or interlace')
    w = row[2] | (row[4] & 0xf0) << 4
    hb = row[3] | (row[4] & 15) << 8
    h = row[5] | (row[7] & 0xf0) << 4
    vb = row[6] | (row[7] & 15) << 8
    front_x = row[8] | (row[11] & 0xc0) << 2
    sync_x = row[9] | (row[11] & 0x30) << 4
    front_y = row[10] >> 4 | (row[11] & 12) << 2
    sync_y = row[10] & 15 | (row[11] & 3) << 4
    if (not all((w, h, front_x, sync_x, front_y, sync_y)) or front_x + sync_x > hb
            or front_y + sync_y > vb):
        raise ValueError('Invalid active area or blanking interval')
    t = Timing(w, h, w + hb, h + vb, front_x, sync_x, front_y, sync_y,
               bool(row[17] & 2), bool(row[17] & 4), clock)
    if not 24000 <= t.refresh_mhz <= 360000:
        raise ValueError('Implausible panel refresh')
    return t


def read_edid(data):
    if not (128 <= len(data) <= 32768 and len(data) % 128 == 0
            and data[:8] == bytes.fromhex('00ffffffffffff00')):
        raise ValueError('Invalid EDID header or length')
    size = (data[126] + 1) * 128
    # The Windows cache can append a zero block beyond the declared DisplayID extension.
    if len(data) < size or any(data[size:]):
        raise ValueError('Extension count or trailing data mismatch')
    if any(sum(data[i:i+128]) % 256 for i in range(0, size, 128)):
        raise ValueError('Bad EDID checksum')
    if data[8:12] != bytes.fromhex('09e56c0d') or data[18:20] != b'\x01\x04' or not data[20] & 128:
        raise ValueError('Expected digital BOE0D6C EDID 1.4')
    modes = tuple(t for i in range(54, 126, 18) if (t := decode_dtd(data[i:i+18])))
    if not modes or any((t.width, t.height) != (2560, 1600) for t in modes):
        raise ValueError('Unexpected base panel mode')
    return modes


def cached_edid():
    import winreg
    root = rf'SYSTEM\CurrentControlSet\Enum\DISPLAY\{MODEL}'
    candidates = set()
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, root) as display:
        for i in range(winreg.QueryInfoKey(display)[0]):
            try:
                key = winreg.EnumKey(display, i) + r'\Device Parameters'
                with winreg.OpenKey(display, key) as regs:
                    data, kind = winreg.QueryValueEx(regs, 'EDID')
            except FileNotFoundError:
                continue
            if kind == winreg.REG_BINARY:
                candidates.add(data)
    if len(candidates) != 1:
        raise ValueError('Expected a single cached EDID for this panel')
    return candidates.pop()


if __name__ == '__main__':
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--edid', type=Path, help='Binary EDID file instead of the Windows cache')
    args = p.parse_args()
    data = args.edid.read_bytes() if args.edid else cached_edid()
    print(json.dumps({'model': MODEL, 'declared_extensions': data[126] if len(data) >= 128 else None,
                      'base_timings': [t.report() for t in read_edid(data)],
                      'active_refresh_measured': False}, indent=2))
