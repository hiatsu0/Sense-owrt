/* SENSE front panel. Build the complete request before opening any device. */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <linux/i2c.h>
#include <linux/i2c-dev.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <unistd.h>

enum { PANEL_ADDR = 0x72, UPPER = 0, LOWER = 0x10, FULL = 0x20 };
struct packet {
    uint8_t bytes[17];
    unsigned len;
};

static const uint8_t digits[] = {
    0x3f, 0x06, 0x5b, 0x4f, 0x66, 0x6d, 0x7d, 0x07, 0x7f, 0x6f
};

/* Bits 0..6 are a..g. Keep stock glyphs case sensitive. */
static int glyph(char c)
{
    if (c >= '0' && c <= '9')
        return digits[c - '0'];
    switch (c) {
    case ' ': return 0;
    case '-': return 0x40;
    case '_': return 0x08;
    case 'A': return 0x77;
    case 'B': case 'b': return 0x7c;
    case 'C': return 0x39;
    case 'D': case 'd': return 0x5e;
    case 'E': return 0x79;
    case 'F': return 0x71;
    case 'H': return 0x76;
    case 'I': case '{': return 0x30;
    case 'L': return 0x38;
    case 'P': case 'p': return 0x73;
    case 'S': return 0x6d;
    case 'T': return 0x07;
    case 'Y': return 0x6e;
    case 'n': return 0x37;
    case 'o': return 0x5c;
    case 'r': return 0x50;
    case 'u': case 'U': return 0x3e;
    case '}': return 0x06;
    case 't': return 0x78;
    case 'c': return 0x58;
    case 'h': return 0x74;
    default: return -1;
    }
}

static int decimal(const char *s, unsigned limit)
{
    unsigned v = 0;
    if (!*s) return -1;
    while (*s) {
        if (*s < '0' || *s > '9') return -1;
        v = 10 * v + (unsigned)(*s++ - '0');
        if (v > limit) return -1;
    }
    return (int)v;
}

static bool label(uint8_t masks[4], const char *s)
{
    for (unsigned i = 0; *s; ++i) {
        int g = glyph(*s++);
        if (i >= 4 || g < 0) return false;
        masks[i] = (uint8_t)g;
    }
    return true;
}

/* Transpose four digit masks into seven segment planes and a symbol byte. */
static void planes(uint8_t *dest, const uint8_t *masks, unsigned shift,
                   uint8_t symbol)
{
    for (unsigned seg = 0; seg < 7; seg++) {
        unsigned lit = 0;
        for (unsigned i = 0; i < 4; i++)
            if (masks[i] & (1u << seg)) lit |= 1u << (shift + i);
        dest[seg] = (uint8_t)lit;
    }
    dest[7] = symbol;
}

static bool clock_digits(uint8_t *out, const char *s)
{
    if (strlen(s) != 5 || s[2] != ':') return false;
    char hours[] = {s[0], s[1], 0};
    int h = decimal(hours, 23), m = decimal(s + 3, 59);
    if (h < 0 || m < 0) return false;
    out[0] = h < 10 ? 0 : digits[h / 10];
    out[1] = digits[h % 10];
    out[2] = digits[m / 10];
    out[3] = digits[m % 10];
    return true;
}

static bool count_digits(uint8_t *out, const char *s)
{
    int n = decimal(s, 999);
    if (n < 0) return false;
    if (n >= 100) *out++ = digits[n / 100];
    *out++ = digits[n / 10 % 10];
    *out = digits[n % 10];
    return true;
}

static bool raw_digits(uint8_t *out, const char *s)
{
    const char *hex = "0123456789abcdefABCDEF";
    if (strlen(s) != 16) return false;
    for (unsigned i = 0; i < 16; i++) {
        const char *p = strchr(hex, s[i]);
        if (!p) return false;
        unsigned v = (unsigned)(p - hex);
        if (v >= 16) v -= 6;
        if (!(i & 1) && v >= 8) return false;
        out[i / 2] = (uint8_t)(16 * out[i / 2] + v);
    }
    return true;
}

