"""Runs the real spare_reader.bin on an emulated big-endian MIPS CPU against a strict NAND controller model.
Any access outside the allowed registers or memory fails the test. Needs the unicorn package.
The model returns all 16 spare bytes per sector. The real router returned only the first 8, see sense_spare.py.
"""
from pathlib import Path
import random, struct, sys
from unicorn import Uc, UcError, UC_ARCH_MIPS, UC_MODE_MIPS32, UC_MODE_BIG_ENDIAN, UC_HOOK_MEM_WRITE, UC_HOOK_MEM_UNMAPPED
from unicorn.mips_const import UC_MIPS_REG_SP, UC_MIPS_REG_RA, UC_MIPS_REG_CP0_STATUS

BASE, OUT, RET = 0xA43FC000, 0x4000000, 0x80001000
BIN = Path(__file__).with_name("spare_reader.bin").read_bytes()
R = dict(NACR=0x04, NADCRR=0x10, NADFSAR=0x18, NADRSAR=0x20, NADTSAR=0x24, NASR=0x28)


def rol_sum(d):
    s = 0
    for (w,) in struct.iter_unpack(">I", d): s = (((s << 1) | (s >> 31)) & 0xFFFFFFFF) + w & 0xFFFFFFFF
    return s


class Board:
    """flash(page) -> (4096 data bytes, 128 spare bytes)"""
    def __init__(self, flash, shift=13, hang_after=None, status=lambda page, sector: 2, ram=None):
        self.flash, self.shift, self.hang, self.status = flash, shift, hang_after, status
        self.regs = {v: 0 for v in R.values()}; self.regs[4] = 0x800FFFFF; self.gimr = 0; self.reads = self.busy = 0; self.bad = []; self.cache = {}
        u = self.uc = Uc(UC_ARCH_MIPS, UC_MODE_MIPS32 | UC_MODE_BIG_ENDIAN)
        u.mem_map(0, 0x100000); u.mem_map(OUT, 0x400000)
        u.mmio_map(0x1801A000, 0x1000, self.nand_r, None, self.nand_w, None)
        u.mmio_map(0x18003000, 0x1000, lambda *_: self.gimr, None, self.gimr_w, None)
        self.hook = u.hook_add(UC_HOOK_MEM_WRITE, self.wr)

    def wr(self, u, t, addr, size, val, _):
        p = addr & 0x1FFFFFFF
        if not (OUT <= p < OUT + 0x3F9000 or 0x3FC000 + OUT <= p < OUT + 0x3FC020 or 0x7F000 <= p < 0x80000 or p >= 0x18000000):
            self.bad.append(f"write outside its area {addr:#x}")

    def gimr_w(self, u, off, size, val, _):
        if off or size != 4: self.bad.append("wrote another interrupt register")
        self.gimr = val

    def nand_r(self, u, off, size, _):
        if off not in (4, 0x28): self.bad.append(f"read of register {off:#x}")
        if off == 4:
            if self.busy: self.busy -= 1; return self.regs[4] & 0x7FFFFFFF
            return self.regs[4] | 0x80000000
        return self.regs.get(off, 0)

    def nand_w(self, u, off, size, val, _):
        if off not in self.regs or size != 4: self.bad.append(f"FORBIDDEN register write {off:#x}={val:#x}"); return
        if self.busy: self.bad.append("register write while busy")
        if off == 0x28: self.regs[off] = 0; return
        self.regs[off] = val
        if off != 0x10: return
        if val != 0x1B: self.bad.append(f"FORBIDDEN command {val:#x}"); return
        fa, da, ta = self.regs[0x18], self.regs[0x20], self.regs[0x24]
        page, col = fa >> self.shift, fa & ((1 << self.shift) - 1); self.reads += 1
        self.busy = 10**9 if self.hang is not None and self.reads > self.hang else 3
        for a, n in ((da, 512), (ta, 16)):
            if not OUT <= a <= OUT + 0x3FB000 - n: self.bad.append(f"DMA to {a:#x}"); return
        s = col // 528
        if col % 528 or s > 7 or not self.regs[4] & 0x40000000: page = 0x3FFFF; s = 0
        if page not in self.cache: self.cache = {page: self.flash(page)}
        d, o = self.cache[page]
        u.mem_write(da, d[s * 512:s * 512 + 512]); u.mem_write(ta, o[s * 16:s * 16 + 16]); self.regs[0x28] = self.status(page, s)

    def load(self, start, count, gimr=0x8900):
        b = bytearray(BIN); struct.pack_into(">III", b, 12, start, count, gimr); self.uc.mem_write(BASE & 0x1FFFFFFF, bytes(b)); self.want = gimr

    def run(self):
        u = self.uc; self.gimr = 0; u.reg_write(UC_MIPS_REG_CP0_STATUS, 0x10000000)
        u.reg_write(UC_MIPS_REG_SP, 0x8007FF00); u.reg_write(UC_MIPS_REG_RA, RET); u.emu_start(BASE, RET)
        h = struct.unpack(">16I", u.mem_read(OUT, 64))
        assert u.reg_read(UC_MIPS_REG_SP) == 0x8007FF00, "stack not restored"
        assert self.gimr == self.want and u.reg_read(UC_MIPS_REG_CP0_STATUS) == 0x10000001, "interrupts not restored"
        assert h[5] == 3 or self.regs[4] & 0x7FFFFFFF == 0x000FFFFF, "NACR not restored"
        return h, u.mem_read(OUT + 64, h[3] * 160)


