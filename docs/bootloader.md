# What the loader source says about reading the SENSE flash

Source: `plappermaul/rtl8198c-loader`, commit `09d81d0b4aeb089064563a9457f356ecddb6f3b9`, tree `bootcode_rtl8198c/boot`.

Working notes from December 2026, in the order things were found. The short version is in `second-unit-comparison.md`.

**Match to the device:** the source is **v1.5f**, the router runs **v1.5g** (27 January 2017). The `NANDR` help text is identical, as are the TFTP and Esc messages quoted in the bench evidence. The source is configured for 2 KiB pages, the router has 4 KiB pages, and `ENABLE_TFTP` is not in the source command table. So everything below is strong evidence, not proof. The script checks each point on the device before relying on it.

| Question | Answer in v1.5f | Where |
|---|---|---|
| Argument order and radix | flash address, RAM address, size, ECC. All hexadecimal | `monitor/monitor.c:2593` |
| Address unit | **Counts spare bytes.** page = address / (4096 + 128). Must be page aligned, otherwise it prints an error and reads nothing | `flash/rtk_nand.c:565`, `:612` |
| Size unit | Data bytes only, no spare | `flash/rtk_nand.c:557` ff. |
| ECC | `1` enables correction. **Uncorrectable errors are not reported** | same function, reporting is under `#if 0` |
| Remapping | None. `NANDR` ignores the bad-block and virtual-to-real tables. The OEM log reported no bad blocks | same function |
| Can `NANDR` write flash? | No write or erase in its path | same function |
| Buffer used by TFTP GET | Current `LOADADDR`, with the **length of the last PUT** | `init/eth_tftpd.c:1537`, `:1910` |
| Boot counter | Goes up only when Linux is launched, not on Esc | `init/utility.c:1281` |

Active kernel: logical `0x05400000` is page `0x5400`, so the `NANDR` address is **`0x56A0000`**. The logical offset is not page aligned in this scheme and would have been rejected.

## Seen on the router, 26 December, 21:46 and 21:50

- `NANDR 56A0000` returned the header `63733663 80500000 05400000 010FFFF0`: signature `cs6c`, start `0x80500000`, flash offset `0x05400000`. **The address format is confirmed.**
- **The image is 17 MiB, not 2.** Header plus body is `0x1100000` bytes and ends at `0x06500000`, exactly where the OEM log puts `rootfs_data`. The image covers the kernel and the root filesystem, and the checksum covers all of it.
- **The byte swap is confirmed.** Page offset 3984 is `0xFF` in all 512 pages read. The same formula as in the 2 KiB source puts the real byte at spare byte 117. That second number is derived, not measured.
- No kernel copy was found in RAM. v1.5g accepts Esc right after `Check PASSED`, apparently before loading the kernel.
- Lines end with LF CR. Transfers ran at 0.2 to 0.55 MB/s.
- After Esc the watchdog register read `A5000000` (stopped). The earlier watchdog reset is still unexplained.
- The two full logs (74 KB) contain no corrupted text apart from a few bytes at power-on. The "garbled echo" at 21:51 was the monitor not answering at all after the second upload, see trap 4.

## Four traps

1. **Byte swap.** The normal read path swaps one byte per page with the spare area to protect the bad-block marker (`flash/rtk_nand.c:2115`). `NANDR` does not undo this, so the image checksum cannot pass on `NANDR` data alone.
2. **Cache.** `flush_cache()` has no effect in NAND builds (`arch/mips/kernel/cache.c:254`). The script uses the uncached address `0xA4000000`.
3. **TFTP length.** GET returns as many bytes as the last PUT had. The script uploads one 4 MiB file per boot and then reads in 4 MiB chunks.
4. **Uploads are scanned for commands.** After each upload v1.5f copies the file line by line into a 256-byte buffer without a length check (`get_command_one`, `init/eth_tftpd.c`). A line of 256 bytes or more overwrites loader memory. The first script version uploaded a pattern with 4096-byte lines. If v1.5g has this code, which the 3.5 s pauses after uploads suggest, that is the likely cause of the 21:51 hang. It affects RAM only and a power cycle clears it. Uploads now have 128-byte lines.

## How a chunk is accepted

Read, download, fill the buffer with a different flash area and confirm that it changed, read again, download again, compare SHA-256. The monitor's own echo of address and size must match for every read. Flash data only travels over TFTP.

`NANDR` does not report uncorrectable ECC errors. Two equal reads make a random error unlikely but cannot exclude a permanently damaged page. Only the image checksum can, once the swapped bytes are recovered.

## Recovering the swapped bytes

`NANDR` switches off the spare-area transfer, so `spare-reader/spare_reader.c` does it instead. It is uploaded inside the usual 4 MiB file, compared after upload, started with `J A43FC000`, and returns to the monitor. For each page it stores the spare bytes, the ECC status `NANDR` hides, and a checksum of the page data. `sense_repair.py` then ties each page to its spare data and accepts the result only if the image checksum passes.

