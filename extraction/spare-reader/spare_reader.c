/*
 * RAM-only NAND spare-area reader for the F-Secure SENSE (RTL8198C, MT29F8G08AB).
 *
 * Started from the monitor with "J A43FC000", returns to the monitor. For every page it stores the 128 spare
 * bytes, the ECC status of each 512-byte sector and a checksum of the page data, for later TFTP download.
 *
 * It cannot write flash: the only controller command it ever issues is DMA_READ, and it never touches
 * the raw command, address or data registers. Everything runs uncached. Same sequence as the loader's
 * rtk_read_ecc_page_a().
 */
typedef unsigned int u32;
#define REG(a)      (*(volatile u32 *)(a))
#define NACR        REG(0xB801A004)
#define NADCRR      REG(0xB801A010)
#define NADFSAR     REG(0xB801A018)
#define NADRSAR     REG(0xB801A020)
#define NADTSAR     REG(0xB801A024)
#define NASR        REG(0xB801A028)
#define GIMR        REG(0xB8003000)
#define ECC_ENABLE  0x40000000u
#define DMA_READ    0x1Bu                     /* DESC0 | DMARE | LBC_128, spare transfer on */

#define OUT         0xA4000000u               /* header, then one record per page */
#define PAGE_BUF    0xA43F8000u               /* 4 KiB data scratch */
#define PHYS(a)     ((a) & 0x1FFFFFFFu)
#define HDR_WORDS   16
#define REC_WORDS   40                        /* page, sum, 2 status words, 32 spare words, 4 zero */
#define MAX_PAGES   24576u
#define CHIP_PAGES  262144u
#define CAL_PAGE    0x5400u                   /* first page of the active image, header known */

/* The loader scans uploads line by line into a 256-byte buffer. This is a no-op whose code contains line feeds. */
#define LF          __asm__ volatile(".word 0x24000a0a")

struct params { u32 magic, start, count, gimr, runs; };
extern volatile struct params params;

static int ready(void)
{
	u32 n;
	for (n = 0; n < 2000000u; n++)
		if (NACR & 0x80000000u)
			return 1;
	return 0;
}

static int read_sector(u32 page, u32 shift, u32 sector, u32 data, u32 spare)
{
	if (!ready())
		return 0;
	NASR = 0xF;                               /* clear old status, as the loader does */
	NADRSAR = PHYS(data);
	NADTSAR = PHYS(spare);
	NADFSAR = (page << shift) + sector * 528;
	NADCRR = DMA_READ;
	LF;
	return ready();
}

static u32 calibrate(void)
{
	volatile u32 *d = (volatile u32 *)PAGE_BUF;
	u32 shift;
	for (shift = 13; shift >= 12; shift--) {
		d[0] = d[1] = 0;
		if (read_sector(CAL_PAGE, shift, 0, PAGE_BUF, PAGE_BUF + 4096) && d[0] == 0x63733663u && d[1] == 0x80500000u)
			return shift;
		LF;
	}
	return 0;
}

void __attribute__((section(".text.main"))) reader_main(void)
{
	volatile u32 *h = (volatile u32 *)OUT, *r = h + HDR_WORDS, *d = (volatile u32 *)PAGE_BUF;
	u32 i, s, sum, st, shift = 0, result = 0, done = 0, nacr = NACR, start = params.start, count = params.count, status;

	for (i = 0; i < HDR_WORDS; i++)
		h[i] = 0;
	LF;
	if (params.magic != 0x534F4F42u || count == 0 || count > MAX_PAGES || start >= CHIP_PAGES || count > CHIP_PAGES - start)
		result = 1;
	else {
		NACR = nacr | ECC_ENABLE;
		shift = calibrate();
		if (!shift)
			result = 2;
	}
	LF;
	while (!result && done < count) {
		r[0] = start + done;
		r[2] = r[3] = 0;
		for (s = 0; s < 8; s++) {
			if (!read_sector(start + done, shift, s, PAGE_BUF + s * 512, (u32)r + 16 + s * 16)) {
				result = 3;
				break;
			}
			st = NASR & 0xFF;
			r[2 + (s >> 2)] |= st << (24 - 8 * (s & 3));
			LF;
		}
		if (result)
			break;
		for (sum = 0, i = 0; i < 1024; i++)
			sum = ((sum << 1) | (sum >> 31)) + d[i];
		LF;
		r[1] = sum;
		r[36] = r[37] = r[38] = r[39] = 0;
		r += REC_WORDS;
		done++;
	}
	LF;
	if (ready())                              /* leave a hung controller alone */
		NACR = nacr;
	h[1] = 1;                                 /* format version */
	h[2] = start;
	h[3] = done;
	h[4] = shift;
	h[5] = result;                            /* 0 ok, 1 bad parameters, 2 known header not found, 3 timeout */
	h[6] = params.runs;
	h[7] = nacr;
	LF;
	if (!result) {                            /* a second start continues with the next pages */
		params.start = start + done;
		if (count > CHIP_PAGES - start - done)
			params.count = CHIP_PAGES - start - done;
	}
	params.runs++;
	h[8] = 0x600DF00Du;
	h[0] = 0x534F4F42u;                       /* "SOOB", written last */
	LF;
	GIMR = params.gimr;                       /* "J" masked all interrupts, TFTP needs them back */
	__asm__ volatile("mfc0 %0,$12\n\tori %0,%0,1\n\tmtc0 %0,$12\n\tehb" : "=r"(status));
}
