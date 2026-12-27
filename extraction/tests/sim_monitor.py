"""Simulated SENSE monitor for testing sense-dump.ps1. Data is synthetic.
Semantics from loader source v1.5f, corrected with what the real v1.5g router showed on 26 December 2026.
Serial console on TCP IP:PORT, TFTP on UDP IP:69. Usage: sim_monitor.py PORT SCENARIO [LOOPBACK_IP]
"""
from pathlib import Path
import hashlib, random, re, socket, struct, sys, threading, time

PORT, SCN = int(sys.argv[1]), sys.argv[2]
IP = sys.argv[3] if len(sys.argv) > 3 else "127.0.0.1"
PAGE, SPARE, COL = 4096, 128, 3984
rnd = random.Random(7)
ram = bytearray(rnd.randbytes(0x4800000))         # DRAM powers up as noise
st = dict(addr=0x80300000, last=0, tftp=False, burn=1, busy=0.0, nandr=0, gets=0, state="off", dead=False, tripped=False)
commands = []

body = bytearray(rnd.randbytes(0x10FFFF0 - 2))
body += struct.pack(">H", -sum(struct.unpack(f">{len(body)//2}H", body)) & 0xFFFF)
img = b"cs6c" + struct.pack(">III", 0x80500000, 0x5400000, len(body)) + bytes(body)
setting = setting0 = rnd.randbytes(0x500000)
if SCN != "noswap":                               # NANDR sees 0xFF where the swapped byte belongs
    r = bytearray(img); r[COL::PAGE] = b"\xff" * len(r[COL::PAGE]); raw_img = bytes(r)
    r = bytearray(setting); r[COL::PAGE] = b"\xff" * len(r[COL::PAGE]); setting = bytes(r)
else:
    raw_img = img
swap12 = lambda d: d[:PAGE] + d[2 * PAGE:3 * PAGE] + d[PAGE:2 * PAGE] + d[3 * PAGE:]
img2, raw_img2 = (swap12(img), swap12(raw_img)) if SCN.startswith("bank1") else (b"", b"")   # valid but different; header still says 0x05400000
BANK = {"bank1": "BootBank:1 ", "bank1b": "BootBank:1 ", "nobank": ""}.get(SCN, "BootBank:0 ")


def flash(a, n):
    out = bytearray(b"\xff" * n)
    for base, d in ((0x5400000, raw_img), (0x400000, setting), (0x9F00000, raw_img2)):
        lo, hi = max(a, base), min(a + n, base + len(d))
        if lo < hi: out[lo - a:hi - a] = d[lo - base:hi - base]
    return out


def page_and_spare(page):                        # for the emulated reader: spare byte 117 holds the swapped byte
    d, o = flash(page * PAGE, PAGE), bytearray(random.Random(page).randbytes(SPARE)); a = page * PAGE - 0x5400000
    if 0 <= a < len(img): o[117] = img[a + COL]
    a = page * PAGE - 0x400000
    if 0 <= a < len(setting0): o[117] = setting0[a + COL]
    a = page * PAGE - 0x9F00000
    if 0 <= a < len(img2): o[117] = img2[a + COL]
    return bytes(d), bytes(o)


def run_reader(entry):                           # executes the uploaded bytes on an emulated MIPS CPU
    sys.path.insert(0, str(Path(__file__).parent.parent / "spare-reader")); from test_emulator import Board
    b = Board(page_and_spare); b.uc.mem_write(0x4000000, bytes(ram[0x4000000:0x4400000])); b.want = 0x8900; assert entry == 0xA43FC000
    if SCN == 'spare2nd' and st.setdefault('j', 0) == 3: b.flash = lambda p: (page_and_spare(p)[0], bytes(128))
    st['j'] = st.get('j', 0) + 1; b.run(); ram[0x4000000:0x4400000] = b.uc.mem_read(0x4000000, 0x400000)
    print("reader ran,", b.reads, "sector reads", *(["FORBIDDEN " + x for x in b.bad[:3]]), flush=True)


