# OpenWrt for the SENSE: work in progress

**0.1-alpha.1: RAM only, untested on hardware.** Never flash the initramfs image or use `sysupgrade`.

Read the [Windows RAM boot guide](../docs/ram-boot.md) and the prerelease's `RAM-TESTING.md` before connecting a test unit. Use the binary and `SHA256SUMS` from `sense-ram-v0.1-alpha.1`. Earlier builds used the same filename.

For the matching patched source, cached downloads and rebuild instructions, use `SENSE-OpenWrt-0.1-alpha.1-source.tar.gz` from the prerelease. GitHub's automatic source archives contain only this repository snapshot. The exact patches, configuration and build metadata are in `SENSE-OpenWrt-0.1-alpha.1-build-inputs.zip`.

## Build from the fork

Base: [`undisputed-seraphim/openwrt`](https://github.com/undisputed-seraphim/openwrt/tree/rtl8198c_master), branch `rtl8198c_master`, commit `113142c7693567de0f3a3113f4a2a89f3bd841c9`.

| File | What it does |
|---|---|
| `0001` | Ethernet: WAN port per board (`realtek,wan-port`) instead of always port 0 |
| `0002` | NAND: swap position for 4 KiB pages. Refuses to attach to chips that are not 2048 + 64, because the controller setup is not ready for them |
| `0003` | F-Secure SENSE board: device tree, network, image. NAND disabled, `sysupgrade` refused |
| `0004` | NAND: reads and writes the bad-block marker at its physical position instead of spare byte 0. Needs `0002` |
| `0005` | I2C controller driver, enabled on the SENSE for the clock display at `0x72`. Needs `0003` |
| `0099` | Local workaround: takes `firmware-utils` from OpenWrt, because the pinned commit was not available. Do not submit |
| `sense-ram.config` | Build configuration |

```bash
git checkout 113142c7693567de0f3a3113f4a2a89f3bd841c9
git apply /path/to/openwrt/*.patch
cp /path/to/openwrt/sense-ram.config .config && make defconfig && make -j"$(nproc)"
```

**NAND is still disabled on the SENSE.** The controller setup for 4 KiB pages and the address cycles must be fixed first, and `0004` has only been tested against a simulated controller:

```bash
bash tests/run_nand_test.sh /path/to/openwrt/target/linux/realtek/files-6.18/drivers/mtd/nand/raw [chip-with-spare.bin]
```

**The I2C driver** uses the clock and pin settings of the stock firmware. Do not copy the pin setup from Realtek's SDK driver: it uses pins that appear to belong to the NAND on this board, and it clears unrelated bits in the shared pin register. OpenWrt should expose `/dev/i2c-0` (stock firmware uses `/dev/i2c-1`). This build includes `i2c-dev` and no SENSE display application. See the [read-only I²C checks in step 6](../docs/ram-boot.md#6-check-the-ram-boot-and-finish). The driver has only been tested against a simulated controller.

```bash
bash tests/run_i2c_test.sh /path/to/openwrt/target/linux/realtek/files-6.18/drivers/i2c/busses/i2c-rtl8198c.c
```

**If you already use the NAND driver on another board:** blocks that the old code marked bad have the mark in spare byte 0 only. With `0004` they count as good again. Blocks with a factory mark, which the old code missed, now count as bad.

Keep the preview isolated from the Internet and production networks. Physical jack mapping and LAN/WAN separation still need testing on an isolated bench.
