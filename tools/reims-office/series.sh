#!/bin/sh
# Read-only test media. Only the transient per-run report is written to the guest.
set -eu
cd "$(dirname "$0")"
check=${CHECK_PROGRAM:-./CHECK}
case ${1:-pair} in
    pair) modes='720:hardware 1080:hardware 720:auto 1080:auto 720:verify 1080:verify' ;;
    mix) modes='1080:verify 720:verify 1080:verify 720:verify'
         open "$HOME/lab27/Office.html" ;;
    *) exit 2 ;;
esac
case ${2:-1} in 1|2|3|4|5|6|7|8|9|10|12|15|20) times=${2:-1} ;; *) exit 2 ;; esac
tmp=$(mktemp -d "${TMPDIR:-/tmp}/reims-check.XXXXXXXX")
trap 'rm -f "$tmp/frame" "$tmp/data"; rmdir "$tmp"' EXIT
printf 'height mode p95_ms late hw_encode hw_decode decoded checked max_err\n'
i=0
while [ "$i" -lt "$times" ]; do
    i=$((i + 1))
    for item in $modes; do
        if ! "$check" "${item%:*}" "${item#*:}" >"$tmp/frame"; then
            cat "$tmp/frame"
            exit 3
        fi
        awk -v req="$item" '{for(i=1;i<=NF;i++) if(split($i,a,"=")==2) v[a[1]]=a[2]}
          END {
            if (v["height"] ":" v["mode"]!=req || v["frames"]!=180 || v["bytes"]+0<=0 ||
                v["hw_enc"]!="yes" || v["hw_dec"]!="yes" || v["decoded_size_ok"]!="180/180" ||
                v["encode_p95_ms"]+0<=0 || v["late"] !~ /^[0-9]+\/150$/ || v["late"]+0>150) exit 4
            if (v["mode"]=="verify" && (v["checked_frames"]!="180/180" ||
                v["YCbCr_max_error"] !~ /^[0-9]+$/ || v["YCbCr_max_error"]+0>20)) exit 5
            print v["height"],v["mode"],v["encode_p95_ms"],v["late"],v["hw_enc"],v["hw_dec"],
                  v["decoded_size_ok"],v["checked_frames"],v["YCbCr_max_error"]
          }' "$tmp/frame" >>"$tmp/data"
        tail -n 1 "$tmp/data"
    done
done
awk '{n[$1]++; if ($3>m[$1]) m[$1]=$3; late[$1]+=$4; if ($2=="verify") checked[$1]+=180;
      if ($9+0>err) err=$9} END {for(h in n) printf "%sp runs=%d worst_p95=%.2f late=%d/%d checked=%d\n",h,n[h],m[h],late[h],150*n[h],checked[h];
      printf "PASS %d frames, max observed YCbCr error=%d\n",NR*180,err}' "$tmp/data"
