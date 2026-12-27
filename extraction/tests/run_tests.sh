#!/bin/bash
# The reader scenarios need a Python with the unicorn package: set PY to it.
# Runs all scenarios at the same time, each on its own loopback address. Usage: run_tests.sh WORKDIR [SUBNET]
# Everything goes into a new folder inside WORKDIR, so nothing that is already there is touched.
mkdir -p "${1:?give a work folder}" && W=$(mktemp -d "$(cd "$1" && pwd)/sense-tests-XXXXXX") || exit 1; echo "Results in $W"
cd "$(dirname "$0")"; N="${2:-127.0.0}"; PSX=${PSX:-pwsh}
one() { # scenario expected-exit expected-text host-number script-args...
  local s=$1 want=$2 text=$3 ip=$N.$4 truth=""; shift 4; local d="$W/$s"
  timeout 110 "${PY:-python}" sim_monitor.py 5555 "$s" "$ip" > "$d.sim" 2>&1 & local sim=$!
  for _ in $(seq 80); do grep -q ready "$d.sim" 2>/dev/null && break; sleep 0.1; done
  if [ "$s" = oldclass ]; then     # same window as an older script version: its class with long lines is still loaded
    timeout 100 "$PSX" -NoProfile -Command "Add-Type 'public static class SensePad { public static void Make(string p, int n, uint s) { byte[] b = new byte[n]; for (int i = 0; i < n; i++) b[i] = (byte)(i % 4096 == 4095 ? 10 : 65); System.IO.File.WriteAllBytes(p, b); } public static int Leftover(string p, uint s) { return 0; } }'; & ../sense-dump.ps1 -Port 'tcp:$ip:5555' -RouterIp '$ip' -OutDir '$(cygpath -w "$d")'; exit \$LASTEXITCODE" > "$d.out" 2>&1; local rc=$?
  else
    timeout 100 "$PSX" -NoProfile -File ../sense-dump.ps1 -Port "tcp:$ip:5555" -RouterIp "$ip" -OutDir "$(cygpath -w "$d")" "$@" > "$d.out" 2>&1; local rc=$?
  fi
  wait $sim 2>/dev/null
  if [ -f "$d/image-raw.bin" ] && [ "$want" != 1 ]; then   # recovered data must equal the simulator's flash
    grep -q "$(sha256sum < "$d/image-raw.bin" | cut -d" " -f1)" "$d.sim" && truth=" (matches flash)" || { echo "FAIL $s: data differs from flash"; return; }; fi
  if [ "$s" = range ]; then cat "$d"/setting-0*.bin | sha256sum | cut -d" " -f1 | grep -qf - "$d.sim" && truth=" (matches flash)" || { echo "FAIL range data"; return; }; fi
  if [ $rc = "$want" ] && LC_ALL=C grep -qE "$text" "$d.out" && ! grep -qE "FORBIDDEN|Traceback|Error" "$d.sim"; then echo "PASS $s$truth"
  else echo "FAIL $s rc=$rc"; tail -n 8 "$d.out"; tail -n 8 "$d.sim"; fi
}
one real        3 'RESULT: READ OK, SWAPPED'      2 &
one noswap      0 'RESULT: VERIFIED'              3 &
one reboot      3 'Router restarted by itself'    4 &
one hang        3 'Switch the router OFF and ON'  5 &
one garble      3 'Unclear echo'                  6 &
one noisy       3 'Unclear reply'                 7 &
one biterror    3 'not the same twice'            8 &
one stale       1 'silently stopped working'      9 &
one wrongpage   1 'No valid image header'        10 &
one otherformat 1 'does not accept .NANDR'       11 &
( one reader    3 'Saved the running boot loader'  15
  one reader    0 'RESULT: VERIFIED'               15 -ReadSpare
  grep -qE '"spare_bytes_included": +true' "$W/reader/manifest-spare.json" && grep -qE '"spare_bytes_included": +false' "$W/reader/manifest-image.json" && echo "PASS reader: records tell the two runs apart" || echo "FAIL reader: wrong run record"
  cmp -s "$W/reader/image-verified.bin" "$W/noswap/image-raw.bin" && echo "PASS reader: repaired image is the original" || echo "FAIL reader: repaired image differs" ) &
