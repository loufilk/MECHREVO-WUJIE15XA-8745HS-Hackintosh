#!/bin/sh
set -eu
cd "$(dirname "$0")"
f=$(mktemp -t mthao)
trap 'rm -f "$f"' EXIT
sw_vers -buildVersion
uname -m
file M MA
printf 'arch type library_ms pipeline_ms workload\n'
for test in compute draw; do
  for exe in M MA MA M M MA MA M; do
   if ./"$exe" "$test" "$PWD/L26" >"$f" 2>&1; then
    awk -v v=$exe -v mode=$test 'BEGIN{ok=0} /^(library_load_ms|shader_compile_ms)=/{split($1,a,"="); lib=a[2]} /^(compute|render)_pipeline_ms=/{split($1,a,"="); pipe=a[2]} /^PASS Metal compute:/{ok=1} /^compute_submit_to_complete/{split($5,a,"=");score=a[2]} /^draw_end/{split($2,a,"=");score=a[2];ok=($4=="frames=180")} END{if (!ok || !score || !pipe || !lib) exit 7;print v,mode,lib,pipe,score}' "$f" || { tail -n 7 "$f";exit 8; }
   else echo "$test $exe rejected"; tail -n 5 "$f"; exit 9; fi
  done
done
echo END-HAO-AB
