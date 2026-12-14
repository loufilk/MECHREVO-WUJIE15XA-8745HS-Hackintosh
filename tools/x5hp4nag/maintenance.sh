#!/bin/bash
# For the stock 0.4.0-alpha package only. No writes in the default mode.
set -eu
export PATH=/usr/bin:/bin:/usr/sbin:/sbin
fail() { printf '%s\n' "$*" >&2; exit 1; }
[ "$(uname -s)" = Darwin ] || fail "Run on macOS Tahoe."
case "$(sw_vers -productVersion)" in 26.*) ;; *) fail "Expected macOS 26." ;; esac
plugin=/System/Library/CoreServices/CoreTypes.bundle/Contents/Library/PhxGPU
links=/Library/GPUBundles
driver=/Library/Extensions/PhxAccel.kext/Contents/MacOS/PhxAccel
kit=$(cd "$(dirname "$0")" && pwd)
zip=nullarc-0.4.0-alpha.zip
digest=dcfeaa04917719683487b24259933b6ea84513a840cc862a68cd91205af47bbb

probe() {
    label=$1
    shift
    if "$@" >/dev/null 2>&1; then printf 'FOUND   %s\n' "$label"
    else printf 'CHECK   %s\n' "$label"; fi
}
audit() {
    sw_vers
    csrutil status
    pmset -g batt
    pmset -g custom | grep -E 'Battery Power|AC Power|hibernatemode|displaysleep| sleep ' || :
    devices=$(ioreg -p IOService -w 0)
    for service in VoodooI2CHIDDevice AppleSmartBattery AppleHDAController PhxBringup NMXAccel; do
        probe "$service" grep -F "$service" <<<"$devices"
    done
    probe "PhxAccel on disk" test -f "$driver"
    probe "Metal plugin signature" codesign --verify --strict "$plugin/NVMTLDriver.bundle"
    probe "Mesa RADV" test -s "$plugin/nvmtl/libvulkan_radeon.dylib"
    probe "YT6801 extension listed" bash -c 'systemextensionsctl list | grep -i yt6801'
    if [ -e /Users/Shared/gpu/phxboot-off ]; then echo "GPU disabled by phxboot"; fi
    system_profiler SPDisplaysDataType | grep -Ei 'Metal|780M|Hz|2560' || :
    echo "Presence checks only. Verify gestures, actual playback, charging and network traffic separately."
}

restore_plugin() {
    [ "$(id -u)" -eq 0 ] || fail "Use sudo for restore-plugin."
    [ ! -e "$plugin" ] && [ ! -L "$plugin" ] || fail "Existing or partial installation; refusing to overwrite."
    [ -f "$driver" ] || fail "No existing PhxAccel installation."
    for part in NVMTLDriver.bundle nvmtl; do
        [ "$(readlink "$links/$part")" = "$plugin/$part" ] || fail "Unexpected link: $part"
    done

    # Never restore from a shared, unverified backup. Verify a private copy,
    # and check the installed accelerator before touching the destination.
    umask 077
    scratch=$(mktemp -d /private/var/tmp/x5restore.XXXXXXXX)
    trap 'rm -rf "$scratch"' EXIT
    cp "$kit/$zip" "$scratch/release.zip"
    actual=$(shasum -a 256 "$scratch/release.zip" | awk '{print $1}')
    [ "$actual" = "$digest" ] || fail "Release digest mismatch."
    ditto -x -k "$scratch/release.zip" "$scratch/files"
    src=$scratch/files/nullarc-0.4.0-alpha
    cmp -s "$driver" "$src$driver" || fail "Different PhxAccel build. Use the matching installer."
    [ -s "$src/PhxGPU/nvmtl/libvulkan_radeon.dylib" ] || fail "Incomplete Mesa bundle."
    stage=$(mktemp -d "$(dirname "$plugin")/.x5gpu.XXXXXXXX")
    trap 'rm -rf "$scratch" "$stage"' EXIT
    ditto "$src/PhxGPU" "$stage/PhxGPU"
    chown -R root:wheel "$stage/PhxGPU"
    chmod -R go-w,a+rX "$stage/PhxGPU"
    codesign --force --sign - "$stage/PhxGPU/NVMTLDriver.bundle"
    codesign --verify --strict "$stage/PhxGPU/NVMTLDriver.bundle"
    [ ! -e "$plugin" ] && [ ! -L "$plugin" ] || fail "Destination changed."
    mv "$stage/PhxGPU" "$plugin"
    echo "Stock PhxGPU restored. Run the audit. No NVRAM or phxboot state was changed."
}

case "$#" in 0) audit ;; 1)
    case "$1" in
        audit) audit ;;
        restore-plugin) restore_plugin ;;
        *) fail "Usage: bash maintenance.sh [audit|restore-plugin]" ;;
    esac ;;
    *) fail "Expected at most one argument." ;;
esac
