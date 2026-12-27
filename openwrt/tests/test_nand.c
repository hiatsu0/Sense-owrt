// SPDX-License-Identifier: GPL-2.0-only
/* Simulated RTL8198C flash controller and chip for the driver's page and bad-block code. See run_nand_test.sh. */
#include <errno.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/stat.h>

/* ── the few kernel things the driver uses ── */
typedef uint8_t u8; typedef uint32_t u32; typedef long long loff_t_; typedef int spinlock_t;
#define loff_t loff_t_
#define __iomem
#define BIT(n) (1U << (n))
#define GFP_KERNEL 0
#define dev_err(d, ...) ((void)(d))
#define dev_dbg(d, ...) ((void)(d))
#define dev_info(d, ...) ((void)(d))
#define udelay(n) ((void)0)
#define cond_resched() ((void)0)
#define jiffies 0UL
#define msecs_to_jiffies(n) (n)
#define time_before(a, b) ((a) < (b))
#define spin_lock_irqsave(l, f) ((void)(l), (void)((f) = 0))
#define spin_unlock_irqrestore(l, f) ((void)(l), (void)(f))
enum { NAND_CMD_NONE = -1, NAND_CMD_READ0 = 0, NAND_CMD_RNDOUT = 5, NAND_CMD_PAGEPROG = 0x10, NAND_CMD_READSTART = 0x30,
       NAND_CMD_READOOB = 0x50, NAND_CMD_ERASE1 = 0x60, NAND_CMD_STATUS = 0x70, NAND_CMD_SEQIN = 0x80, NAND_CMD_READID = 0x90,
       NAND_CMD_ERASE2 = 0xd0, NAND_CMD_RNDOUTSTART = 0xe0, NAND_CMD_PARAM = 0xec, NAND_CMD_RESET = 0xff };
#define NAND_STATUS_FAIL 1
#define NAND_STATUS_READY 0x40
#define NAND_ECC_ENGINE_TYPE_ON_HOST 1
#define NAND_ECC_PLACEMENT_OOB 1
struct device { int x; };
struct nand_controller { int x; };
struct mtd_oob_region { u32 offset, length; };
struct mtd_info { u32 writesize, oobsize, erasesize; };
struct mtd_ooblayout_ops { int (*ecc)(struct mtd_info *, int, struct mtd_oob_region *), (*free)(struct mtd_info *, int, struct mtd_oob_region *); };
struct nand_chip {
	struct mtd_info mtd; void *priv; u8 *oob_poi; int page_shift, badblockpos;
	struct { int engine_type, placement, size, strength, bytes;
		 int (*read_page)(struct nand_chip *, u8 *, int, int), (*read_page_raw)(struct nand_chip *, u8 *, int, int);
		 int (*write_page)(struct nand_chip *, const u8 *, int, int), (*write_page_raw)(struct nand_chip *, const u8 *, int, int);
		 int (*read_oob)(struct nand_chip *, int), (*write_oob)(struct nand_chip *, int); } ecc;
	struct { int (*block_bad)(struct nand_chip *, loff_t), (*block_markbad)(struct nand_chip *, loff_t); } legacy;
};
static struct mtd_info *nand_to_mtd(struct nand_chip *c) { return &c->mtd; }
static void *nand_get_controller_data(struct nand_chip *c) { return c->priv; }
static void mtd_set_ooblayout(struct mtd_info *m, const struct mtd_ooblayout_ops *o) { }
static void *devm_kzalloc(struct device *d, size_t n, int f) { return calloc(1, n); }
static u8 arena[528] __attribute__((aligned(32))); static u8 regs[64];
static unsigned long virt_to_phys(void *p) { return (u8 *)p - arena + 0x1000; }
static void dma_cache_wback_inv(unsigned long a, int n) { }
static u32 __raw_readl(const void *a); static void __raw_writel(u32 v, void *a);
#include "driver.c"

/* ── simulated chip: raw pages in the chip's own order, so the marker is at column "writesize" ── */
static int PG, OOB, PPB, BLOCKS, SECT;
static u8 *flash;				/* made-up chip, or ... */
static const u8 *dump;				/* ... a real one: 4096 data + 128 spare in the controller's order */
static int weak_page = -1, fail_page = -1, writes, ecc_reads;
static int failed;
#define CHECK(c, name) do { if (!(c)) { failed++; printf("FAIL %s (line %d)\n", name, __LINE__); } else printf("PASS %s\n", name); } while (0)

