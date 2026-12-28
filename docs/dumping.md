# Dumping your own SENSE

Everything here **only reads** flash. It was used on one unit with bootloader v1.5g (2017-01-27), from Windows 11. Other bootloader versions are untested.

## You need

- A 3.3 V USB serial adapter that can invert TXD and RXD, such as an FT232R. The [OpenWrt wiki page](https://openwrt.org/toh/f-secure/sense) shows the header. Do not connect VCC.
- An Ethernet cable from the PC to a LAN jack, PC address `192.168.1.10`. The bootloader uses `192.168.1.6`.
- The Windows feature "TFTP Client", and a firewall that lets `tftp.exe` receive data from the router.
- PowerShell 5.1 or 7, and Python 3 for the checks.
- No other program on the COM port.

Start every run with the router **off**. Switch it on when the script says `POWER ON THE ROUTER NOW`. Switch it off again as soon as a run ends: if the stock firmware starts, it changes flash and the copy no longer matches.

<img width="1024" height="768" alt="image" src="https://github.com/user-attachments/assets/f4b6427c-63c7-438c-9493-8cc9bf940d18" />

## Steps

Run these from the `extraction` folder. Add `-Port COM3` or similar if your adapter is not COM5.

1. Whole chip without the spare area. It takes about 2 hours and stops cleanly after one hour. Run the same line again to continue.

   ```powershell
   .\sense-dump.ps1 -Partition all -OutDir "$HOME\SENSE-Private\full"
   ```

   `READ TWICE AND EQUAL, NOT VERIFIED` is the normal ending.

2. Spare area, about 8 minutes:

   ```powershell
   .\sense-dump.ps1 -ReadSpare -Partition all -OutDir "$HOME\SENSE-Private\full"
   ```

   `RESULT: COMPLETE` means every page matches step 1. The result is `chip-with-spare.bin`. Writing it back is **untested**.

   The file has all data and file-system bytes, but it is not a complete raw image: the controller returned only the first 8 of every 16 spare bytes. The rest is ECC and is filled with `0xFF`. The spare bytes are also not in the chip's own order, so do not write this file with an external programmer.

   This step runs a 960-byte program from RAM. The script refuses any other build of it.

3. Unpack it into the stock firmware images and your private files:

   ```powershell
   python -I ..\analysis\sense_unpack.py "$HOME\SENSE-Private\full\chip-with-spare.bin" "$HOME\SENSE-Private\unpacked"
   ```

4. Before you share anything, search it for your own strings. Unpack the firmware contents in WSL or Linux first (needs `squashfs-tools`):

   ```bash
   bash analysis/unpack_firmware.sh /path/to/unpacked/firmware
   ```

   It must end with `all ... images unpacked completely`. If an image fails, the search refuses to run, because it would miss that image's contents.

   ```powershell
   python -I ..\analysis\sense_search.py "$HOME\SENSE-Private\unpacked"
   ```

The dump holds your Wi-Fi password, serial number and device list. Never share anything outside `unpacked\firmware`, and share those files only after the search ends with `0 of ... strings`.

## If something goes wrong

- `MISSED Esc`: do not cut power. Wait for the login prompt, then power-cycle and run again.
- `STOPPED after 3 recoveries`, or any other red message: switch the router off and read `serial.log`.
- Never type `NANDW`, `NANDPIOW`, `NANDBE` or `NWB` at the monitor. They write or erase flash.
- **During extraction, never use a remote filename containing `nfjrom`.** The monitor can execute the upload immediately. The separate [OpenWrt RAM boot procedure](ram-boot.md) deliberately uses that name for a verified test image. Keep the two procedures in separate sessions.

## Tests

| Test | What it checks |
|---|---|
| `extraction/tests/run_tests.sh WORKDIR` | The dump script against a simulated router (Git Bash on Windows). It works in a new folder inside `WORKDIR` |
| `extraction/tests/test_repair.py READER_FOLDER` | The image repair. `READER_FOLDER` is the `reader` folder that `run_tests.sh` leaves behind |
| `extraction/tests/test_spare.py` | The checks of step 2 |
| `extraction/spare-reader/test_emulator.py` | The RAM program on an emulated CPU |
| `analysis/tests/test_unpack.sh` | That incomplete unpacking is never reported as clean (Linux or WSL) |

The simulator and the emulator need Python with the `unicorn` package. For the first, set `PY` to that Python.
