"""Offline regression checks for the encoder and the OpenWrt status worker."""
import json
import os
from pathlib import Path
import shlex
import shutil
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent


def run_tests(tmp):
    exe = tmp / "sense-display"
    subprocess.run([*shlex.split(os.environ.get("HOSTCC", "cc")), "-std=c11",
                    "-Wall", "-Wextra", "-Wpedantic", "-Werror", "-O2",
                    "-o", exe, ROOT / "sense-display.c"], check=True)

    def preview(*args):
        return subprocess.check_output([exe, *args], text=True)

    def check(expected, *args):
        frames = [bytes.fromhex(line).hex() for line in preview(*args).splitlines()]
        assert frames == expected, (args, frames, expected)

    # Reference frames observed at the stock display routines' ioctl boundary.
    blank = "00" * 17
    check(["81838898a0bf", blank, "b3", "100000000000000300"],
          "--init", "--brightness", "3", "boot", "2")
    check(["80828898a0bf"], "off")
    check([blank], "clear")
    check(["00e0e0e040404000c0"], "clock", "07:07")
    check(["0060f0d0602080e0c0"], "clock", "12:34")
    check(["0060f0d0602080e000"], "upper", "1234")
    check(["100203010202000200"], "number", "12")
    check(["100301030301030200"], "number", "5")
    check(["100607050602000600"], "number", "123")
    check(["100603010606040204"], "temp", "12")
    check(["100602020604040304"], "temp", "-3")
    check(["100701020705060304"], "temp", "25")
    check(["100f05020b090e0700"], "temp4", "25")
    for t in range(-9, 100):
        pair = f"{t:02d}"
        masks = bytes.fromhex(preview("lower", pair + " C"))
        row = bytes.fromhex(preview("temp4", str(t)))
        # Slot 3 is the upper square, with a, b, f, g lit. No auxiliary bits.
        assert row[0] == 0x10 and row[8] == 0 and len(row) == 9
        assert row == bytes(v | (4 if i in (1, 2, 6, 7) else 0)
                            for i, v in enumerate(masks)), t
    check(["0060f0d0602080e0000f070f0d050d0c00"], "raw", "065B4F663f077f6d")
    # Independent reference from the kernel's second transfer.
    check(["0000006060600060000606000000060600"], "raw", "005c5c0000636300")
    for step in range(1, 5):
        check(["10" + "00"*6 + f"{(1 << step) - 1:02x}00"], "boot", str(step))
    for dim in range(16):
        check([f"b{dim:x}"], "--brightness", str(dim))
    for digit in range(8):
        for segment in range(7):
            masks = bytearray(8)
            masks[digit] = 1 << segment
            frame = bytearray(17)
            frame[1 + (digit // 4)*8 + segment] = 1 << ((digit+4) % 8)
            check([frame.hex()], "raw", masks.hex())
    for minute in range(24 * 60):
        hhmm = f"{minute//60:02d}:{minute%60:02d}"
        digits = hhmm.replace(":", "")
        if digits[0] == "0":
            digits = " " + digits[1:]
        data = bytes.fromhex(preview("upper", digits))
        check([(data[:-1] + b"\xc0").hex()], "clock", hhmm)
    for count in (0, 5, 10, 87, 100, 999):
        data = bytes.fromhex(preview("lower", f"{count:02d}"))
        check([data.hex()], "number", str(count))
        check(["0060f0d0602080e0c0" + data[1:].hex()], "clock", "12:34", str(count))

    for args in [(), ("--init", "unknown"), ("--device", "/dev/null", "clear"),
                 ("--brightness", "-1"), ("--brightness", "16"), ("--init", "off"),
                 ("number", "1000"), ("number", "3x"), ("temp", "-10"),
                 ("temp", "100"), ("temp4", "-10"), ("temp4", "100"),
                 ("boot", "0"), ("boot", "5"), ("clock", "24:00"),
                 ("clock", "07:60"), ("upper", "abcde"), ("lower", "Z"),
                 ("raw", "ffff"), ("raw", "8000000000000000"),
                 ("raw", "000000000000000x"), ("text", "UP", "1", "extra")]:
        r = subprocess.run([exe, *args], capture_output=True)
        assert r.returncode == 2 and r.stdout == b"", args
    print("PASS  Encoder, 56 single segments, 1,440 clock values and invalid input")

    # Run an unmodified worker with synthetic ubus data and fixed time and load.
    worker = tmp / "sense-status"
    shutil.copyfile(ROOT / "sense-status", worker)

    def mock(name, code):
        path = tmp / name
        path.write_text(code)
        path.chmod(0o700)

    mock("ubus", """#!/bin/sh
[ "$*" = '-t 2 call network.interface.wan status' ] || exit 5
[ "$REPLY" != unavailable ] || exit 1
echo "$REPLY"
""")
    mock("jsonfilter", """#!/usr/bin/env python3
import json, sys
assert sys.argv[1] == '-e'
print(json.dumps(json.load(sys.stdin)[sys.argv[2][2:]]))
""")
    mock("date", "#!/bin/sh\necho '12:34'\n")
    shell = """
read() {
    if [ "$2" = load ]; then load=$LOAD; else command read "$@"; fi
}
. "$0"
"""

    def sample(reply, expected, *args, load="0.08"):
        env = dict(os.environ, PATH=f"{tmp}:/usr/bin:/bin", LOAD=load,
                   REPLY=json.dumps(reply) if reply is not None else "unavailable")
        result = subprocess.check_output(["/bin/sh", "-c", shell, worker, *args],
                                         env=env, text=True)
        assert result == preview(*expected), (reply, result, expected)

    sample(None, ["text", "nEt", "E01"])
    sample({}, ["text", "nEt", "E01"])
    sample({"up": False, "available": False}, ["text", "nEt", "E02"])
    sample({"up": 0, "available": 0}, ["text", "nEt", "E02"])
    sample({"up": False, "available": True, "pending": True}, ["text", "nEt", "--"])
    sample({"up": False, "available": True, "pending": False}, ["text", "nEt", "E03"])
    sample({"up": True}, ["text", "UP", "008"])
    sample({"up": 1}, ["text", "UP", "008"])
    sample({"up": True}, ["clock", "12:34", "108"], "--clock", load="1.08")
    sample({"up": True}, ["text", "UP", "HI"], load="10.00")
    print("PASS  OpenWrt worker with mocked network, time and load")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        run_tests(Path(directory))
