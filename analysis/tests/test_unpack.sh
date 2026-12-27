#!/bin/bash
# Checks on made-up firmware that unpack_firmware.sh and sense_search.py never call an incomplete unpacking a clean result.
# Linux or WSL, needs squashfs-tools and python3. Usage: test_unpack.sh [FOLDER_WITH_THE_TWO_SCRIPTS]
here=$(cd "$(dirname "$0")" && pwd); A=$(cd "${1:-$here/..}" && pwd); T=$(mktemp -d); trap 'rm -rf "$T"' EXIT; bad=0
mkdir -p "$T"/src/{etc,dev,lib/wifi}; echo 'hidden PlantedString77 here' > "$T/src/etc/planted"; echo defaults > "$T/src/lib/wifi/hw.bin"; ln -s planted "$T/src/etc/link"
echo x > "$T/src/etc/name with -> arrow"; python3 -c "import random,sys;r=random.Random(1);sys.stdout.write(''.join(r.choice('abcdefgh ') for _ in range(600000)))" > "$T/src/etc/big"
mksquashfs "$T/src" "$T/fs" -quiet -no-progress -all-root -p 'dev/console c 600 0 0 5 1' > /dev/null
image() { # FILE KIND: good, data (damaged file data), table (damaged file table), cut (filesystem cut short), kernel
python3 -I - "$T/fs" "$1" "$2" <<'P'
import sys,lzma,struct
fs=bytearray(open(sys.argv[1],'rb').read()); k=sys.argv[3]
kern=b'Linux version 3.10 '+bytes(range(256))*4000; z=bytearray(lzma.compress(kern,lzma.FORMAT_ALONE,filters=[dict(id=lzma.FILTER_LZMA1,dict_size=1<<23,lc=1,lp=2,pb=2)])); z[5:13]=struct.pack('<Q',len(kern))
if k=='kernel': z=z[:len(z)//2]
if k=='data': fs[5000:5040]=bytes(40)
if k=='table': i=struct.unpack('<Q',fs[64:72])[0]; fs[i+10:i+40]=bytes(30)
if k=='cut': fs=fs[:len(fs)//2]
b=bytes(0x17fc)+bytes(z); b=b.ljust(0x1ffff0,b'\0')+bytes(fs); b+=bytes(len(b)%2)
c=-sum(struct.unpack('>%dH'%(len(b)//2),b))&0xffff; b+=struct.pack('>H',c)
if k=='checksum': b=b[:-1]+bytes([b[-1]^1])
open(sys.argv[2],'wb').write(b'cs6c'+struct.pack('>3I',0x80500000,0x5400000,len(b))+b)
P
}
new() { D="$T/$1 $RANDOM"; mkdir -p "$D/firmware" "$D/private/overlay/etc/config"; echo "	option key '${2:-PlantedString77}'" > "$D/private/overlay/etc/config/wireless"; }
check() { # NAME WANT_UNPACK WANT_SEARCH; a dash skips the step
  local u=- s=-; [ "$2" = - ] || { bash "$A/unpack_firmware.sh" "$D/firmware" > "$D/u" 2>&1; u=$?; }; [ "$3" = - ] || { python3 -I "$A/sense_search.py" "$D" --auto > "$D/s" 2>&1; s=$?; }
  if [ "$u $s" = "$2 $3" ]; then echo "PASS $1"; else echo "FAIL $1: unpack $u (expected $2), search $s (expected $3)"; bad=$((bad + 1)); tail -n 3 "$D/u" "$D/s" 2>/dev/null; fi; }
new ok; image "$D/firmware/a.bin" good; check "complete image, planted string is found" 0 1
grep -q '1 device nodes skipped' "$D/u" || [ "$(id -u)" = 0 ] && echo "PASS device node is skipped, not a failure" || { echo "FAIL device node"; bad=$((bad + 1)); }
image "$D/firmware/a.bin" good; echo >> "$D/firmware/a.bin"; check "image changed after unpacking" - 2
new clean SomethingElse88; image "$D/firmware/a.bin" good; check "complete image without the string" 0 0
for k in data table cut kernel checksum; do new $k SomethingElse88; image "$D/firmware/a.bin" $k; check "damaged image: $k" 1 2; ls "$D/firmware" | grep -q tar && { echo "FAIL $k left a .tar"; bad=$((bad + 1)); }; done
new two SomethingElse88; image "$D/firmware/a.bin" data; image "$D/firmware/b.bin" good; check "one good and one damaged image" 1 2
new older SomethingElse88; image "$D/firmware/a.bin" good; tar -C "$T/src" --transform 's,^\.,rootfs,' -cf "$D/firmware/a.tar" .; check "archive without a completeness record" - 2
new missing SomethingElse88; image "$D/firmware/a.bin" good; check "never unpacked" - 2
new empty; check "no images at all" 1 2
new nostring abc; image "$D/firmware/a.bin" good; check "no usable string to search for" 0 2
[ $bad = 0 ] && echo "ALL PASS" || { echo "$bad FAILED"; exit 1; }
