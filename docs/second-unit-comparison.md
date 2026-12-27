# F-Secure SENSE (FSEC-SE161): second-unit comparison

Prepared for [OpenWrt PR #11094](https://github.com/openwrt/openwrt/pull/11094#issuecomment-7881789306), 27 December 2026

Data from a second **F-Secure SENSE, model FSEC-SE161**, as asked for in the PR. It has **512 MiB of RAM** and **1 GiB of NAND**, which matches your numbers. I read the whole NAND from the bootloader, and all three stock firmware images on it pass their own checksum.

The full dump holds personal and device-specific data (Wi-Fi credentials, serial number, calibration), so **it will stay private**.

## RAM and serial port

- **RAM is in two separate ranges:** 256 MiB at `0x00000000` and 256 MiB at `0x30000000`, as reported by the stock kernel. The gap between them must stay unmapped. The second range needs HIGHMEM. More in [hardware.md](hardware.md).
- **The serial port is inverted:** 38400 8N1 at 3.3 V, with both TX and RX inverted. I used a USB adapter with TXD and RXD inversion turned on and flow control off. The board's own inverter circuit is still in place.

## Compared with the wiki unit

The wiki columns come from its [OEM boot log](https://openwrt.org/toh/f-secure/sense#oem_bootlog), saved on 13 December 2026. I don't know whether your unit is the same one.

| Observation | Wiki unit | This unit |
|---|---|---|
| Bootloader | v1.5g, 2017-08-30 | v1.5g, 2017-01-27 |
| Stock Linux 3.10.49 build | 2017-10-26 | 2021-09-27 |
| `rootfs_data` start | `0x06480000` | `0x06500000` |
| `rootfs_data` size | 58.5 MiB | 58 MiB |
| `eth1` VLAN 8 member mask | `0x10` | `0x110` |
| `eth0` VLAN 9 member mask | `0x10f` | `0x10f` |

On this unit `rootfs_data` starts exactly where the firmware image ends (`0x05400000` + `0x1100000`). Derive this boundary from each image.

## Flash layout

Reported by the stock kernel. End offsets are exclusive.

| Partition | Start | End | MiB |
|---|---:|---:|---:|
| `boot` | `0x00000000` | `0x00400000` | 4 |
| `setting` | `0x00400000` | `0x00900000` | 5 |
| `factory_firmware` | `0x00900000` | `0x05400000` | 75 |
| `linux` | `0x05400000` | `0x05600000` | 2 |
| `rootfs` | `0x05600000` | `0x09f00000` | 73 |
| `linux_backup` | `0x09f00000` | `0x0ea00000` | 75 |
| `fsecure_data` | `0x0ea00000` | `0x3a000000` | 694 |

- The last 96 MiB are outside this map. All their data bytes are `0xFF`, and so are the spare bytes the controller returned for them (the first 8 of every 16).
- Your comment lists `fsecure_data` as 808 MiB. Here it is 694 MiB, as in the wiki log. With 808 MiB the partitions would add up to 1,042 MiB, more than the chip holds.

## Firmware images (cvimg)

All three use the standard 16-byte big-endian header, and the 16-bit sum over the body is zero for each.

| Field | Active | Backup | Factory |
|---|---|---|---|
| Offset in NAND | `0x05400000` | `0x09f00000` | `0x00900000` |
| Kernel build date | 2021-09-27 | 2021-03-08 | 2017-03-16 |
| Signature | `cs6c` | `cs6c` | `cs6c` |
| Start address | `0x80500000` | `0x80500000` | `0x80500000` |
| Burn address | `0x05400000` | `0x05400000` | `0x05400000` |
| Body length | `0x010ffff0` | `0x010ffff0` | `0x00fffff0` |
| LZMA kernel at image offset | `0x180c` | `0x180c` | `0x180c` |
| SquashFS at image offset | `0x200000` | `0x200000` | `0x200000` |
| SquashFS size in bytes | 15,433,828 | 15,429,472 | 14,508,606 |

- **The active image is identical, byte for byte, to F-Secure's own update payload.** The router had downloaded that file and still kept it in `fsecure_data`. The file has 4 more bytes at the end. This confirms both the dump method and the byte swap described below.
- One image covers the kernel **and** the root filesystem, and its checksum covers both.
- The burn address is `0x05400000` even in the backup and factory banks. It does not tell where an image is stored.

SHA-256 of header + body, with the swapped bytes put back:

```
active   77245459a3db7b369144e788fc17c1b1b7328b6d7b6ea51d390e9df6910eb125
backup   178e90172b16ac5bd2628b5dcf9a3ca718dfea857ae2770ea95bf502463cf6a8
factory  d339944ac41a183802bf5e072d6801a63d7adb14ec1d28f36fd23048077d45ea
```

## NAND details

Micron MT29F8G08AB: 2,048 blocks of 512 KiB, 4096 + 128 byte pages.

- **One byte per page is swapped with the spare area**, from block 2 on: page offset **3984** with spare byte **117**. The manufacturer's bad-block marker sits at column 4096 of the raw page. The controller works in units of 512 + 16 bytes, so it returns that column as data byte 3984. The swap keeps payload data out of it.
- **Look for the marker at data byte 3984 before undoing the swap**, not at spare byte 0. Spare byte 0 belongs to the filesystem: 232 blocks in the two overlays have a JFFS2 clean marker there.
- **Bad blocks:** the stock driver reported none. The dump agrees: from block 2 on, the marker byte is `0xFF` on the first two pages of every block except 2, 3, 4, 5 and 7. Those hold the vendor's mapping tables and carry its `0xBB` tag.
- **Vendor mapping tables:** all 1,946 virtual-to-real entries are identity mappings, and all 102 replacement blocks are unused.

## Bootloader (v1.5g, 2017-01-27)

- Esc on the serial port stops the boot and opens the monitor.
- **`NANDR <flash> <ram> <size> <ecc>`** reads NAND to RAM. All arguments are hexadecimal. The flash address counts the spare bytes: page × `0x1080`. The active image is page `0x5400`, so its address is `0x56A0000`. The size counts data bytes only.
- `NANDR` neither undoes the byte swap nor returns the spare area, and it does not report uncorrectable ECC errors. Image checksums fail on its output alone.
- **TFTP:** `LOADADDR` sets the RAM buffer for both directions. GET returned as many bytes as the last PUT had.
- **Long lines in uploads:** I only used TFTP PUT into a RAM buffer, with `AUTOBURN 0` and ordinary file names. On that path the loader scans the file line by line into a 256-byte buffer without a length check, so a longer line overwrites its own memory. I kept lines at 128 bytes. Other upload paths are untested.
- `J <address>` calls code in RAM and returns to the monitor if that code returns.

## For the development branch

Checked against `rtl8198c_master` at commit `113142c`, by reading the code:

- **WAN port:** the Ethernet driver always treats port 0 as WAN. SENSE uses **LAN = switch ports 0-3, WAN = port 4**. The stock `uci-defaults/network` script (`0 1 2 3 6t` and `4 6t`), a table in the stock kernel and the VLAN masks agree. Without a change, the WAN jack shares a VLAN with LAN ports.
- **NAND page size:** the driver hard-codes the swap position for 2 KiB pages (2000 and 53) and sets the controller to 2 KiB pages and 4 address cycles before it scans the chip.
- **NAND bad blocks:** `rtl8198c_nand_block_bad()` and `rtl8198c_nand_block_markbad()` use spare byte 0 as the controller returns it. That is not where the physical marker is. JFFS2 clean markers look like bad blocks: run against this dump, the code reports 232 of them. A block marked bad does not get the physical marker either. I have a patch that uses the physical position. It passes tests against a simulated controller and reports 0 bad blocks on this dump, but it has not run on hardware.
- **GPIOs**, all active-low, from the stock kernel's board data: WPS button 61, reset button 62, status LED 63.
- **Wi-Fi:** two PCIe devices `10ec:8813`.

I have not booted any OpenWrt build on this unit yet. Which jack belongs to which port, and LAN/WAN isolation on the wire, are untested.

## What would help from your unit

1. The 16-byte cvimg header of each bank, and the image checksums if you have them.
2. The bootloader version and date, and whether `NANDR` counts addresses the same way.
3. The VLAN 8 mask. Here it has bit 8 set (`0x110`), and I don't know what that bit stands for.
4. Where the 808 MiB for `fsecure_data` comes from.
