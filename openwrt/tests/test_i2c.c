// SPDX-License-Identifier: GPL-2.0-only
/* Simulated RTL8198C I2C controller and system registers for the driver. See run_i2c_test.sh. */
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

/* ── the few kernel things the driver uses ── */
typedef uint8_t u8; typedef uint16_t u16; typedef uint32_t u32;
#define __iomem
#define BIT(n) (1U << (n))
#define ARRAY_SIZE(a) (sizeof(a) / sizeof((a)[0]))
#define GFP_KERNEL 0
#define THIS_MODULE NULL
#define IS_ERR(p) ((uintptr_t)(p) > (uintptr_t)-4096)
#define PTR_ERR(p) ((int)(intptr_t)(p))
#define ERR_PTR(e) ((void *)(intptr_t)(e))
#define dev_dbg(d, ...) ((void)(d))
#define dev_err_probe(d, e, ...) ((void)(d), e)
#define strscpy(d, s, n) snprintf(d, n, "%s", s)
#define MODULE_DEVICE_TABLE(a, b)
#define MODULE_DESCRIPTION(x)
#define MODULE_LICENSE(x)
#define module_platform_driver(d) static struct platform_driver *the_driver = &d
#define I2C_M_RD 1
#define I2C_M_TEN 0x10
#define I2C_FUNC_I2C 1
#define I2C_AQ_NO_ZERO_LEN 0x60
struct device_node { u32 pins[16]; int n; };
struct device { struct device *parent; struct device_node *of_node; void *priv; };
struct platform_device { struct device dev; };
struct of_device_id { const char *compatible; };
struct platform_driver { int (*probe)(struct platform_device *); struct { const char *name; const struct of_device_id *of_match_table; } driver; };
struct i2c_msg { u16 addr, flags, len; u8 *buf; };
struct i2c_adapter;
struct i2c_algorithm { int (*xfer)(struct i2c_adapter *, struct i2c_msg *, int); u32 (*functionality)(struct i2c_adapter *); };
struct i2c_adapter_quirks { unsigned long flags; int max_num_msgs; u16 max_write_len, max_read_len; };
struct i2c_adapter { void *owner; const struct i2c_algorithm *algo; const struct i2c_adapter_quirks *quirks; struct device dev; char name[48]; void *data; };
struct regmap { int x; };
static struct regmap map; static struct i2c_adapter *added; static bool no_sys; static long long now_us;
static void *i2c_get_adapdata(struct i2c_adapter *a) { return a->data; }
static void i2c_set_adapdata(struct i2c_adapter *a, void *d) { a->data = d; }
static void platform_set_drvdata(struct platform_device *p, void *d) { p->dev.priv = d; }
static int devm_i2c_add_adapter(struct device *d, struct i2c_adapter *a) { added = a; return 0; }
static void *devm_kzalloc(struct device *d, size_t n, int f) { return calloc(1, n); }
static u8 regs[0x100]; static void *devm_platform_ioremap_resource(struct platform_device *p, int i) { return regs; }
static struct regmap *syscon_regmap_lookup_by_phandle(struct device_node *n, const char *s) { return no_sys ? ERR_PTR(-ENODEV) : &map; }
static int of_property_read_variable_u32_array(struct device_node *n, const char *s, u32 *v, size_t lo, size_t hi)
{ if (n->n < (int)lo) return -EINVAL; int c = n->n < (int)hi ? n->n : (int)hi; memcpy(v, n->pins, 4 * c); return c; }
static u32 sysreg[0x48]; static int sys_writes;
static int regmap_update_bits(struct regmap *m, u32 r, u32 mask, u32 v) { sysreg[r / 4] = (sysreg[r / 4] & ~mask) | (v & mask); sys_writes++; return 0; }
#define read_poll_timeout(op, val, cond, sleep, timeout, before, args...) ({ long long end = now_us + (timeout); \
	for (;;) { (val) = op(args); if (cond) break; if (now_us > end) { (val) = op(args); break; } now_us += (sleep); } (cond) ? 0 : -ETIMEDOUT; })
static u32 __raw_readl(const void *a); static void __raw_writel(u32 v, void *a);
#include "driver.c"

