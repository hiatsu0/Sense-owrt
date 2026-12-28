# F-Secure SENSE (FSEC-SE161): hardware notes

From one unit, December 2026. Sources: stock boot log, stock 2021-09 firmware, and a full NAND dump. Flash layout, firmware headers and bootloader protocol are in [second-unit-comparison.md](second-unit-comparison.md).

| Part | Finding |
|---|---|
| SoC | Realtek RTL8198C, two MIPS 1074Kc CPUs, big-endian |
| RAM | 512 MiB DDR3: 256 MiB at `0x00000000` and 256 MiB at `0x30000000` (the second range needs HIGHMEM) |
| NAND | Micron MT29F8G08AB, 1 GiB, 4096 + 128 byte pages, 512 KiB blocks |
| Serial | 38400 8N1, 3.3 V, TX and RX inverted |
| Wi-Fi | Two RTL8814A-family radios on PCIe (`10ec:8813`). Amplifier variant (RFE type) not found |
| Bluetooth | RTL8761A firmware in the stock image |
| Ethernet | LAN = switch ports 0-3, WAN = port 4. The board has four jacks, so one LAN port is probably unwired. Which one is unknown |
| GPIO, all active-low | WPS button 61, reset button 62, status LED 63 |
| I2C bus 0 | `mma845x` accelerometer at `0x1d` |
| I2C bus 1 | `fli2cled` clock display at `0x72` ([protocol](display.md)). Both buses are the same SoC controller at `0x18000600` |

**Where the stock firmware keeps device data**

- `setting` (YAFFS2, inband tags): `hw.bin` with serial number, MAC addresses and Wi-Fi calibration. It is the only copy. Back it up before writing any flash.
- JFFS2 overlay right after the active and the backup image: user settings, including Wi-Fi names and passwords in plain text.
- `fsecure_data` (YAFFS2, mounted at `/data`): update files, device database, telemetry. Nothing in it looks needed for OpenWrt.

**Never publish a dump of those areas.** Old, deleted versions of files stay in flash too.
