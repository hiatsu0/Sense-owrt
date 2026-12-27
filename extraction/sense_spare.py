#!/usr/bin/env python3
"""Check spare-area data from "sense-dump.ps1 -ReadSpare -Partition setting|all" against the copy and put the bytes back.
Offline, no device access. Prints counts only, never contents. Usage: python -I sense_spare.py FOLDER setting|all

setting: writes setting-repaired.bin, with the swapped byte of every page back in place.
all:     writes chip-with-spare.bin, 262,144 pages of 4096 data + 128 spare bytes in the controller's order (swap not undone).

Limits of chip-with-spare.bin:
- For every 16 spare bytes the controller returned only the first 8 on the real router: 6 file-system bytes and 2 of the 10 ECC
  bytes. The other 8 kept the pattern of our own upload. They are recognised and written as 0xFF, so 64 bytes per page are unknown.
- The controller's order is not the order on the chip: there, each 512 data bytes are followed by their 16 spare bytes.
So the file has all data and file-system bytes, but it is not an image for an external flash programmer.
"""
import hashlib, json, re, struct, sys
from pathlib import Path

PAGE, SPARE, REC, PPB, DATA_POS, SPARE_POS = 4096, 128, 160, 128, 3984, 117
BLANK = b"\xff" * PAGE
AREA = {"setting": (0x400000, 0x500000), "all": (0, 0x40000000)}


def rol_sum(d):
    s = 0
    for w in struct.unpack(">1024I", d):
        s = ((s << 1 | s >> 31) & 0xFFFFFFFF) + w & 0xFFFFFFFF
    return s


def upload_cell(n):                                 # the text sense-dump.ps1 uploads before a run, 16 bytes at a time
    return b"SP1%012X" % n + (b"\n" if n % 8 == 7 else b".")


def clean_spare(r, i):                              # record i of a spare file -> 128 spare bytes, groups that were never fully written
    o, stale = bytearray(r[16:144]), 0
    for g in range(8):
        if o[g * 16 + 8:g * 16 + 16] == upload_cell((64 + i * REC + 16) // 16 + g)[8:]:
            o[g * 16 + 8:g * 16 + 16] = b"\xff" * 8; stale += 1
    return bytes(o), stale


def marker(d, page):
    """State of the manufacturer's bad-block marker. The chip keeps it in the first spare byte, column 4096. With 528 bytes per
    sector that is data byte 7 * 512 + 400 = 3984 as the controller returns it, before the swap is undone. Spare byte 0 is not it."""
    if page // PPB < 2 or page % PPB > 1 or d[DATA_POS] == 0xFF: return None      # blocks 0 and 1 are not swapped
    return "table" if d[DATA_POS] == 0xBB else "bad"                              # 0xBB: the vendor's own mapping tables


def main(folder, what):
    start, size = AREA[what]; first, count = start // PAGE, size // PAGE
    chunks = sorted((int(m[1], 16), f) for f in folder.iterdir() if (m := re.fullmatch(r"(?:%s)-([0-9a-f]{8})\.bin" % (
        "setting" if what == "setting" else "boot|setting|factory_firmware|linux|rootfs|linux_backup|fsecure_data|unmapped_tail"), f.name)))
    spares = sorted((int(m[1], 16) // PAGE, int(m[2]), f) for f in folder.iterdir() if (m := re.fullmatch(r"spare-([0-9a-f]{8})-(\d+)\.bin", f.name))
                    and Path(str(f) + ".sha256").exists() and first <= int(m[1], 16) // PAGE < first + count)
    if what == "all":
        spares = [x for x in spares if x[0] % 24576 == 0]
    problems, wrong, bad_ecc, marks = [], [], [], {"table": set(), "bad": set()}; corrected = blank = nxt = stale = 0; sums = {BLANK: rol_sum(BLANK)}
    out = folder / ("setting-repaired.bin" if what == "setting" else "chip-with-spare.bin"); tmp = Path(str(out) + ".partial"); sha = hashlib.sha256()

    def pages():
        pos = start
        for a, f in chunks:
            if a != pos:
                raise ValueError(f"gap in the copy at {pos:#x}")
            b = f.read_bytes(); pos += len(b)
            yield from (b[i:i + PAGE] for i in range(0, len(b), PAGE))
        if pos != start + size:
            raise ValueError(f"the copy ends at {pos:#x}")

    try:
        with tmp.open("wb") as w:
            src = pages(); nxt = first
            for p, n, f in spares:
                sp = f.read_bytes(); h = struct.unpack(">16I", sp[:64])
                if p != nxt or h[0] != 0x534F4F42 or h[8] != 0x600DF00D or h[5] or h[2] != p or h[3] != n:
                    raise ValueError(f"{f.name} does not fit here or is incomplete")
                for i in range(n):
                    d, r = next(src), sp[64 + i * REC:64 + (i + 1) * REC]; is_blank = d == BLANK; blank += is_blank
                    if struct.unpack(">2I", r[:8]) != (p + i, sums[BLANK] if is_blank else rol_sum(d)):
                        wrong.append(p + i)
                    if not is_blank:
                        for st in r[8:16]:
                            if st & 8:                          # read error flag, 1 to 4 means corrected
                                if 1 <= st >> 4 <= 4: corrected += 1
                                else: bad_ecc.append(p + i)
                    o, k = clean_spare(r, i); stale += k; m = marker(d, p + i)
                    if m: marks[m].add((p + i) // PPB)
                    if what == "all": x = d + o
                    elif (p + i) // PPB >= 2: x = d[:DATA_POS] + o[SPARE_POS:SPARE_POS + 1] + d[DATA_POS + 1:]
                    else: x = d
                    w.write(x); sha.update(x)
                nxt = p + n
        if nxt != first + count:
            raise ValueError(f"spare data ends at page {nxt} of {first + count}")
    except (ValueError, StopIteration) as e:
        problems.append(str(e) or "the copy is too short")
    if wrong: problems.append(f"{len(wrong)} pages differ between the copy and the reader, first {wrong[:5]}")
    bad_ecc = sorted(set(bad_ecc))
    if bad_ecc: problems.append(f"{len(bad_ecc)} pages have uncorrectable read errors, first {bad_ecc[:5]}")
    rep = dict(area=what, pages=nxt - first, blank_pages=blank, corrected_sectors=corrected, uncorrectable_pages=bad_ecc[:50],
               blocks_marked_bad=sorted(marks["bad"]), vendor_table_blocks=sorted(marks["table"]), spare_bytes_not_returned=stale * 8)
    if problems: tmp.replace(str(tmp).replace(".partial", ".failed"))
    else: tmp.replace(out); rep.update(file=out.name, bytes=out.stat().st_size, sha256=sha.hexdigest())
    rep["result"], rep["problems"] = "FAILED" if problems else "COMPLETE", problems
    (folder / f"report-spare-{what}.json").write_text(json.dumps(rep, indent=2)); print(json.dumps(rep, indent=2)); print("\nRESULT:", rep["result"])
    return 1 if problems else 0


if __name__ == "__main__":
    if len(sys.argv) != 3 or sys.argv[2] not in AREA:
        sys.exit(__doc__)
    sys.exit(main(Path(sys.argv[1]), sys.argv[2]))
