#!/bin/sh
# Only for the disposable, offline HAO lab. No sudo. Default is read-only.
set -eu
export PATH=/usr/bin:/bin:/usr/sbin:/sbin
stop() { printf '%s\n' "$*" >&2; exit 1; }
[ "$(uname -sm)" = "Darwin x86_64" ] && [ "$(id -un)" = reimslab ] &&
    [ "$(id -u)" = 501 ] || stop "Use the local x86 test account"
domain=gui/501
label=com.apple.WindowManager.agent
service=$domain/$label
state() {
    launchctl print-disabled "$domain" | grep -F "\"$label\"" || echo "No override listed"
    if launchctl print "$service" >/dev/null 2>&1; then
        launchctl print "$service" | grep -E '^[[:space:]]*(state|runs|last exit code|last terminating signal) = ' || :
    else
        echo "Service not loaded"
    fi
}
case "${1:-status}" in
    ''|status) state; exit 0 ;;
    restore)
        launchctl enable "$service"
        state
        echo "Log out and back in to restore window management."
        exit 0 ;;
    session|apply) ;;
    *) stop "Choose status, session, apply or restore" ;;
esac
[ "$(sw_vers -buildVersion)" = 26B131 ] && [ -f /usr/local/bin/hao ] ||
    stop "Only tested with HAO on 26B131"
# Require evidence from the same crash report, never infer failure from UI lag.
found=no
for file in "$HOME"/Library/Logs/DiagnosticReports/WindowManager-*.ips; do
    [ -f "$file" ] && [ ! -L "$file" ] || continue
    if grep -q '26B131' "$file" && grep -q 'EXC_BAD_INSTRUCTION' "$file" &&
        grep -q 'SIGILL' "$file" && grep -q 'hao_swift_objects_result' "$file"; then
        found=yes
        break
    fi
done
[ "$found" = yes ] || stop "No matching HAO WindowManager crash found"
# Keep WindowServer and Finder running. Stage Manager and window tiling may be unavailable.
if launchctl print "$service" >/dev/null 2>&1; then
    launchctl bootout "$service"
fi
if [ "$1" = apply ]; then
    launchctl disable "$service"
    echo "Test account only. Run with restore before changing OS or HAO version."
fi
state
