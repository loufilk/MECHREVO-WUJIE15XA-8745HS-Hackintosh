#!/bin/sh
set -eu
cd "$(dirname "$0")"
f=$(mktemp -t mtbench)
trap 'rm -f "$f"' EXIT
printf 'type method library_ms pipeline_ms workload\n'
order="src 26 14 14 26 src 26 src 14 src 14 26"
if [ "${1:-}" = reverse ]; then order="26 14 src src 14 26 14 26 src 26 src 14"; fi
for test in compute draw; do
  for version in $order; do
   if [ "$version" = src ]; then set --; else set -- "$PWD/L$version"; fi
   if ./M "$test" "$@" >"$f" 2>&1; then
    awk -v v=$version -v mode=$test 'BEGIN{ok=0} /^(library_load_ms|shader_compile_ms)=/{split($1,a,"="); lib=a[2]} /^(compute|render)_pipeline_ms=/{split($1,a,"="); pipe=a[2]} /^PASS Metal compute:/{ok=1} /^compute_submit_to_complete/{split($5,a,"=");score=a[2]} /^draw_end/{split($2,a,"=");score=a[2];ok=($4=="frames=180")} END{if (!ok || !score || !pipe || !lib) exit 7;print mode,v,lib,pipe,score}' "$f" || { tail -n 7 "$f";exit 8; }
   else echo "$test $version rejected"; tail -n 3 "$f"; exit 9; fi
  done
done
echo END-METAL-AB