static u8 *raw(int page) { return flash + (long)page * (PG + OOB); }
static u32 r32(int o) { u32 v; memcpy(&v, regs + o, 4); return v; }
static u32 __raw_readl(const void *a)
{
	int o = (const u8 *)a - regs;
	if (o < 0 || o >= 64) return 0;
	return o == NACR ? r32(o) | NACR_READY : r32(o);
}
static void __raw_writel(u32 v, void *a)
{
	int o = (u8 *)a - regs; u32 addr, col, st = 0; int page, i; u8 *d, *t, tag[16];

	if (o < 0 || o >= 64) return;
	memcpy(regs + o, &v, 4);
	if (o != NADCRR || !(v & (NADCRR_DMARE | NADCRR_DMAWE))) return;
	addr = r32(NADFSAR); page = addr / (2 * PG); col = addr % (2 * PG);
	if (page >= PPB * BLOCKS || col % 528 || col / 528 >= SECT) { printf("FAIL bad flash address %#x\n", addr); exit(1); }
	d = arena + r32(NADRSAR) - 0x1000; t = arena + r32(NADTSAR) - 0x1000;
	if (v & NADCRR_DMARE) {
		int s = col / 528;
		const u8 *sd = dump ? dump + (long)page * 4224 + s * 512 : raw(page) + col;
		const u8 *so = dump ? dump + (long)page * 4224 + 4096 + s * 16 : sd + 512;
		memcpy(d, sd, 512);
		if (!(v & NADCRR_TAG_DIS)) memcpy(t, so, 16);
		st = NASR_NDRS;
		if (r32(NACR) & NACR_ECC_EN) { ecc_reads++; if (page == weak_page) { st |= NASR_NRER | 0xf0; memset(d, 0x5a, 512); } }
	} else {
		if (dump) { printf("FAIL write to the dump\n"); exit(1); }
		writes++; st = NASR_NDWS;
		if (page == fail_page) st |= NASR_NWER;
		else {
			memcpy(tag, t, 6);
			for (i = 6; i < 16; i++) tag[i] = d[i * 7] ^ tag[i % 6] ^ i;	/* stands in for the ECC bytes */
			for (i = 0; i < 512; i++) raw(page)[col + i] &= d[i];
			for (i = 0; i < 16; i++) raw(page)[col + 512 + i] &= tag[i];
		}
	}
	memcpy(regs + NASR, &st, 4);
}

/* The bootloader's rtk_block_isbad(), written from its source: read data and spare, undo the swap, look at the swapped spare byte */
static int loader_isbad(int block)
{
	u8 data[8192], oob[256]; int s, page = block * PPB, v;
	for (s = 0; s < SECT; s++) {
		if (dump) { memcpy(data + s * 512, dump + (long)page * 4224 + s * 512, 512); memcpy(oob + s * 16, dump + (long)page * 4224 + 4096 + s * 16, 16); }
		else { memcpy(data + s * 512, raw(page) + s * 528, 512); memcpy(oob + s * 16, raw(page) + s * 528 + 512, 16); }
	}
	v = block >= 2 ? data[512 * SECT - 16 * (SECT - 1)] : oob[16 * SECT - 11];
	return v != 0xff && v != 0xbb;
}

static struct nand_chip chip; static struct rtl8198c_nand nand; static u8 oobbuf[256];
static void setup(int pg, int oob, int ppb, int blocks)
{
	memset(&chip, 0, sizeof(chip)); memset(&nand, 0, sizeof(nand)); memset(regs, 0, sizeof(regs));
	nand.base = regs; nand.dma_buf = arena; nand.dma_buf_phys = virt_to_phys(arena);
	chip.priv = &nand; chip.oob_poi = oobbuf; chip.badblockpos = 0;
	chip.mtd = (struct mtd_info){ 2048, 64, ppb * 2048 }; chip.page_shift = 11;
	if (rtl8198c_nand_attach_chip(&chip)) { printf("FAIL attach\n"); exit(1); }
	/* The driver refuses other geometries on purpose. The page code is generic, so give it the real size here. */
	free(nand.page_buf); free(nand.oob_save); free(nand.oob_raw);
	nand.page_buf = calloc(1, pg); nand.oob_save = calloc(1, oob); nand.oob_raw = calloc(1, oob);
	chip.mtd = (struct mtd_info){ pg, oob, ppb * pg }; chip.page_shift = pg == 4096 ? 12 : 11; nand.page_size = pg; nand.oob_size = oob;
	PG = pg; OOB = oob; PPB = ppb; BLOCKS = blocks; SECT = nand.sectors_per_page = pg / 512; weak_page = fail_page = -1;
}
#define BAD(b) (chip.legacy.block_bad(&chip, (loff_t)(b) * PPB * PG))
#define MARK(b) (chip.legacy.block_markbad(&chip, (loff_t)(b) * PPB * PG))

