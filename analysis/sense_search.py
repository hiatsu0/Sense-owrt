"""Search the unpacked router data for strings you do not want to publish. Never prints a string, only where it was found.
  python -I sense_search.py FOLDER          asks for your strings, hidden while typing. An empty line starts the search
  python -I sense_search.py FOLDER --auto   takes Wi-Fi names, keys, hashes and device numbers from the private files itself
Upper and lower case are the same, except in the hex and base64 forms: type the string exactly as it is used.
Also tried: UTF-16, hex, base64, URL form, and MAC addresses with other separators or as bytes.
Not found is no proof: a value that was hashed, encrypted or split up cannot be found this way.
Exit code 0: no string is in the firmware. 1: at least one is. 2: the search was not complete, so it proves nothing.
"""
import base64, collections, getpass, hashlib, re, sys, tarfile, urllib.parse, zlib
from pathlib import Path


def forms(s):
    b = s.encode(); f = {"text": b, "UTF-16": s.encode("utf-16le"), "UTF-16 (big-endian)": s.encode("utf-16be"), "hex": b.hex().encode(), "URL": urllib.parse.quote(s, safe="").encode()}
    if len(b) >= 6:
        for k in range(3):
            e = base64.b64encode(bytes(k) + b).rstrip(b"=")
            f[f"base64 {k}"] = e[(0, 2, 3)[k]:len(e) - (1 if (len(b) + k) % 3 else 0)]
    h = re.sub(r"[:\-. ]", "", s)
    if re.fullmatch(r"[0-9A-Fa-f]{12}", h):
        f.update({"plain MAC": h.encode(), "MAC as bytes": bytes.fromhex(h)})
        for c in ":-": f["MAC with " + c] = c.join(h[i:i + 2] for i in range(0, 12, 2)).encode()
    return {k: v.lower() for k, v in f.items()}


def blobs(folder):                                  # (public?, name, data)
    for f in sorted((folder / "firmware").iterdir()):
        if f.suffix == ".bin": yield True, f.name, f.read_bytes()
        elif f.suffix == ".tar":
            with tarfile.open(f) as t:
                for m in t:
                    yield True, f"{f.name}: {m.name} (name)", (m.name + "\n" + m.linkname).encode()
                    if m.isfile(): yield True, f"{f.name}: {m.name}", t.extractfile(m).read()
    for f in sorted((folder / "private").rglob("*")):
        if f.is_file(): yield False, str(f.relative_to(folder)), f.read_bytes()


def not_ready(folder):                              # every image must have a complete .tar made from exactly that image
    bad, bins = [], sorted((folder / "firmware").glob("*.bin"))
    if not bins: bad.append("no .bin files in " + str(folder / "firmware"))
    for f in bins:
        t = f.with_suffix(".tar")
        if not t.is_file(): bad.append(f"{f.name}: not unpacked"); continue
        try:
            with tarfile.open(t) as x: h = x.extractfile("unpacked-from.txt").read().decode().strip()
        except (tarfile.TarError, KeyError): bad.append(f"{t.name}: damaged, or made by an older version"); continue
        if h != hashlib.sha256(f.read_bytes()).hexdigest(): bad.append(f"{t.name}: made from another image")
    return bad


cut = []                                            # places where the search had to stop early


def deeper(name, b):                                # gzip members inside a file
    yield name, b
    i = -1; n = 0
    while (i := b.find(b"\x1f\x8b\x08", i + 1)) >= 0:
        if n == 50: cut.append(name); break
        d = zlib.decompressobj(31)
        try: x = d.decompress(b[i:], 1 << 26); n += 1
        except zlib.error: continue
        if d.unconsumed_tail and not d.eof: cut.append(name)
        if len(x) > 32: yield name + " (gzip inside)", x


