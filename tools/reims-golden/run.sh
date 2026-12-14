#!/bin/bash
# Run in the disposable guest only. No SSH server or login item required.
set -euo pipefail
cd /private/var/tmp/gglab
base=http://10.0.2.2:33576
curl -fsS "$base/build.py" -o build.py
curl -fsS "$base/driver.py" -o driver.py
export PYTHONDONTWRITEBYTECODE=1
export LC_ALL=en_US.UTF-8
/usr/bin/caffeinate -dimsu bin/python3.12 -I -B -u build.py "$@" 2>&1 | tee build.log | while IFS= read -r line; do
    printf '%s\n' "$line"
    case "$line" in
        "STEP "*|"FAIL "*|"ERROR "*|*"Error:"*|*"No such file"*|"DONE "*|"Warning:"*|*"failed:"*) printf '%s' "${line:0:1200}" | curl -fsS --max-time 4 --data-binary @- "$base/result" >/dev/null || true ;;
    esac
done
