"""Read only numerical counters from a completed Reims session. No launch args or IDs."""
import json
from pathlib import Path
import re
import sys

PATTERNS = [
    (r"frames: (\d+) presented after the first; over-copies a frame mean ([.\d]+) worst (\d+); "
     r".*?; bytes mean ([.\d]+) worst (\d+); submissions mean ([.\d]+) worst (\d+);",
     ("presented_after_first", "mean_extra_copies", "max_extra_copies", "mean_extra_bytes",
      "max_extra_bytes", "mean_submissions", "max_submissions")),
    (r"completed handlers on rt's completion thread: (\d+) run, p50 ([.\d]+) ms, "
     r"p99 ([.\d]+) ms, max ([.\d]+) ms, over 1 ms (\d+), over 16 ms (\d+)",
     ("handlers", "p50_ms", "p99_ms", "max_ms", "over_1ms", "over_16ms")),
    (r"pipelines: (\d+) created; finished (\d+) \(([.\d]+) ms\); first-use waits "
     r"(\d+) \(([.\d]+) ms, longest ([.\d]+) ms\)",
     ("created", "finished", "build_time_ms", "first_waits", "first_wait_total_ms", "first_wait_max_ms")),
    (r"consumer allocations: (\d+) calls, ([.\d]+) ms in all, longest ([.\d]+) ms; "
     r"block-maker waits (\d+), longest ([.\d]+) ms",
     ("allocations", "allocation_total_ms", "allocation_max_ms", "block_waits", "block_wait_max_ms")),
]


def parse(lines):
    groups = {}
    for line in lines:
        if not line.startswith('reims-vgpu: rt-diag '):
            continue
        line = line[len('reims-vgpu: rt-diag '):]
        for regex, keys in PATTERNS:
            m = re.match(regex, line)
            if m:
                values = [float(n) if '.' in n else int(n) for n in m.groups()]
                if values[0]:
                    groups.setdefault(keys[0], []).append(dict(zip(keys, values)))
                break
    return groups


if __name__ == '__main__':
    for name in sys.argv[1:]:
        with Path(name).open(encoding='utf8', errors='ignore') as f:
            print(json.dumps(parse(f), ensure_ascii=False))
