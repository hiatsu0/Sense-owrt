"""Runs the router's own boot loader code and our reader on the same emulated controller and compares the results.
Needs a RAM copy of the v1.5g loader (private, not part of this folder). Usage: python -I test_against_loader.py monitor-ram.bin
Function addresses are those of the F-Secure SENSE v1.5g loader, linked at 0xA0000000.
"""
import struct, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).parent))
from test_emulator import Board, flash, rol_sum, RET
from unicorn.mips_const import *

LOADER = Path(sys.argv[1]).read_bytes()[:0x100000]
ECC_PAGE_READ, NANDR, JUMP, GEOMETRY = 0xA000671C, 0xA0008E40, 0xA0012280, 0x17EB4
assert struct.unpack_from(">2I", LOADER, GEOMETRY) == (4096, 128) and b"v1.5g" in LOADER, "not the expected loader"


class Router(Board):
    """The same controller model, with the real loader in RAM. The loader may write to its own memory."""
    def __init__(self, *a, **k):
        super().__init__(*a, **k); self.cmds = set(); self.uart = bytearray()
        self.uc.mem_write(0, LOADER); self.uc.mem_map(0x400000, 0x100000)
        self.uc.mmio_map(0x18000000, 0x3000, lambda *_: 0xFFFFFFFF, None, lambda u, o, s, v, _: self.uart.append(v >> 24 & 255 if s == 4 else v & 255), None)
        self.uc.mmio_map(0x18147000, 0x1000, lambda *_: 0xFFFFFFFF, None, lambda *_: None, None)
        self.uc.hook_del(self.hook)               # it breaks Unicorn on loader code; test_emulator.py checks our own writes

    def nand_w(self, u, off, size, val, _):
        if off == 0x10:
            self.cmds.add(val)
            if val == 0x5B:                       # NANDR: same read with the spare transfer switched off
                keep = self.regs[0x24]; self.regs[0x24] = 0x43FA000; super().nand_w(u, off, size, 0x1B, _); self.regs[0x24] = keep; return
        super().nand_w(u, off, size, val, _)

    def call(self, fn, *args):
        u = self.uc; u.reg_write(UC_MIPS_REG_SP, 0xA04FFF00); u.reg_write(UC_MIPS_REG_RA, RET); u.reg_write(UC_MIPS_REG_CP0_STATUS, 0x10000001)
        for r, v in zip((UC_MIPS_REG_A0, UC_MIPS_REG_A1, UC_MIPS_REG_A2, UC_MIPS_REG_A3), args): u.reg_write(r, v)
        u.emu_start(fn, RET, timeout=60_000_000)
        assert u.reg_read(UC_MIPS_REG_PC) == RET, f"did not return, stopped at {u.reg_read(UC_MIPS_REG_PC):#x}"


MASK = 0                                          # what the router showed
b, n, first = Router(flash), 128, 0x5400
own = []
for p in range(first, first + n):                 # 1. the loader's own ECC page read, including its byte swap
    b.call(ECC_PAGE_READ, p, 0xA4000000, 0xA4002000, 4096); own.append((bytes(b.uc.mem_read(0x4000000, 4096)), bytes(b.uc.mem_read(0x4002000, 128))))
print(f"loader page read : {n} pages, commands {[hex(c) for c in b.cmds]}")
b.cmds.clear(); b.call(NANDR, first * 4224, 0xA4000000, n * 4096, 1); raw = bytes(b.uc.mem_read(0x4000000, n * 4096))
print(f"loader NANDR     : {n} pages, commands {[hex(c) for c in b.cmds]}"); assert b.cmds == {0x5B}
b.cmds.clear(); b.load(first, n, MASK); b.gimr = MASK           # 2. our reader, started by the loader's own J command
b.uc.mem_write(0x4F0000, struct.pack(">I", 0xA04F0010)); b.uc.mem_write(0x4F0010, b"A43FC000\0")
b.call(JUMP, 1, 0xA04F0000); h = struct.unpack(">16I", b.uc.mem_read(0x4000000, 64)); rec = bytes(b.uc.mem_read(0x4000040, n * 160))
print(f"reader through J : {h[3]} pages, commands {[hex(c) for c in b.cmds]}, result {h[5]}, address shift {h[4]}")
assert b.cmds == {0x1B} and h[0] == 0x534F4F42 and h[8] == 0x600DF00D and h[3] == n and h[5] == 0 and h[4] == 13
assert b.gimr == MASK and b.uc.reg_read(UC_MIPS_REG_CP0_STATUS) & 1, "interrupts not restored"
assert b.uc.mem_read(0, 0x18000) == LOADER[:0x18000], "loader code changed"
for i in range(n):
    r, page, (d, o) = rec[i * 160:i * 160 + 160], bytearray(raw[i * 4096:i * 4096 + 4096]), own[i]
    assert struct.unpack(">2I", r[:8]) == (first + i, rol_sum(bytes(page)))
    page[3984] = r[16 + 117]                      # 3. NANDR data plus our spare byte must equal the loader's corrected page
    assert bytes(page) == d and r[16:16 + 117] == o[:117] and r[16 + 118:144] == o[118:], f"page {i} differs"
assert not b.bad, b.bad[:5]
b.call(NANDR, first * 4224, 0xA4000000, 4096, 1); print("PASS NANDR data + our spare byte = the loader's own corrected page, for every page. The monitor still works afterwards.")
