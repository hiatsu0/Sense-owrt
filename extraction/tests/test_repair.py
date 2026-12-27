"""Damages good simulator output in several ways and checks that sense_repair.py refuses it. Usage: test_repair.py GOOD_FOLDER
Only reads GOOD_FOLDER (the "reader" folder of a run_tests.sh run). Works in a temporary folder of its own."""
from pathlib import Path
import struct, subprocess, sys, tempfile
top = tempfile.TemporaryDirectory(prefix="sense-test-"); good, work = Path(sys.argv[1]), Path(top.name); tool = Path(__file__).parent.parent / "sense_repair.py"
img, sp = (good / "image-raw.bin").read_bytes(), (good / "spare.bin").read_bytes()


def patch(b, off, data): return b[:off] + data + b[off + len(data):]


rec = 64 + 160 * 777
live = 64 + 160 * next(i for i in range(len(img) // 4096) if img[i * 4096:(i + 1) * 4096].count(b"\xff") < 4096)   # first page with data
twin = bytearray(sp)
for o in range(64, 64 + 160 * (len(img) // 4096), 160): twin[o + 16 + 100] = twin[o + 16 + 117]
twin = bytes(twin)
cases = {
    "intact": (img, sp, 0),
    "one wrong spare byte": (img, patch(sp, rec + 16 + 117, bytes([sp[rec + 133] ^ 1])), 1),
    "one wrong image byte": (patch(img, 5000000, bytes([img[5000000] ^ 1])), sp, 1),
    "records of another page range": (img, patch(sp, 8, struct.pack(">I", 0x5500)), 1),
    "reader stopped early": (img, patch(sp, 12, struct.pack(">I", 4000)), 1),
    "reader reported a timeout": (img, patch(sp, 20, struct.pack(">I", 3)), 1),
    "unreadable page": (img, patch(sp, live + 8, b"\x58"), 1),
    "corrected page": (img, patch(sp, live + 8, b"\x18"), 0),
    "two spare positions fit": (img, twin, 0),
}
procs = {}
for n, (i, s, want) in cases.items():
    d = work / n.replace(" ", "-"); d.mkdir(parents=True, exist_ok=True); (d / "image-raw.bin").write_bytes(i); (d / "image-05400000.bin").touch(); (d / "spare.bin").write_bytes(s)
    procs[n] = (subprocess.Popen([sys.executable, "-I", str(tool), str(d)], stdout=subprocess.DEVNULL, stderr=subprocess.PIPE), want, d)
ok = True
for n, (p, want, d) in procs.items():
    err = p.communicate()[1]; good_case = p.returncode == want and not err and (d / "image-verified.bin").exists() == (want == 0)
    if n == "two spare positions fit": good_case &= '"note"' in (d / "report-repair.json").read_text() and (d / "image-verified.bin").read_bytes() == (work / "intact" / "image-verified.bin").read_bytes()
    ok &= good_case
    print("PASS" if good_case else "FAIL", n, err.decode()[-200:])
top.cleanup(); sys.exit(not ok)