def collect(folder):                                # label -> value, values are never shown
    v = {}; p = folder / "private"
    for f in p.rglob("wireless"):
        for i, l in enumerate(f.read_text("latin1").splitlines()):
            if m := re.match(r"\s*option\s+(\w*(?:ssid|key|psk|pass|secret|identity)\w*)\s+['\"]?(.*?)['\"]?\s*$", l): v[f"{f.relative_to(p).parts[0]} wireless line {i + 1} {m[1]}"] = m[2]
    for f in p.rglob("*all-versions.bin"):
        for i, m in enumerate(re.finditer(rb"option\s+(\w*(?:ssid|key|psk|pass)\w*)\s+'([^'\n]+)'", f.read_bytes())): v[f"{f.name[:20]} old version {i} {m[1].decode()}"] = m[2].decode("latin1")
    for f in list(p.rglob("shadow")) + list(p.rglob("mosquitto.pw*")):
        for l in f.read_text("latin1").splitlines():
            q = l.split(":")
            if len(q) > 1 and len(q[1]) > 4: v[f"{f.name} hash of {q[0] if len(q[0]) < 20 else 'device id'}"] = q[1]
    default = b""                                   # every SENSE ships with this table, so its texts are not yours
    for t in (folder / "firmware").glob("*.tar"):
        with tarfile.open(t) as x: default += x.extractfile("rootfs/lib/wifi/hw.bin").read()
    for f in p.glob("setting/**/*"):                # serial number and random values: texts in the hardware settings
        if f.is_file():
            for m in re.finditer(rb"[\x21-\x7e]{8,64}", f.read_bytes()):
                if m[0] not in default: v[f"{f.name} text at offset {m.start()}"] = m[0].decode()
    for f in p.rglob("*.key"): v[f"{f.relative_to(p)}"] = f.read_text("latin1").splitlines()[3].strip()
    for f in p.rglob("bdaddr"): v["Bluetooth address"] = f.read_text("latin1").strip()
    return v


def main():
    if bad := not_ready(Path(sys.argv[1])):
        print("\n".join(bad) + "\nRESULT: NOT SEARCHED. Run unpack_firmware.sh on the firmware folder first and check that it ends without failures."); return 2
    folder = Path(sys.argv[1]); auto = "--auto" in sys.argv; want = collect(folder) if auto else {}
    while not auto:
        s = getpass.getpass(f"String {len(want) + 1} (hidden, empty line to start): ").strip()
        if not s: break
        if len(s) < 4: print("  Too short, use at least 4 characters."); continue
        want[f"String {len(want) + 1}"] = s
    byval = collections.OrderedDict()
    for k, s in want.items():
        if len(s) >= 4: byval.setdefault(s, k)
    if not byval: print("RESULT: NOT SEARCHED. There was no string to search for."); return 2
    print(f"Searching for {len(byval)} different strings ({sum(len(s) < 4 for s in want.values())} too short, skipped) ..."); pats = {k: forms(s) for s, k in byval.items()}
    hits = {k: collections.OrderedDict() for k in pats}; files = collections.Counter()
    for public, name, data in blobs(folder):
        files[public] += 1
        for nm, b in deeper(name, data):
            low = b.lower()
            for k, fs in pats.items():
                for form, x in fs.items():
                    if x in low: hits[k].setdefault((public, nm), []).append(form)
    print(f"Searched {files[True]} firmware entries and {files[False]} private files.\n"); bad = 0
    for k, h in hits.items():
        pub = [(n, f) for (p, n), f in h.items() if p]; pri = [n for (p, n) in h if not p]; bad += bool(pub)
        print(f"{'FOUND IN FIRMWARE' if pub else 'not in firmware  '}  {k}   (private files: {len(pri)})")
        for n, f in pub[:12]: print(f"      {n}  [{', '.join(f)}]")
        if len(pub) > 12: print(f"      ... and {len(pub) - 12} more")
        if not auto:
            for n in pri[:12]: print(f"      private: {n}")
    print(f"\nRESULT: {bad} of {len(pats)} strings are in the firmware files.")
    if cut: print(f"NOT COMPLETE: compressed data in {len(cut)} places was too large to search fully, first: {cut[0]}")
    return 1 if bad else 2 if cut else 0


if __name__ == "__main__":
    if len(sys.argv) < 2: sys.exit(__doc__)
    sys.exit(main())