static void synthetic(int pg, int oob)
{
	int size = 64 * 16 * (pg + oob), i, b, n, ok; u8 buf[4096], back[4096], *copy;
	printf("-- made-up chip, %d + %d byte pages\n", pg, oob);
	flash = malloc(size); copy = malloc(size); memset(flash, 0xff, size); setup(pg, oob, 64, 16);

	for (b = n = 0; b < BLOCKS; b++) n += BAD(b);
	CHECK(n == 0, "empty chip has no bad blocks");
	for (i = 0; i < pg; i++) buf[i] = rand();
	buf[pg - 16 * (SECT - 1)] = 0x00;			/* payload that would look like a bad mark if it were not moved */
	memset(oobbuf, 0xff, 256); chip.ecc.write_page(&chip, buf, 1, 3 * 64); memset(back, 0, pg); chip.ecc.read_page(&chip, back, 1, 3 * 64);
	CHECK(!memcmp(buf, back, pg) && raw(3 * 64)[pg] == 0xff && !BAD(3), "page data reads back, marker byte stays free");
	memset(oobbuf, 0xff, 256); memcpy(oobbuf, "\x19\x85\x20\x03\0\0", 6); chip.ecc.write_oob(&chip, 4 * 64);
	CHECK(raw(4 * 64)[512] == 0x19 && !BAD(4), "JFFS2 clean marker is not a bad block");
	raw(5 * 64)[pg] = 0; raw(6 * 64 + 1)[pg] = 0; raw(7 * 64)[pg] = 0xbb;
	CHECK(BAD(5), "factory mark on the first page"); CHECK(BAD(6), "factory mark on the second page");
	CHECK(!BAD(7), "vendor table block counts as good, as in the bootloader");
	CHECK(chip.legacy.block_bad(&chip, (loff_t)(5 * 64 + 9) * pg + 5), "address in the middle of a bad block");
	weak_page = 5 * 64; ecc_reads = 0; ok = BAD(5); weak_page = 3 * 64; ok &= !BAD(3); weak_page = -1;
	CHECK(ok && !ecc_reads, "marker is judged without ECC, also on a weak page");

	memset(oobbuf, 0xff, 256); chip.ecc.write_page(&chip, buf, 1, 8 * 64); memcpy(copy, flash, size); n = MARK(8);
	CHECK(!n && raw(8 * 64)[pg] == 0 && raw(8 * 64 + 1)[pg] == 0 && BAD(8) && loader_isbad(8), "marking a used block sets the physical marker, bootloader agrees");
	n = 8 * 64 * (pg + oob); i = 2 * (pg + oob);
	CHECK(!memcmp(copy, flash, n) && !memcmp(copy + n + i, flash + n + i, size - n - i), "marking changes nothing outside those two pages");
	fail_page = 9 * 64; n = MARK(9); fail_page = -1; CHECK(n == -EIO && raw(9 * 64 + 1)[pg] == 0 && BAD(9), "first page cannot be written: error returned, second page marked");

	raw(0)[pg] = 0; raw(64)[pg] = 0x24; writes = 0; ok = !BAD(0) && !BAD(1) && MARK(0) == -EPERM && MARK(1) == -EPERM;
	CHECK(ok && !writes, "bootloader blocks 0 and 1: never judged, never written");
	for (b = 0, ok = 1; b < BLOCKS; b++) ok &= !!BAD(b) == (loader_isbad(b) || b == 6 || b == 9);	/* the bootloader checks one page */
	CHECK(ok, "same answer as the bootloader for every block"); free(flash); free(copy);
}

int main(int argc, char **argv)
{
	setvbuf(stdout, NULL, _IOLBF, 0); synthetic(2048, 64); synthetic(4096, 128);
	if (argc > 1) {
		int fd = open(argv[1], O_RDONLY), b, n = 0, l = 0; struct stat st;
		if (fd < 0 || fstat(fd, &st) || st.st_size != 262144L * 4224) { printf("FAIL cannot use %s\n", argv[1]); return 1; }
		dump = mmap(NULL, st.st_size, PROT_READ, MAP_PRIVATE, fd, 0); if (dump == MAP_FAILED) return 1;
		setup(4096, 128, 128, 2048);
		for (b = 0; b < 2048; b++) { n += !!BAD(b); l += loader_isbad(b); }
		printf("-- real chip copy: driver says %d bad blocks, bootloader rule says %d\n", n, l); CHECK(n == 0 && l == 0, "real chip has no bad blocks");
	}
	printf(failed ? "%d FAILED\n" : "ALL PASS\n", failed); return !!failed;
}
