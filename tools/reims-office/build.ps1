# Build the guest tests and both tiny diskless probes on an x64 Windows host.
param([string]$Work = 'D:\Reims-macOS27\work',
      [string]$ZigRoot = '', [string]$Lld = '')
$ErrorActionPreference = 'Stop'
$Work = (Resolve-Path -LiteralPath $Work).Path
if ($Work -notmatch '^[D-Zd-z]:\\') { throw 'Choose a local data drive.' }
if (-not $ZigRoot) { $ZigRoot = Join-Path $Work 'metal\zig-x86_64-windows-0.15.2' }
if (-not $Lld) { $Lld = Join-Path $Work 'engine\rust\lib\rustlib\x86_64-pc-windows-msvc\bin\rust-lld.exe' }
$zig = Join-Path $ZigRoot 'zig.exe'
$sdk = Join-Path $ZigRoot 'lib\libc\darwin'
$lab = Join-Path $Work 'office'
$env:TEMP = $env:TMP = Join-Path $lab 'tmp'
$env:ZIG_GLOBAL_CACHE_DIR = Join-Path $Work 'metal\cache\zig'
$env:ZIG_LOCAL_CACHE_DIR = Join-Path $Work 'metal\cache\local'
New-Item -ItemType Directory -Path $env:TMP -Force | Out-Null
Push-Location -LiteralPath $lab
try {
    foreach ($arch in 'x86_64','aarch64') {
        $load = if ($arch -eq 'x86_64') { '0xf0000' } else { '0x41000000' }
        & $zig cc -target "$arch-freestanding-none" -c "$PSScriptRoot\loop.S" -o "$arch.o"
        if ($LASTEXITCODE) { throw "Failed to assemble $arch" }
        & $Lld -flavor gnu --image-base=0 --oformat=binary "-Ttext=$load" "$arch.o" -o "$arch.bin"
        if ($LASTEXITCODE) { throw "Failed to link $arch" }
    }
    $sources = @{
        meeting = "$PSScriptRoot\meeting.c"
        metalcheck = "$PSScriptRoot\..\reims-arm64\metal\metalcheck.c"
    }
    foreach ($name in $sources.Keys) {
        & $zig cc -target x86_64-macos.14.0 -O2 -Wall -Wextra -Werror -c $sources[$name] -o "$name.o"
        if ($LASTEXITCODE) { throw "Failed to compile $name" }
        & $Lld -flavor darwin -arch x86_64 -platform_version macos 14.0 14.0 -adhoc_codesign "-L$sdk" -lSystem "$name.o" -o "$name-signed"
        if ($LASTEXITCODE) { throw "Failed to link $name" }
    }
} finally {
    Pop-Location
}