static bool render(struct packet *p, int argc, char **args)
{
    uint8_t masks[8] = {0}, top = 0, bottom = 0;
    int which = FULL;
    const char *cmd = args[0];
    if (argc == 1 && !strcmp(cmd, "clear")) {
        /* Full zero frame. */
    } else if (argc == 3 && !strcmp(cmd, "text")) {
        if (!label(masks, args[1]) || !label(masks + 4, args[2])) return false;
    } else if (argc == 2 && !strcmp(cmd, "upper")) {
        which = UPPER;
        if (!label(masks, args[1])) return false;
    } else if (argc == 2 && !strcmp(cmd, "lower")) {
        which = LOWER;
        if (!label(masks + 4, args[1])) return false;
    } else if (argc == 2 && !strcmp(cmd, "raw")) {
        if (!raw_digits(masks, args[1])) return false;
    } else if (argc == 2 && !strcmp(cmd, "boot")) {
        int step = decimal(args[1], 4);
        if (step < 1) return false;
        which = LOWER;
        memset(masks + 4, 0x40, (size_t)step);
    } else if (argc == 2 && !strcmp(cmd, "number")) {
        which = LOWER;
        if (!count_digits(masks + 4, args[1])) return false;
    } else if ((argc == 2 || argc == 3) && !strcmp(cmd, "clock")) {
        if (!clock_digits(masks, args[1])) return false;
        top = 0xc0;
        if (argc == 2) which = UPPER;
        else if (!count_digits(masks + 4, args[2])) return false;
    } else if (argc == 2 && (!strcmp(cmd, "temp") || !strcmp(cmd, "temp4"))) {
        bool minus = args[1][0] == '-';
        int t = decimal(args[1] + minus, minus ? 9 : 99);
        if (t < 0 || (minus && t == 0)) return false;
        which = LOWER;
        masks[4] = minus ? 0x40 : digits[t / 10];
        masks[5] = digits[t % 10];
        if (!strcmp(cmd, "temp4")) {
            masks[6] = 0x63; /* a, b, f, g form a small upper square */
            masks[7] = 0x39; /* C */
        } else {
            masks[6] = 0x39;
            bottom = 0x04; /* Stock iwled auxiliary bit, wiring unknown. */
        }
    } else {
        return false;
    }

    p->len = which == FULL ? 17 : 9;
    p->bytes[0] = which == LOWER ? LOWER : UPPER;
    if (which != LOWER) planes(p->bytes + 1, masks, 4, top);
    if (which != UPPER) planes(p->bytes + (which == FULL ? 9 : 1),
                               masks + 4, 0, bottom);
    return true;
}

static void preview(const struct packet *p)
{
    for (unsigned i = 0; i < p->len; i++)
        printf("%s%02x", i ? " " : "", (unsigned)p->bytes[i]);
    putchar('\n');
}

static int send_packets(int fd, struct packet *packets, unsigned count)
{
    unsigned long caps;
    if (ioctl(fd, I2C_FUNCS, &caps) < 0) return -1;
    if (!(caps & I2C_FUNC_I2C)) {
        errno = EOPNOTSUPP;
        return -1;
    }
    /* Respect kernel ownership. I2C_RDWR alone would bypass this check. */
    if (ioctl(fd, I2C_SLAVE, (unsigned long)PANEL_ADDR) < 0) return -1;
    for (unsigned i = 0; i < count; i++) {
        struct i2c_msg msg = {.addr = PANEL_ADDR, .flags = 0,
            .len = (__u16)packets[i].len, .buf = packets[i].bytes};
        struct i2c_rdwr_ioctl_data xfer = {.msgs = &msg, .nmsgs = 1};
        int rc = ioctl(fd, I2C_RDWR, &xfer);
        if (rc != 1) {
            if (rc >= 0) errno = EIO;
            return -1;
        }
    }
    return 0;
}

static int usage(FILE *f)
{
    fputs("sense-display [--device /dev/i2c-N] [--init] [--brightness 0..15] [command]\n"
          "  clear | off | boot 1..4 | text TOP BOTTOM | upper TEXT | lower TEXT\n"
          "  clock HH:MM [0..999] | number 0..999 | temp4 -9..99 | temp -9..99 | raw HEX16\n"
          "temp4 uses four glyphs for degrees Celsius. temp reproduces stock iwled.\n"
          "No device means preview only. Each output line is one write to 0x72.\n"
          "Labels have up to 4 glyphs. Raw takes 8 seven-bit masks, top first.\n", f);
    return f == stdout ? 0 : 2;
}

int main(int argc, char **argv)
{
    struct packet packets[4] = {0};
    const char *dev = NULL;
    int dim = -1;
    unsigned n = 0;
    bool init = false;
    int i = 1;
    if (argc == 2 && !strcmp(argv[1], "--help")) return usage(stdout);
    while (i < argc && !strncmp(argv[i], "--", 2)) {
        const char *opt = argv[i++];
        if (!strcmp(opt, "--init") && !init) {
            init = true;
        } else if (!strcmp(opt, "--brightness") && dim < 0 && i < argc) {
            dim = decimal(argv[i++], 15);
            if (dim < 0) return usage(stderr);
        } else if (!strcmp(opt, "--device") && !dev && i < argc) {
            dev = argv[i++];
            if (strncmp(dev, "/dev/i2c-", 9) || !dev[9] ||
                dev[9 + strspn(dev + 9, "0123456789")]) return usage(stderr);
        } else return usage(stderr);
    }

    if (init) {
        packets[n++] = (struct packet){{0x81,0x83,0x88,0x98,0xa0,0xbf}, 6};
        packets[n++] = (struct packet){{0}, 17};
    }
    if (dim >= 0)
        packets[n++] = (struct packet){{(uint8_t)(0xb0 | dim)}, 1};
    if (i < argc) {
        if (!strcmp(argv[i], "off")) {
            if (n || i + 1 != argc) return usage(stderr);
            packets[n++] = (struct packet){{0x80,0x82,0x88,0x98,0xa0,0xbf}, 6};
        } else {
            if (!render(&packets[n], argc - i, argv + i)) return usage(stderr);
            n++;
        }
    }
    if (!n) return usage(stderr);
    if (!dev) {
        for (unsigned j = 0; j < n; j++) preview(&packets[j]);
        return 0;
    }
    int fd = open(dev, O_RDWR | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0 || send_packets(fd, packets, n) < 0) {
        perror(dev);
        if (fd >= 0) close(fd);
        return 1;
    }
    if (close(fd) < 0) {
        perror(dev);
        return 1;
    }
    return 0;
}