def flash(page):
    r = random.Random(page); d, o = bytearray(r.randbytes(4096)), bytearray(r.randbytes(128))
    if page == 0x5400: d[:8] = bytes.fromhex("6373366380500000")
    return bytes(d), bytes(o)


def check(name, start, count, runs=1, **kw):
    b = Board(flash, **kw); b.load(start, count)
    st = kw.get("status", lambda p, s: 2)
    for k in range(runs):
        h, rec = b.run(); first = start + k * count
        assert h[0] == 0x534F4F42 and h[8] == 0x600DF00D and h[2] == first and h[5] == 0 and h[6] == k, h
        assert h[3] == min(count, 262144 - first) and h[4] == b.shift, h
        for i in range(h[3]):
            x = bytes(rec[i * 160:i * 160 + 160]); d, o = flash(first + i)
            assert x[:4] == struct.pack(">I", first + i) and x[4:8] == struct.pack(">I", rol_sum(d)), (name, i)
            assert x[8:16] == bytes(st(first + i, s) for s in range(8)) and x[16:144] == o, (name, i)
    assert not b.bad, b.bad[:5]
    print(f"PASS {name}: {b.reads} sector reads, no forbidden access")


def fails(name, code, start=0x5400, count=10, tweak=None, **kw):
    b = Board(kw.pop("flash", flash), **kw); b.load(start, count)
    if tweak: tweak(b)
    h, _ = b.run(); assert h[5] == code and h[0] == 0x534F4F42, h; assert not b.bad, b.bad[:5]
    print(f"PASS {name}: stops with result {code} and returns to the monitor")


if __name__ == "__main__":
    pad = max(len(x) for x in BIN.split(b"\n")); assert pad < 200, f"longest line {pad}"
    assert b"COMMAND" not in BIN; print(f"PASS upload safety: longest line in the code is {pad} bytes, limit 255")
    check("4K addressing", 0x5400, 300); check("2K-style addressing", 0x5400, 300, shift=12)
    check("ECC status kept", 0x5400, 64, status=lambda p, s: 0x2A if (p, s) == (0x5405, 6) else 2)
    check("continues on restart", 0x100, 90, runs=3); check("end of chip", 262144 - 150, 100, runs=2)
    fails("wrong addressing", 2, flash=lambda p: (b"\x11" * 4096, b"\x22" * 128))
    fails("controller hangs", 3, hang_after=20); fails("zero pages", 1, count=0); fails("too many pages", 1, count=24577)
    fails("past the chip", 1, start=262140); fails("damaged upload", 1, tweak=lambda b: b.uc.mem_write(0x43FC008, b"xxxx"))
    print("ALL PASS")
