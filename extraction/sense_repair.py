#!/usr/bin/env python3
"""Put the swapped bytes back into image-raw.bin using spare.bin from the RAM-only reader. Offline, no device access.

Every page is tied to its spare data by a checksum the reader computed on the router. The result only counts
as VERIFIED if the image's own checksum over all 17 MiB comes out right.
Usage: python -I sense_repair.py FOLDER
"""
import hashlib
import json
from pathlib import Path
import struct
import sys

PAGE, REC, DATA_POS, SPARE_POS = 4096, 160, 3984, 117


def rol_sum(d):
    s = 0
    for w in struct.unpack(f">{len(d) // 4}I", d):
        s = ((s << 1 | s >> 31) & 0xFFFFFFFF) + w & 0xFFFFFFFF
    return s


def sum16(d):
    return sum(struct.unpack(f">{len(d) // 2}H", d)) & 0xFFFF


def main(folder):
    img, sp = bytearray((folder / "image-raw.bin").read_bytes()), (folder / "spare.bin").read_bytes()
    h, problems, rep = struct.unpack(">16I", sp[:64]), [], {}
    first = min((int(c.stem[6:], 16) for c in folder.glob("image-" + "[0-9a-f]" * 8 + ".bin")), default=-PAGE) // PAGE   # where it was read
    pages = -(-len(img) // PAGE)
    if h[0] != 0x534F4F42 or h[8] != 0x600DF00D or h[5] or h[2] != first or h[3] < pages:
        problems.append(f"spare.bin does not belong to this image or is incomplete: {[hex(x) for x in h[:9]]}")
    else:
        recs = [sp[64 + i * REC:64 + (i + 1) * REC] for i in range(pages)]
        corrected, bad_ecc, wrong = 0, [], []
        for i, r in enumerate(recs):
            d = bytes(img[i * PAGE:(i + 1) * PAGE])
            if struct.unpack(">2I", r[:8]) != (h[2] + i, rol_sum(d)):
                wrong.append(i)
            blank = d.count(b"\xff") == PAGE
            for st in r[8:16]:
                if st & 8 and not blank:                       # read error flag, 1 to 4 means corrected
                    corrected += 1 <= st >> 4 <= 4
                    if not 1 <= st >> 4 <= 4:
                        bad_ecc.append(i)
        rep.update(pages=pages, addressing_shift=h[4], corrected_sectors=corrected, uncorrectable_pages=sorted(set(bad_ecc))[:20])
        if bad_ecc:
            problems.append(f"{len(set(bad_ecc))} pages have uncorrectable read errors, first {sorted(set(bad_ecc))[:5]}")
        if wrong:
            problems.append(f"{len(wrong)} pages differ between the two readers, first {wrong[:5]}")
        holes = range(DATA_POS, len(img), PAGE)
        if any(img[p] != 0xFF for p in holes):
            problems.append("image-raw.bin does not have the expected gap at page offset 3984")
        if not problems:
            base = sum16(bytes(img[16:])) - 0xFF00 * len(holes)       # the byte is the high half of its 16-bit word
            fits = [k for k in range(128) if (base + sum(r[16 + k] for r in recs[:len(holes)]) * 256) & 0xFFFF == 0]
            rep["spare_positions_that_fit"] = fits
            if SPARE_POS not in fits:
                problems.append("checksum still fails with the byte from spare position 117")
            else:
                if len(fits) > 1:      # each wrong position has a 1 in 256 chance to fit, so this is common and not an error
                    rep["note"] = "Other spare positions fit the checksum too, so it does not prove 117 alone. 117 comes from the boot loader code."
                for r, p in zip(recs, holes):
                    img[p] = r[16 + SPARE_POS]
                assert sum16(bytes(img[16:])) == 0
                (folder / "image-verified.bin").write_bytes(img)
                rep.update(file="image-verified.bin", bytes=len(img), sha256=hashlib.sha256(img).hexdigest(), restored_bytes=len(holes))
    rep["result"], rep["problems"] = "FAILED" if problems else "VERIFIED", problems
    (folder / "report-repair.json").write_text(json.dumps(rep, indent=2))
    print(json.dumps(rep, indent=2))
    print("\nRESULT:", rep["result"])
    return 1 if problems else 0


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(Path(sys.argv[1])))
