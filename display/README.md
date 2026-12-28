# Clock display tool

`sense-display` writes text, a clock or numbers to the front display. `sense-status` is an optional example that uses it to show the network state. **Not tested on hardware yet.** Byte format: [docs/display.md](../docs/display.md).

Needs the I2C driver and `i2c-dev`, both in the image built from [`openwrt`](../openwrt). The tool itself is not in the image, so copy it to the router after booting.

```bash
export STAGING_DIR=/path/to/openwrt/staging_dir
make CC="$(ls "$STAGING_DIR"/toolchain-mips_24kc_*/bin/mips-openwrt-linux-musl-gcc)" LDFLAGS=-s
```

On the router:

```bash
./sense-display --device /dev/i2c-0 --init --brightness 3 clock 12:34
./sense-display --device /dev/i2c-0 text boot -
./sense-display --device /dev/i2c-0 off
./sense-status --device /dev/i2c-0 --watch
```

Without `--device`, nothing is sent: the tool only prints the bytes. `--help` lists all commands.

`sense-status` shows `UP` and the load average, or `nEt` with a code: `E01` no status, `E02` interface unavailable, `E03` interface down, `--` still connecting. `UP` only means that the interface is up, not that the internet works.

`make test` runs the tests on a PC. It needs a C compiler and Python 3.
