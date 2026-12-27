"""Checks sense_spare.py on made-up data: bad-block marker position, leftover upload bytes, damage. Usage: test_spare.py
Works in a temporary folder of its own."""
import hashlib, json, random, struct, subprocess, sys, tempfile
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent.parent)); import sense_spare as S
top = tempfile.TemporaryDirectory(prefix="sense-test-"); FF = b"\xff" * 4096


def case(name, want, change=None, stale=True, **expect):
    rnd = random.Random(1); work = Path(top.name) / name.replace(" ", "-"); work.mkdir(); data, spare = [], []
    for i in range(1280):                           # half of the pages used, byte 3984 always free as on the router
        d = bytearray(rnd.randbytes(4096) if i % 256 < 128 else FF); d[3984] = 0xFF; data.append(d); spare.append(bytearray(rnd.randbytes(128)))
    if change: change(data, spare)
    out = struct.pack(">16I", 0x534F4F42, 1, 1024, 1280, 13, 0, 0, 0, 0x600DF00D, *[0] * 7)
    for i in range(1280):
        if stale:
            for g in range(8): spare[i][g * 16 + 8:g * 16 + 16] = S.upload_cell((64 + i * 160 + 16) // 16 + g)[8:]
        out += struct.pack(">2I", 1024 + i, S.rol_sum(bytes(data[i]))) + b"\2" * 8 + spare[i] + bytes(16)
    if name == "changed page": data[5][77] ^= 1
    b = b"".join(data); (work / "setting-00400000.bin").write_bytes(b[:4 << 20]); (work / "setting-00800000.bin").write_bytes(b[4 << 20:])
    (work / "spare-00400000-1280.bin").write_bytes(out); (work / "spare-00400000-1280.bin.sha256").write_text("x")
    p = subprocess.run([sys.executable, "-I", S.__file__, str(work), "setting"], capture_output=True, text=True); r = json.loads((work / "report-spare-setting.json").read_text())
    assert p.returncode == want and all(r[k] == v for k, v in expect.items()), (name, p.returncode, r)
    if not want:
        x = bytearray(b); x[3984::4096] = bytes(s[117] for s in spare); assert (work / "setting-repaired.bin").read_bytes() == x, name
    print("PASS", name)


def put(page, pos, v, where):
    def f(data, spare): (data if where == "data" else spare)[page][pos:pos + len(v)] = v
    return f


case("clean chip", 0, blocks_marked_bad=[], vendor_table_blocks=[], spare_bytes_not_returned=1280 * 64)
case("fully returned spare area", 0, stale=False, spare_bytes_not_returned=0)
case("JFFS2 clean marker is not a bad block", 0, put(256, 0, bytes.fromhex("198520030000"), "spare"), blocks_marked_bad=[])
case("bad mark on the first page", 0, put(384, 3984, b"\0", "data"), blocks_marked_bad=[11])
case("bad mark on the second page", 0, put(129, 3984, b"\0", "data"), blocks_marked_bad=[9])
case("vendor table block", 0, put(512, 3984, b"\xbb", "data"), blocks_marked_bad=[], vendor_table_blocks=[12])
case("changed page", 1)
r = bytearray(160); r[16:144] = bytes(range(128)); r[16 + 24:16 + 32] = S.upload_cell((64 + 7 * 160 + 16) // 16 + 1)[8:]
o, n = S.clean_spare(bytes(r), 7); assert n == 1 and o == bytes(range(24)) + b"\xff" * 8 + bytes(range(32, 128)); print("PASS only leftover bytes are blanked"); top.cleanup()