( one badupload 3 'RESULT: READ OK'                16
  one badupload 1 'Nothing was started'            16 -ReadSpare ) &
( one bank1     3 'bank 1, image at 0x09F00000'  17
  one bank1     0 'RESULT: VERIFIED'             17 -ReadSpare
  grep -q "$(sha256sum < "$W/bank1/image-verified.bin" | cut -d" " -f1)" "$W/bank1.sim" && echo "PASS bank1: repaired image is bank 1" || echo "FAIL bank1: repaired image differs"
  one bank1     3 'RESULT: READ OK, SWAPPED'     17 ) &     # rerun on a finished folder
one atprompt    1 'ACTIVE BANK UNKNOWN'          21 -AlreadyAtPrompt &
( one nobank    1 'ACTIVE BANK UNKNOWN'            18
  one nobank    3 'RESULT: READ OK'                18 -Bank 0 ) &
( mkdir -p "$W/bank1b"; : > "$W/bank1b/image-05400000.bin"
  one bank1b    1 'image from the other bank'    20 ) &
one loop        1 'STOPPED after 3 recoveries'     19 &
one slowscan    3 'RESULT: READ OK, SWAPPED'     23 &
one oldclass    3 'RESULT: READ OK, SWAPPED'     22 &
( one all       4 'Saved so far: [1-9][0-9]* of 1.{0,2}024 MiB' 24 -Partition all -SessionSeconds 60
  one all       4 'TIME LIMIT reached'           24 -Partition all -SessionSeconds 60
  ls "$W/all" | grep -qE 'incomplete|again' && echo "FAIL all: a chunk was cut off" || echo "PASS all: no chunk was cut off, $(ls "$W/all" | grep -c sha256) chunks after two runs" ) &
one missed2     1 'Time limit: 60 min'           25 -Partition all &
one missed      1 'MISSED Esc'                   12 &
( one range     3 'NOT VERIFIED'                 13 -Partition setting
  one range     0 'RESULT: COMPLETE'             13 -Partition setting -ReadSpare -SparePages 512
  sha256sum < "$W/range/setting-repaired.bin" | cut -d" " -f1 | grep -qf - "$W/range.sim" && echo "PASS range: repaired settings are the original" || echo "FAIL range: repaired settings differ"
  [ "$(grep -c 'reader ran' "$W/range.sim")" = 6 ] && [ "$(grep -c 'upload scan' "$W/range.sim")" = 4 ] && echo "PASS range: 6 starts, 4 uploads" || echo "FAIL range: starts or uploads"
  one range     0 'RESULT: COMPLETE'             13 -Partition setting -ReadSpare -SparePages 512
  grep -q 'reader ran' "$W/range.sim" && echo "FAIL range: finished data was read again" || echo "PASS range: finished data was kept" ) &
( one spare2nd  3 'NOT VERIFIED'                 26 -Partition setting
  one spare2nd  1 'reads differently the second'  26 -Partition setting -ReadSpare -SparePages 512 ) &
one sparenocopy 2 'finished copy of'             27 -Partition setting -ReadSpare &
( one resume 4 'TIME LIMIT reached'                   14 -SessionSeconds 55
  # damage a finished chunk and plant an old pad.bin with long lines: both must be replaced
  python -c "import sys;f=open(sys.argv[1]+'/image-05400000.bin','r+b');f.seek(99999);f.write(b'bad');open(sys.argv[1]+'/pad.bin','wb').write((b'x'*4095+b'\n')*512)" "$W/resume"
  one resume 3 'does not match its saved checksum' 14
  one resume 3 'RESULT: READ OK, SWAPPED'        14 ) &
wait
