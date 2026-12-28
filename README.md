# F-Secure SENSE: firmware dump and OpenWrt groundwork

The F-Secure SENSE (FSEC-SE161) is a discontinued router with a Realtek RTL8198C. This repository collects what is needed to give it a second life with OpenWrt.

The flash layout is documented. **OpenWrt 0.1-alpha.1 is an unofficial RAM-only developer preview, untested on hardware.** There is no flash installation method.

For the I²C build, see the [Windows RAM boot guide](docs/ram-boot.md) and the `RAM-TESTING.md` asset in the `sense-ram-v0.1-alpha.1` prerelease. Read both before connecting a test unit. An ordinary TFTP upload can corrupt the boot monitor's memory.

| Folder | Contents |
|---|---|
| [`docs`](docs) | [Hardware](docs/hardware.md), [comparison with the wiki unit](docs/second-unit-comparison.md) (flash layout, image headers, bootloader protocol), [bootloader notes](docs/bootloader.md), [clock display protocol](docs/display.md), [how to dump your own](docs/dumping.md) |
| [`firmware`](firmware) | The three stock firmware images, without user data |
| [`extraction`](extraction) | Read-only dump script for Windows, RAM-only spare-area reader, checks and tests |
| [`analysis`](analysis) | Unpack a dump, and search it for private strings before sharing |
| [`openwrt`](openwrt) | Patches and build configuration |
| [`display`](display) | Tool for the clock display, for use on the router |

Built on the work of others: the [OpenWrt wiki page](https://openwrt.org/toh/f-secure/sense), [OpenWrt PR #11094](https://github.com/openwrt/openwrt/pull/11094), [`undisputed-seraphim/openwrt`](https://github.com/undisputed-seraphim/openwrt/tree/rtl8198c_master) and [`plappermaul/rtl8198c-loader`](https://github.com/plappermaul/rtl8198c-loader).

**At your own risk.** The tools were used on one unit. Do not publish a full dump of your router: it holds your Wi-Fi password and serial number.
