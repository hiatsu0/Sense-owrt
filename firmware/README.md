# Stock firmware images

Read from one F-Secure SENSE (FSEC-SE161) in December 2026. Each holds the vendor kernel and root filesystem, starts at its `cs6c` header and ends before the user settings.

| File | Partition | Kernel build date | Bytes |
|---|---|---|---:|
| `firmware-2017-03-factory.bin` | `factory_firmware` | 2017-03-16 | 16,777,216 |
| `firmware-2021-03-backup.bin` | `linux_backup` | 2021-03-08 | 17,825,792 |
| `firmware-2021-09-active.bin` | `linux` + `rootfs` | 2021-09-27 | 17,825,792 |

- Each image passes its own 16-bit checksum, with the swapped byte of every page put back (see `../docs/bootloader.md`).
- The 2021-09 image is byte for byte the update file F-Secure delivered to the router. That file has 4 more bytes at the end.
- **Do not send these to the bootloader for testing.** Restoring from them is untested.

**Rights:** this is F-Secure's software, with open-source parts under their own licences. It is not covered by any licence of this repository. It is here for interoperability and to keep a discontinued device usable.
