#!/bin/zsh
# Run only in the guest, from a dedicated removable test volume.
set -u
cd "$(dirname "$0")" || exit 1
stage=$(/usr/bin/mktemp -d /tmp/office26.XXXXXXXX) || exit 1
trap '/bin/rm -f "$stage/METALCHK" "$stage/MEETING"; /bin/rmdir "$stage"' EXIT
/bin/cp METALCHK MEETING "$stage/" && /bin/chmod 700 "$stage/METALCHK" "$stage/MEETING" || exit 1
{
    /usr/bin/sw_vers
    /usr/bin/uname -m
    /bin/date -u
    "$stage/METALCHK" compute
    echo "compute_exit=$?"
    "$stage/METALCHK" draw
    echo "draw_exit=$?"
    /bin/date -u
    for mode in hardware auto bounded drain; do
        for h in 720 1080; do
            "$stage/MEETING" "$h" "$mode"
            echo "meeting_${mode}_${h}_exit=$?"
        done
    done
    /bin/date -u
    LC_ALL=C /usr/sbin/system_profiler SPDisplaysDataType | /usr/bin/grep -Ei 'Metal|Radeon|Reims|VRAM|Chipset Model|Resolution:|GPU|显存|分辨率'
    echo TEST_FINISHED
} 2>&1 | /usr/bin/tee RESULT.TXT
/bin/sync