def phys(a): return a & 0x1FFFFFFF


srv = socket.create_server((IP, PORT)); udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); udp.bind((IP, 69))
print("ready truth", hashlib.sha256(img).hexdigest(), hashlib.sha256(raw_img).hexdigest(), hashlib.sha256(setting).hexdigest(), hashlib.sha256(img2).hexdigest(), hashlib.sha256(raw_img2).hexdigest(), hashlib.sha256(setting0).hexdigest(), flush=True)
con, _ = srv.accept(); con.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
out = lambda s: con.sendall(s.replace("\n", "\n\r").encode("latin1"))      # the real monitor sends LF CR


def boot(watchdog=False):
    st.update(tftp=False, burn=1, last=0, busy=0.0, addr=0x80300000, state="booting", dead=False)
    ram[0x4000000:0x4400000] = rnd.randbytes(0x400000)
    if SCN != "atprompt": out("Nand booting..\ninitFlash\nDDR3:512 MB\n" + ("Reboot Result from Watchdog Timeout!\n" if watchdog else "") +
        "---Realtek RTL8198C boot code at 2017.01.27-15:07+0200 v1.5g (1000MHz)\n\nBOOTInfo: Status: " + BANK + "BootCnt:1 BootMode:1 BootMaxCnt:3 UpgradeMode:0\n")
    if SCN == "atprompt": st["state"] = "prompt"; return      # Esc was pressed earlier, by hand
    if SCN.startswith("missed"): out("Jump to image start=0x80500000...\nDecompressing kernel... done!\n")


def tftp():
    while True:
        pkt, cli = udp.recvfrom(2048)
        if not st["tftp"]: continue
        op, name = struct.unpack(">H", pkt[:2])[0], pkt[2:].split(b"\0")[0].decode()
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM); s.bind((IP, 0)); s.settimeout(5); base = phys(st["addr"])
        if op == 2:
            if st["burn"] or "nfjrom" in name: print("FORBIDDEN upload", flush=True)
            out(f"\n**TFTP Client Upload, File Name: {name}\n"); s.sendto(struct.pack(">HH", 4, 0), cli); n = 0; want = 1
            while True:
                d, cli2 = s.recvfrom(2048); blk = struct.unpack(">H", d[2:4])[0]
                if blk != want: s.sendto(struct.pack(">HH", 4, want - 1), cli2); continue
                ram[base + n:base + n + len(d) - 4] = d[4:]; n += len(d) - 4
                s.sendto(struct.pack(">HH", 4, blk), cli2); want += 1
                if len(d) < 516: break
            if max(map(len, bytes(ram[base:base + n]).split(b"\n"))) >= 256: print("FORBIDDEN upload overflows the loader's 256-byte line buffer", flush=True)
            lines = bytes(ram[base:base + n]).count(b"\n")       # real cost: 129 ns per instruction, measured on the router
            st["busy"] = time.time() + ((1100 * lines + 20 * n) * 129e-9 if SCN == "slowscan" else 3.5); st["last"] = n
            print(f"upload scan takes {st['busy'] - time.time():.0f} s", flush=True)
            if SCN == "badupload": ram[0x43FC100] ^= 1
            out(f"\n**TFTP Client Upload File Size = {n:08X} Bytes at {st['addr']:X}\n\nSuccess!\n<RealTek>")
        else:
            st["gets"] += 1; out(f"\n**TFTP GET File {name},Size {st['last']:X} Byte\n"); blk = 1; n = st["last"]
            while True:
                if SCN == "loop" and blk == 1500: st["tftp"] = False; boot(True); break
                if SCN == "reboot" and st["gets"] == 3 and blk == 1500: st["tftp"] = False; boot(True); break
                off = 512 * (blk - 1); d = bytes(ram[base + off:base + min(off + 512, n)])
                s.sendto(struct.pack(">HH", 3, blk) + d, cli); s.recvfrom(2048); blk += 1
                if len(d) < 512:
                    out("\n*TFTP Client Down" + ("\xf8\x13" if SCN == "noisy" else "load Success! File Size = %X Bytes\n.Success!\n<RealTek>" % n)); break
        s.close()