/* ── simulated controller ── */
enum { ACK, NAK_ADDR, NAK_DATA, SILENT, STUCK } mode;
static u32 r[0x40], wire_cmd; static u8 wire[64]; static int wire_len, cmds, bad, polls; static long long done_at;
static int failed;
#define CHECK(c, name) do { if (!(c)) { failed++; printf("FAIL %s (line %d)\n", name, __LINE__); } else printf("PASS %s\n", name); } while (0)
static bool clock_on(void) { return sysreg[0x18 / 4] & 2; }
static void tick(void)
{
	if (done_at && now_us >= done_at) { done_at = 0; r[1] |= 0x41 | (mode == NAK_ADDR ? 0x20 : mode == NAK_DATA ? 8 : 0); }
}
static u32 __raw_readl(const void *a)
{
	int o = (const u8 *)a - regs; if (o < 0 || o >= 0x100 || o % 4 || !clock_on()) { bad++; return 0; }
	tick(); if (o == 4) polls++; return r[o / 4];
}
static void __raw_writel(u32 v, void *a)
{
	int o = (u8 *)a - regs, i, n; if (o < 0 || o >= 0x100 || o % 4 || !clock_on()) { bad++; return; }
	tick();
	if (o == 4) { r[1] = (r[1] & ~(v & 0x3d) & ~2u) | (v & 2); return; }	/* flags clear when written back, bit 1 is the mask */
	r[o / 4] = v;
	if (o) return;
	cmds++; wire_cmd = v; n = v >> 23 & 0x3f; wire_len = n;
	if (!(r[1] & 0x40) || r[1] & 0x3f) bad++;				/* started while busy, masked or with old flags */
	for (i = 0; i < n; i++) wire[i] = r[4 + i / 4] >> (i % 4 * 8);
	r[1] &= ~0x40u; if (mode != SILENT) done_at = now_us + 1700;
}
static struct device_node node; static struct platform_device pdev;
static void reset(void)
{
	int i; memset(r, 0, sizeof(r)); r[1] = 0x40; mode = ACK; done_at = 0; cmds = bad = polls = sys_writes = 0; added = NULL; no_sys = false;
	for (i = 0; i < 0x48; i++) sysreg[i] = rand() * 2u ^ rand();
	sysreg[6] &= ~2u;
	node = (struct device_node){ { 0x108, 0x1c0, 0x180, 0x10c, 0x78, 0x30 }, 6 }; pdev.dev.of_node = &node;
}
static int probe(void) { return the_driver->probe(&pdev); }
static int xfer(int addr, int flags, int len, u8 *buf) { struct i2c_msg m = { addr, flags, len, buf }; return added->algo->xfer(added, &m, 1); }