**Limit found on 27 December:** For every 16 spare bytes, the controller returned only the first 8 on the real router: 6 file-system bytes and 2 of the 10 ECC bytes. The other 8 kept the pattern of our own upload. `sense_spare.py` recognises them and writes `0xFF`. The swapped byte 117 is among the bytes that were returned.

**Bad-block marker:** the chip keeps it at column 4096 of the raw page. The controller returns that as data byte 3984, so check it there before undoing the swap. Spare byte 0 is file-system data.

**Why it cannot write flash:** the only controller command in the program is `0x1B` (DMA read). It never touches the raw command, address or data registers. The emulator test fails on any other access.

**Tested:** the real binary on an emulated MIPS CPU with a model of the NAND controller, including wrong addressing, a hung controller and a damaged upload. The model comes from the v1.5f source and the OpenWrt driver, so it cannot prove how the real chip behaves.

## Review of the running v1.5g loader, 26 December

Source: `monitor-ram.bin` from the 22:20 run, reviewed offline. The loader is linked at the uncached address `0xA0000000`.

| Checklist point | v1.5g code | Result |
|---|---|---|
| NAND registers | RAM `+0x20`, spare `+0x24`, flash `+0x18`, command `+0x10`, status `+0x28` (`0xA000671C`) | matches |
| Read command | `0x1B` with spare transfer; `NANDR` uses `0x5B`, the same without it | matches |
| Page address shift | 13 for 4 KiB pages | matches |
| Swapped byte | page offset 3984 with spare byte 117, only for blocks 2 and up | **confirmed**, no longer an inference |
| `J` | masks `0xB8003000`, clears the interrupt bit, calls the address, returns normally | matches |
| Memory | no loader code refers to `0x04000000` to `0x04400000` except as the TFTP buffer; the stack is just below `0x00500000` | free to use |
| Line buffer | 256 bytes at `0xA0019BB4`, no length check | **confirmed** |

**`NANDR` cannot erase or write.** Its complete call tree is its own read loop plus text output. This matters because the loader's *normal* read path, in the v1.5f source, erases a block after an uncorrectable error. `NANDR` does not use that path.

**Compared by execution:** `spare-reader/test_against_loader.py` runs the router's own page-read, `NANDR` and `J` code and our reader on the same emulated controller. `NANDR` data plus our spare byte equals the loader's own corrected page on all 128 test pages. Not covered: the real chip's timing, and whether Ethernet carries on after about 10 s with interrupts masked. If it does not, a power cycle clears it.

**Upload overflow in an early run.** That run still used the old long-line pattern, because PowerShell keeps a compiled class until its window is closed. It overwrote about 3.8 KB of loader variables after the line buffer, in RAM only. `NANDR` uses none of them, so the image data is not affected. The class name now depends on its code, and every upload is checked for long lines before it is sent.

## First attempt with the spare reader, 26 December, 22:41

Stopped with `MONITOR STOPPED ANSWERING` after the upload. **The reader was never started.** The upload was complete, but the loader clears its 256-byte buffer once per line, and the new pattern had 262,144 lines. Its real code, run in the emulator and scaled with the 22:20 timing, needs about 48 s for that; the script waited 30 s. Lines are now 128 bytes long (about 15 s) and the script waits up to 2 minutes.

The interrupt mask at `0xB8003000` read `00000000`. That is this loader's normal state: it enables interrupts through a separate controller at `0xBBDC0000`, which `J` and the reader leave alone.

## Verified image, 26 December, 22:47

The spare reader ran on the router and returned to the monitor, and TFTP kept working afterwards. All 4,352 pages matched the earlier `NANDR` data by checksum, no page reported an ECC error, and the image's own 16-bit checksum passes with the bytes from spare position 117, the only one of 128 positions that fits.

`image-verified.bin`: 17,825,792 bytes, SHA-256 `77245459a3db7b369144e788fc17c1b1b7328b6d7b6ea51d390e9df6910eb125`.

This covers the active firmware image only. Since 27 December the whole chip is covered too, with `-ReadSpare -Partition all` and the same reader build. See `second-unit-comparison.md`.

## Watchdog

v1.5f stops the watchdog on Esc, and the register shows the same on v1.5g. If the router resets anyway, the script notes the time, catches the restart with Esc and continues with the unfinished chunk.

## Why to limit boots

The loader's normal read path marks a block bad and **erases it** on an uncorrectable read error (`flash/rtk_nand.c:1108`, `:1129`). `NANDR` does not. Three failed Linux starts can also switch the boot bank, so never cut power while Linux is starting.

## For the later RAM boot

An upload whose name contains `nfjrom` is executed at `LOADADDR` (`init/eth_tftpd.c:651`, `:1593`). This agrees with the wiki. No flash is written if `AUTOBURN` is 0.