def run(line):
    a = line.split(); c = a[0].upper(); commands.append(line)
    if c == "AUTOBURN": st["burn"] = int(a[1]); out("AutoBurni\xf0g=0\n" if SCN == "noisy" and commands.count(line) == 1 else f"AutoBurning={a[1]}\n")
    elif c == "ENABLE_TFTP": st["tftp"] = True; out("\nChanging status of the tftpd to 1\n")
    elif c == "IPCONFIG": out(" Target Address=192.168.1.6\n")
    elif c == "LOADADDR": st["addr"] = int(a[1], 16); out(f"Set TFTP Load Addr 0x{st['addr']:x}\n")
    elif c == "DW" and a[1] == "A4000000": out("A4000000:\t%08X\t%08X\t%08X\t%08X\n" % struct.unpack(">4I", ram[0x4000000:0x4000010]))
    elif c == "DW" and a[1] == "B8003000": out("B8003000:\t00008900\t00000000\t00000000\t00000000\n")
    elif c == "DW": out("B8003110:\tC0000000\t80000000\t000E0000\tA5000000\n")
    elif c == "J": out("---Jump to address=%s\n\nreboot.......\n" % a[1]); run_reader(int(a[1], 16))
    elif c == "NANDR":
        if SCN == "resume": time.sleep(2)           # slow flash: the 55 s limit must stop the first run on any PC
        st["nandr"] += 1; fa, ia, n = (int(x, 16) for x in a[1:4]); out(f"Read NAND Flash from 0x{fa:08X} to 0x{ia:08X} with 0x{n:08X} bytes ?\n")
        if fa % (PAGE + SPARE) or SCN == "otherformat": out("\n\rflash_address must be page(0x1000+0x80 Bytes) aligned!\n"); return
        if SCN == "stale" and st["nandr"] > 1: return                        # reads silently stop working
        la = fa // (PAGE + SPARE) * PAGE + (0x3000 if SCN == "wrongpage" else 0)
        ram[phys(ia):phys(ia) + n] = flash(la, n)
        if SCN == "biterror" and st["nandr"] == 1: ram[phys(ia) + 0x12345] ^= 4
    else: print(f"FORBIDDEN command {line}", flush=True)


def revive():                                     # someone power-cycles the hung router
    time.sleep(37); boot()


threading.Thread(target=tftp, daemon=True).start(); time.sleep(0.2); boot()
line, seen, escs = "", 0, 0
try:
    while (b := con.recv(1)):
        ch = b.decode("latin1")
        if st["state"] == "booting":
            line = ""
            if ch == "\x1b" and not SCN.startswith("missed"): st["state"] = "prompt"; out("\n---Escape booting by user\n\n---Ethernet init Okay!\n<RealTek>")
            continue
        time.sleep(max(0, st["busy"] - time.time()))
        if SCN == "hang" and st["nandr"] >= 4 and not st["tripped"]: st["tripped"] = st["dead"] = True; threading.Thread(target=revive, daemon=True).start()
        if st["dead"] or ch == "\x1b": continue
        if ch == "\r":
            out("\n")
            if line: run(line)
            line = ""; out("<RealTek>")
        elif ch == "\b":
            if line: line = line[:-1]; out("\b \b")
        else:
            seen += 1
            if SCN in ("noisy", "garble") and seen % 60 == 14: line += "#" if SCN == "garble" else ch; out("\xf1")
            else: line += ch; out(ch)
except OSError: pass
print("COMMANDS", *commands, sep="\n  ", flush=True)