int main(int argc, char **argv)
{
	u8 b[65], x[65]; int i, n, ok; long long t; u32 old[0x48]; FILE *f; char line[1024];
	setvbuf(stdout, NULL, _IOLBF, 0);

	reset(); memcpy(old, sysreg, sizeof(old)); n = probe(); old[6] |= 2; old[0x108 / 4] = (old[0x108 / 4] & ~0x1c0u) | 0x180; old[0x10c / 4] = (old[0x10c / 4] & ~0x78u) | 0x30;
	CHECK(!n && added && !bad && !memcmp(old, sysreg, sizeof(old)), "setup changes only the display's pin bits and the clock bit");
	CHECK(!cmds && r[1] == 0x42 && r[3] == 0x3ffc0, "setup sends nothing on the bus, interrupt masked, vendor timing");
	CHECK(added->quirks->max_num_msgs == 1 && added->quirks->max_write_len == 32 && added->quirks->max_read_len == 64 && added->algo->functionality(added) == I2C_FUNC_I2C, "limits are announced to the kernel");

	memcpy(b, "\x81\x83\x88\x98\xa0\xbf", 6); n = xfer(0x72, 0, 6, b);
	CHECK(n == 1 && wire_cmd == 0x03000072 && wire_len == 6 && !memcmp(wire, b, 6) && !bad && r[1] == 0x42, "display enable command");
	for (ok = 1, n = 1; n <= 32; n++) { for (i = 0; i < n; i++) b[i] = rand(); memset(wire, 0, 64); ok &= xfer(0x72, 0, n, b) == 1 && wire_len == n && !memcmp(wire, b, n); }
	CHECK(ok && !bad, "writes of 1 to 32 bytes, one after another");
	for (ok = 1, n = 1; n <= 64; n++) { for (i = 0; i < 16; i++) r[12 + i] = rand(); memset(x, 0xee, 65); ok &= xfer(0x1d, I2C_M_RD, n, x) == 1 && x[n] == 0xee && wire_cmd == (0x1du | (u32)n << 16);
		for (i = 0; i < n; i++) ok &= x[i] == (u8)(r[12 + i / 4] >> (i % 4 * 8)); }
	CHECK(ok && !bad, "reads of 1 to 64 bytes, nothing written past the buffer");

	mode = NAK_ADDR; CHECK(xfer(0x72, 0, 6, b) == -ENXIO && r[1] == 0x42, "no device at the address: ENXIO, flags cleared");
	mode = NAK_DATA; CHECK(xfer(0x72, 0, 6, b) == -EIO && r[1] == 0x42, "device refuses data: EIO, flags cleared");
	mode = ACK; CHECK(xfer(0x72, 0, 6, b) == 1, "works again after errors");
	memset(x, 0xee, 65); mode = NAK_ADDR; xfer(0x1d, I2C_M_RD, 8, x); for (ok = 1, i = 0; i < 65; i++) ok &= x[i] == 0xee;
	CHECK(ok, "failed read leaves the buffer alone");
	mode = SILENT; t = now_us; polls = 0; n = xfer(0x72, 0, 6, b); t = now_us - t;
	CHECK(n == -ETIMEDOUT && t > 400000 && t < 700000 && polls < 6000, "controller never finishes: gives up after half a second");
	i = cmds; t = now_us; n = xfer(0x72, 0, 6, b); t = now_us - t; CHECK(n == -EBUSY && t < 700000 && cmds == i, "controller still busy: gives up, starts nothing");
	r[1] |= 0x41; mode = ACK; bad = 0; CHECK(xfer(0x72, 0, 6, b) == 1 && !bad, "late finish does not disturb the next transfer");
	i = cmds; CHECK(xfer(0x172, 0, 6, b) == -EOPNOTSUPP && xfer(0xf2, 0, 6, b) == -EOPNOTSUPP && xfer(0x72, I2C_M_TEN, 6, b) == -EOPNOTSUPP && cmds == i, "addresses above 7 bits are refused");

	static const struct device_node wrong[] = { { { 0 }, 0 }, { { 0x108, 0x1c0 }, 2 }, { { 0x108, 0x1c0, 0x180, 0x10c }, 4 }, { { 0x104, 0x1c0, 0x200 }, 3 }, { { 0x108, 0, 0 }, 3 },
		{ { 0x10a, 0x1c0, 0x180 }, 3 }, { { 0x3528, 1, 1 }, 3 }, { { 0x108, 0x1c0, 0x180, 0x10, 1, 0 }, 6 } };
	for (ok = 1, i = 0; i < (int)ARRAY_SIZE(wrong); i++) { reset(); node = wrong[i]; memcpy(old, sysreg, sizeof(old)); old[6] |= 2; ok &= probe() == -EINVAL && !added && !memcmp(old, sysreg, sizeof(old)); }
	CHECK(ok, "wrong pin settings: refused before any pin changes");
	reset(); no_sys = true; CHECK(probe() == -ENODEV && !added && !sys_writes && !bad, "no system controller: nothing touched");

	f = argc > 1 ? fopen(argv[1], "r") : NULL; int s = 0, w = 0, rd = 0, sb = 0, wb = 0, rb = 0;
	while (f && fgets(line, sizeof(line), f)) {				/* same input, vendor code against this driver */
		u32 v[24] = { 0 }; char *p = line + 1, hex[200]; unsigned a, c; int k = 0;
		if (line[0] == 'S') {
			while (k < 8 && sscanf(p, "%x%n", &v[k], &n) == 1) { p += n; k++; }
			reset(); sysreg[6] = v[0]; sysreg[0x108 / 4] = v[1]; sysreg[0x10c / 4] = v[2]; probe();
			s++; sb += k != 8 || bad || sysreg[6] != v[4] || sysreg[0x108 / 4] != v[5] || sysreg[0x10c / 4] != v[6] || r[3] != v[7]; continue;
		}
		if (!added || mode != ACK || no_sys) { reset(); probe(); }
		sscanf(p, "%x %d %199s %x%n", &a, &i, hex, &c, &n); p += n; while (k < 16 && sscanf(p, "%x%n", &v[k], &n) == 1) { p += n; k++; }
		for (int j = 0; j < i; j++) { unsigned y; sscanf(hex + 2 * j, "%2x", &y); b[j] = y; }
		if (line[0] == 'W') { memset(r + 4, 0, 32); w++; wb += xfer(a, 0, i, b) != 1 || wire_cmd != c || memcmp(r + 4, v, 32); }
		else { memcpy(r + 12, v, 64); memset(x, 0, 65); rd++; rb += xfer(a, I2C_M_RD, i, x) != 1 || wire_cmd != c || memcmp(x, b, i); }
	}
	if (s + w + rd) { printf("-- against the vendor kernel's own code: %d setups, %d writes, %d reads\n", s, w, rd); CHECK(!sb, "setup ends with the same registers"); CHECK(!wb, "writes use the same command and data words"); CHECK(!rb, "reads use the same command and return the same bytes"); }
	printf(failed ? "%d FAILED\n" : "ALL PASS\n", failed); return !!failed;
}
