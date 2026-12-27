#!/bin/bash
# Linux or WSL, needs squashfs-tools and python3. Usage: unpack_firmware.sh FOLDER/firmware
# Turns each firmware/*.bin into firmware/*.tar (root filesystem files + unpacked kernel), so compressed parts can be searched.
# A .tar is only written if everything in the image came out. Device nodes hold no data and are the only thing that may be skipped.
# Exit code 0: all images complete. 1: at least one failed, do not trust a search.
set -u; umask 077; F=${1:?give the firmware folder}; export LC_ALL=C
one() ( # runs in its own shell: any failing step ends it with an error
set -e -o pipefail; n=$(basename "$1"); W=$(mktemp -d); trap 'rm -rf "$W"; rm -f "${1%.bin}.tar.incomplete"' EXIT
fail() { echo "FAILED $n: $*"; exit 1; }
python3 -I - "$1" "$W" <<'P' || fail "kernel or image check"
import sys,lzma,re,struct
b=open(sys.argv[1],'rb').read(); n=struct.unpack('>I',b[12:16])[0]
if n%2 or n+16>len(b) or sum(struct.unpack('>%dH'%(n//2),b[16:16+n]))&0xffff: sys.exit('the image does not match its own checksum')
s=b.find(b'hsqs',0x100000)
if s<0: sys.exit('no root filesystem found')
open(sys.argv[2]+'/fs','wb').write(b[s:]); best=b''
for m in re.finditer(rb'[\x5d\x6d\x6e\x5e\x2c\x65\x66]\0\0[\0-\xff]\0',b[:s],re.S):
    d=lzma.LZMADecompressor(lzma.FORMAT_ALONE)
    try: o=d.decompress(b[m.start():s])
    except lzma.LZMAError: continue
    if d.eof: best=max(best,o,key=len)              # eof: all of the size stated in the header came out
if b'Linux version' not in best: sys.exit('no complete kernel found')
open(sys.argv[2]+'/kernel.bin','wb').write(best)
P
rc=0; unsquashfs -no-progress -processors 2 -d "$W/rootfs" "$W/fs" > "$W/out" 2> "$W/err" || rc=$?
unsquashfs -lln "$W/fs" > "$W/list" 2>> "$W/err" || fail "cannot list the root filesystem"
# Only root may create device nodes. unsquashfs then says so and ends with 2. Any other message counts as a failure.
grep -vE "^create_inode: could not create (character|block) device .* because you're not superuser!$" "$W/err" > "$W/bad" || true
[ ! -s "$W/bad" ] || fail "$(wc -l < "$W/bad") messages from unsquashfs, first: $(head -n 1 "$W/bad")"
[ $rc = 0 ] || { [ $rc = 2 ] && [ -s "$W/err" ]; } || fail "unsquashfs ended with $rc"
python3 -I - "$1" "$W" <<'P' || fail "root filesystem incomplete"
import sys,os,re,stat,hashlib,collections
W=sys.argv[2]; kind={'-':stat.S_ISREG,'d':stat.S_ISDIR,'l':stat.S_ISLNK,'p':stat.S_ISFIFO,'s':stat.S_ISSOCK}; c=collections.Counter(); bad=0
for l in open(W+'/list',encoding='utf-8',errors='surrogateescape',newline='\n'):
    m=re.fullmatch(r'([-dlpscb])\S{9}\s+\d+/\d+\s+(\d+|\d+,\s*\d+) \d{4}-\d\d-\d\d \d\d:\d\d squashfs-root(.*)\n',l)
    if not m: sys.exit('listing not understood')
    t,size,p=m.groups()
    if t in 'cb': c['skipped']+=1; continue
    p=p.split(' -> ')[0] if t=='l' else p; c[t]+=1
    try: st=os.lstat(W+'/rootfs'+p); bad+=not kind[t](st.st_mode) or t=='-' and st.st_size!=int(size)
    except OSError: bad+=1
if bad or not c['-']: sys.exit(f"{bad} of {sum(c.values())} entries missing or of the wrong size")
h=hashlib.sha256(open(sys.argv[1],'rb').read()).hexdigest(); open(W+'/unpacked-from.txt','w').write(h+'\n')
print(f"COMPLETE {os.path.basename(sys.argv[1])}: {c['-']} files, {c['l']} links, {c['d']} folders, kernel {os.path.getsize(W+'/kernel.bin')} bytes, {c['skipped']} device nodes skipped")
P
tar -C "$W" -cf "${1%.bin}.tar.incomplete" unpacked-from.txt rootfs kernel.bin || fail "cannot write the .tar"
mv -f "${1%.bin}.tar.incomplete" "${1%.bin}.tar" )
bad=0; pids=()
for f in "$F"/*.bin; do [ -f "$f" ] || { echo "FAILED: no .bin files in $F"; exit 1; }; one "$f" & pids+=($!); done
for p in "${pids[@]}"; do wait "$p" || bad=$((bad + 1)); done
[ $bad = 0 ] && echo "RESULT: all ${#pids[@]} images unpacked completely" || { echo "RESULT: $bad of ${#pids[@]} images FAILED. A search would miss their contents."; exit 1; }
