"""Unpack chip-with-spare.bin into readable files on this PC. Prints counts only, never contents.
Usage: python -I sense_unpack.py CHIP_WITH_SPARE.bin OUTDIR
OUTDIR/firmware/*.bin   the three stock firmware images, each checked by its own checksum
OUTDIR/private/...      user data: settings partition, both overlays, data partition, plus every old version still on flash
"""
import collections, hashlib, lzma, re, struct, sys, zlib
from pathlib import Path
P = 4096
chip, out = open(sys.argv[1], "rb"), Path(sys.argv[2])


def read(a, n):                                     # logical bytes, page-byte swap undone (blocks 2 and up)
    chip.seek(a // P * 4224); raw = chip.read(n // P * 4224); r = bytearray()
    for i in range(n // P):
        d = bytearray(raw[i * 4224:i * 4224 + P])
        if a // P + i >= 256: d[3984] = raw[i * 4224 + P + 117]
        r += d
    return bytes(r)


def save(base, parts, data):
    parts = [re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", x).rstrip(". ") or "_" for x in parts]
    f = base.joinpath(*parts)
    if f.is_dir(): f = f.with_name(f.name + "__file")
    f.parent.mkdir(parents=True, exist_ok=True); f.write_bytes(data)


def paths(names):                                   # inode -> (parent, name), to full path
    def go(i, seen=()):
        if i == 1 or i in seen: return []
        if i not in names: return ["lost", str(i)]
        return go(names[i][0], seen + (i,)) + [names[i][1]]
    return go


crc = lambda b: zlib.crc32(b, 0xFFFFFFFF) ^ 0xFFFFFFFF


def rtime(b, n):
    pos, o, i = [0] * 256, bytearray(), 0
    while len(o) < n:
        v, rep = b[i], b[i + 1]; i += 2; o.append(v); back = pos[v]; pos[v] = len(o)
        for _ in range(rep): o.append(o[back]); back += 1
    return bytes(o[:n])


def unz(c, b, n):
    if c == 0: return b
    if c == 1: return bytes(n)
    if c == 2: return rtime(b, n)
    if c == 6: return zlib.decompress(b)
    for lc, lp, pb in ((0, 0, 0), (3, 0, 2)):
        try:
            x = lzma.LZMADecompressor(lzma.FORMAT_RAW, filters=[dict(id=lzma.FILTER_LZMA1, dict_size=1 << 16, lc=lc, lp=lp, pb=pb)]).decompress(b, n)
            if len(x) == n: return x
        except lzma.LZMAError: pass
    raise ValueError(f"compression {c}")


def jffs2(b, dst, old):
    st, inodes, dirs, o = collections.Counter(), collections.defaultdict(list), [], 0
    while o + 12 <= len(b):
        m, t, L, hc = struct.unpack(">HHII", b[o:o + 12])
        if m != 0x1985 or L < 12 or o + L > len(b) or crc(struct.pack(">HHI", m, t | 0x2000, L)) != hc and crc(b[o:o + 8]) != hc:
            o += 4; continue
        n = b[o:o + L]
        if t | 0x2000 == 0xE001:
            pino, ver, ino, mt, ns = struct.unpack(">IIIIB", n[12:29]); ok = crc(n[40:40 + ns]) == struct.unpack(">I", n[36:40])[0]
            st["names" if ok else "bad names"] += 1
            if ok: dirs.append((ver, pino, ino, n[40:40 + ns].decode("latin1")))
        elif t | 0x2000 == 0xE002:
            ino, ver, mode, _, isz, _, _, _, off, cs, ds = struct.unpack(">IIIIIIIIIII", n[12:56]); c = n[56]; d = n[68:68 + cs]
            if crc(d) != struct.unpack(">I", n[60:64])[0]: st["bad data"] += 1
            else:
                try: x = unz(c, d, ds); st["data nodes"] += 1; st[f"compression {c}"] += 1
                except Exception: st["not unpacked"] += 1; x = d
                inodes[ino].append((ver, off, isz, mode, x))
        else: st[f"other {t:#x}"] += 1
        o += (L + 3) & ~3
    names = {}                                      # last known name, also for deleted files
    for ver, pino, ino, nm in sorted(dirs):
        if ino: names[ino] = (pino, nm)
    go = paths(names); allv = bytearray()
    for ino, v in inodes.items():
        v.sort(key=lambda x: x[0]); f = bytearray()
        for ver, off, isz, mode, x in v:
            f = f[:isz].ljust(isz, b"\0"); f[off:off + len(x)] = x
            allv += f"\n@@ {'/'.join(go(ino))} version {ver}\n".encode("utf8", "replace") + x
        if v[-1][3] & 0xF000 == 0x8000 or v[-1][3] == 0: save(dst, go(ino), bytes(f)); st["files"] += 1
    save(old, [dst.name + "-all-versions.bin"], bytes(allv)); return dict(st)


def yaffs(b, dst):
    st, hdr, data = collections.Counter(), {}, collections.defaultdict(dict)
    for i in range(0, len(b), P):
        p = b[i:i + P]
        if p.count(255) >= 4090: continue
        seq, obj, ch, nb = struct.unpack(">4I", p[-16:])
        if not 0x1000 <= seq < 0x1000000: st["no tag"] += 1; continue
        key = (seq, i)
        if ch & 0x80000000:
            o = obj & 0x0FFFFFFF; ty, par = struct.unpack(">2I", p[:8])
            if o not in hdr or hdr[o][0] < key: hdr[o] = (key, ty, par, p[10:266].split(b"\0")[0].decode("latin1"), struct.unpack(">I", p[292:296])[0])
        elif ch and (ch not in data[obj] or data[obj][ch][0] < key): data[obj][ch] = (key, p[:min(nb, P - 16)])
    go = paths({o: (h[2], h[3]) for o, h in hdr.items()})
    for o, chs in data.items():
        f = bytearray()
        for c, (_, x) in sorted(chs.items()): f = f[:(c - 1) * (P - 16)].ljust((c - 1) * (P - 16), b"\0") + x
        save(dst, go(o) if o in hdr else ["lost", str(o)], bytes(f)); st["files"] += 1
    return dict(st)


for nm, a in (("firmware-bank0", 0x5400000), ("firmware-bank1", 0x9F00000), ("firmware-factory", 0x900000)):
    L = struct.unpack(">I", read(a, P)[12:16])[0] + 16; b = read(a, L)
    assert sum(struct.unpack(f">{(L - 16) // 2}H", b[16:])) & 0xFFFF == 0, nm + " checksum"
    save(out / "firmware", [nm + ".bin"], b); print(nm, len(b), "bytes, own checksum passes, SHA-256", hashlib.sha256(b).hexdigest())
    ov = read(a + L, 0x4B00000 - L)
    if ov.count(255) != len(ov): print("  settings stored after it:", jffs2(ov, out / "private" / ("overlay-" + nm[9:]), out / "private"))
    else: print("  nothing stored after it")
for nm, a, n in (("setting", 0x400000, 0x500000), ("fsecure_data", 0xEA00000, 0x2B600000)):
    b = read(a, n); print(nm, yaffs(b, out / "private" / nm))
    save(out / "private", [nm + "-used-pages.bin"], b"".join(b[i:i + P] for i in range(0, len(b), P) if b[i:i + P] != b"\xff" * P))
save(out / "private", ["boot.bin"], read(0, 0x400000))
