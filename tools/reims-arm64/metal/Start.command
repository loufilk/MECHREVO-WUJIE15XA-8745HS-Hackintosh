#!/bin/zsh
# Run from the removable REIMSLAB volume. Only machine model/OS/graphics and test metrics are collected.
set -u
cd "$(dirname "$0")" || exit 1
OUT="$PWD/RESULT.TXT"
TMP=$(/usr/bin/mktemp -d /tmp/reimscheck.XXXXXXXX) || exit 1
trap '/bin/rm -f "$TMP/metalcheck"; /bin/rmdir "$TMP"' EXIT
/bin/cp ./METALCHK "$TMP/metalcheck" && /bin/chmod 700 "$TMP/metalcheck" || exit 1
{
    echo "REIMS LAB - ARM64 METAL"
    /usr/bin/sw_vers
    /usr/bin/uname -m
    /bin/date -u
    echo "COMPUTE"
    "$TMP/metalcheck" compute
    echo "compute_exit=$?"
    /bin/date -u
    echo "RENDER"
    "$TMP/metalcheck" draw
    echo "draw_exit=$?"
    /bin/date -u
    echo "DISPLAY"
    LC_ALL=C /usr/sbin/system_profiler SPDisplaysDataType | /usr/bin/grep -E -i 'Metal|Radeon|Reims|VRAM|Chipset Model|Resolution:|GPU|图形|显存|分辨率' || true
    /bin/date -u
    echo "TEST_FINISHED"
} 2>&1 | /usr/bin/tee "$OUT"
/bin/sync
echo "Eject REIMSLAB in Finder to collect RESULT.TXT."
