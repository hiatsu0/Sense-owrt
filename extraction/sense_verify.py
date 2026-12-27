#!/usr/bin/env python3
"""Offline check of the active-image chunks written by sense-dump.ps1. No device access.

Joins image-*.bin into image-raw.bin, checks chunk hashes, header and checksum, and looks for the loader's
per-page swapped byte (page offset 3984): its true value sits in the spare area, which NANDR does not return.
Exit code: 0 = VERIFIED, 3 = read OK but swapped bytes missing (not verified), 1 = FAILED.
Usage: python -I sense_verify.py FOLDER
"""
import hashlib
import json
from pathlib import Path
import struct
import sys

PAGE = 4096


def main(folder):
    problems, rep = [], {}
    chunks = sorted(folder.glob("image-" + "[0-9a-f]" * 8 + ".bin"))
    data, base = bytearray(), int(chunks[0].stem[6:], 16) if chunks else 0
    for c in chunks:
        blob = c.read_bytes()
        note = c.with_name(c.name + ".sha256")
        if int(c.stem[6:], 16) != base + len(data):
            problems.append(f"gap before {c.name}")
        if not note.exists() or note.read_text().split()[0] != hashlib.sha256(blob).hexdigest():
            problems.append(f"{c.name}: hash missing or wrong")
        data += blob
    if len(data) < 32 * PAGE:
        problems.append("no image data")
    else:
        magic, start, burn, length = struct.unpack(">4sIII", data[:16])
        rep = {"read_from": hex(base), "signature": magic.decode("latin1"), "start": hex(start), "flash_offset": hex(burn), "image_bytes": length + 16,
               "bytes_read": len(data), "raw_sha256": hashlib.sha256(data).hexdigest()}
        if magic[:2] not in (b"cs", b"cr") or length % 2 or length + 16 != len(data):
            problems.append("header and data length do not fit together")
        else:
            total = sum(sum(struct.unpack(f">{len(b) // 2}H", b)) for b in (data[i:i + 65536] for i in range(16, len(data), 65536)))
            rep["checksum_ok"] = total & 0xFFFF == 0
            # judge the swap on pages with real content; erased pages are 0xFF everywhere
            pages = [i for i in range(0, len(data) - PAGE + 1, PAGE) if data.count(b"\xff", i, i + PAGE) < PAGE // 2]
            cols = [c for c in range(PAGE) if all(data[i + c] == 0xFF for i in pages)] if len(pages) >= 32 else []
            rep["pages_with_content"], rep["always_ff_page_offsets"] = len(pages), cols
            rep["data_after_kernel_partition"] = bytes(data[0x200000:0x200004]).decode("latin1")
            (folder / "image-raw.bin").write_bytes(data)
            if rep["checksum_ok"]:
                rep["result"] = "VERIFIED"
            elif cols == [3984]:
                rep["result"] = "READ OK, SWAPPED BYTES MISSING"
                rep["missing_bytes"] = len(pages)
            else:
                problems.append("checksum failed and the byte swap does not explain it")
    if problems:
        rep["result"] = "FAILED"
    rep["problems"] = problems
    (folder / "report.json").write_text(json.dumps(rep, indent=2))
    print(json.dumps(rep, indent=2))
    print("\nRESULT:", rep["result"])
    return {"VERIFIED": 0, "READ OK, SWAPPED BYTES MISSING": 3}.get(rep["result"], 1)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit(__doc__)
    sys.exit(main(Path(sys.argv[1])))
