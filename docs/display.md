# Clock display protocol

The display is an I2C device at 7-bit address `0x72`: two rows of four seven-segment digits. The controller chip is unknown. The bytes below come from the stock 2021-09 firmware. **Not tested on hardware from OpenWrt yet.**

Send each line as one plain I2C write. There is no register address, and nothing needs to be read.

| Operation | Bytes (hex) |
|---|---|
| Turn on | `81 83 88 98 a0 bf` |
| Turn off | `80 82 88 98 a0 bf` |
| Brightness 0-15 | `b0` to `bf` |
| Clear both rows | 17 zero bytes |
| Upper row `12:34` | `00 60 f0 d0 60 20 80 e0 c0` |
| Lower row `12` | `10 02 03 01 02 02 00 02 00` |

## Digits

| Write | Length | Contents |
|---|---|---|
| Upper row | 9 | `00`, 7 segment bytes, symbol byte |
| Lower row | 9 | `10`, 7 segment bytes, symbol byte |
| Both rows | 17 | `00`, 8 upper bytes, 8 lower bytes |

The data is ordered **by segment, not by digit**: one byte each for segments a, b, c, d, e, f, g. In each byte, bits 4-7 are the upper row's digits 1-4, and bits 0-3 the lower row's.

Example: in `1234`, segment a (the top bar) is lit in digits 2 and 3, so the first segment byte is `20 | 40 = 60`.

The stock clock sets the upper symbol byte to `c0`, probably the colon. The stock temperature display sets the lower one to `04`, meaning unknown.

## Trying it on OpenWrt

Easiest with [`sense-display`](../display). To send raw bytes instead, use `i2ctransfer` from `i2c-tools` (OpenWrt's packages feed, not included in `sense-ram.config`). Both need the I2C driver, patch `0005`. The bus is 0 in OpenWrt and 1 in the stock firmware.

```bash
i2ctransfer -y 0 w6@0x72 0x81 0x83 0x88 0x98 0xa0 0xbf              # on
i2ctransfer -y 0 w1@0x72 0xb3                                       # brightness 3
i2ctransfer -y 0 w9@0x72 0x00 0x60 0xf0 0xd0 0x60 0x20 0x80 0xe0 0xc0  # 12:34
```

Still to check on a real unit: digit order, the colon and other symbols, and brightness.
