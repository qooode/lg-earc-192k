// SPDX-License-Identifier: GPL-2.0-only
/*
 * earc_avr_flag.c — Optional eARC IEC-60958 NONAUDIO=1 + HBR flag helper for LG webOS
 *
 * NOTE: Not needed for Sonos or auto-sniffing eARC soundbars (those work purely in
 * userland via /proc/lg/hdmi20/portN/edid_file_rw).
 *
 * Purpose:
 *   When an upstream HDMI player sends IEC-61937 compressed audio bursts (TrueHD Atmos
 *   or DTS-HD MA / DTS:X) inside an unflagged 192 kHz LPCM carrier (AES0_NONAUDIO = 0),
 *   strict eARC AV Receivers (Denon, Marantz, Yamaha) refuse to sniff 8ch 192 kHz streams
 *   unless the eARC transmitter stamps IEC-60958 Channel Status bit 1 (NONAUDIO = 1) and,
 *   for 8-channel 192 kHz HBR streams, the 768 kHz HBR frame rate nibble (0x9).
 *
 * Safety:
 *   1. Verifies 48-byte instruction fingerprints of all four LG eARC HAL functions
 *      (including .bss page-relative add/ldr/str offsets) before calling anything;
 *      aborts with -EINVAL (-22) if kernel text differs by 1 byte.
 *   2. Refuses to load (-EBUSY / -16) unless the active eARC link is already running at
 *      the requested sample rate.
 *   3. Exposes read-only sysfs parameters (hw_nonpcm, hw_rate) so userland can detect
 *      mid-session LG HAL resets in < 0.05 ms without extra kernel symbol imports.
 *   4. Saves original HAL state and restores it cleanly on rmmod unless webOS has already
 *      switched the eARC transmitter to another stream.
 */

#ifndef TARGET_HEADER
#error "Define TARGET_HEADER (e.g. -DTARGET_HEADER=\"targets/6.12.44-352.h\")"
#endif
#include TARGET_HEADER

typedef unsigned char u8;
typedef unsigned int u32;
typedef unsigned long u64;

typedef int (*printk_fn)(const char *, ...);
typedef void (*u32_fn)(u32);
typedef void (*u32x2_fn)(u32, u32);

extern int param_set_uint(const char *val, const void *kp);
extern int param_get_uint(char *buf, const void *kp);

static u32 channels = 8;
static u32 rate = 192000;

static int saved = 0;
static u32 orig_nonpcm;
static u32 orig_rate;
static u32 orig_ch;
static u32 orig_acmod;
static u32 orig_mute;

#ifndef TARGET_PROLOG_LEN
#define TARGET_PROLOG_LEN 48
#endif
_Static_assert(TARGET_PROLOG_LEN == 48, "48-byte prolog fingerprint required");

static const struct {
    u64 addr;
    u8 bytes[TARGET_PROLOG_LEN];
} prolog_checks[] = {
    TARGET_PROLOG_CHECKS
};

int init_module(void)
{
    printk_fn pr = (printk_fn)VA_PRINTK;

    for (unsigned int c = 0; c < sizeof(prolog_checks) / sizeof(prolog_checks[0]); c++) {
        const volatile u8 *p = (const volatile u8 *)prolog_checks[c].addr;
        for (unsigned int i = 0; i < TARGET_PROLOG_LEN; i++) {
            if (p[i] != prolog_checks[c].bytes[i]) {
                pr("\0013earc_avr_flag: fingerprint mismatch idx=%u byte=%u\n", c, i);
                return -22; /* -EINVAL */
            }
        }
    }

    if ((channels != 2 && channels != 8) || (rate != 48000 && rate != 192000)) {
        return -22; /* -EINVAL */
    }

    orig_nonpcm = *(volatile u32 *)VA_HAL_NONPCM;
    orig_rate   = *(volatile u32 *)VA_HAL_RATE;
    orig_ch     = *(volatile u32 *)VA_HAL_CH;
    orig_acmod  = *(volatile u32 *)VA_HAL_ACMOD;
    orig_mute   = (*(volatile u32 *)VA_HAL_CS2 >> 18) & 1U;

    if (orig_rate != rate) {
        return -16; /* -EBUSY */
    }

    saved = 1;
    ((u32_fn)VA_SET_MUTE)(1);
    ((u32x2_fn)VA_SET_CHAN)(channels, 2);
    ((u32x2_fn)VA_SET_FMT)(1, rate);
    ((u32x2_fn)VA_SET_CHAN)(channels, 2);
    ((u32_fn)VA_SET_MUTE)(orig_mute);
    ((u32_fn)VA_SET_ON)(1);

    pr("\0016earc_avr_flag: active ch=%u rate=%u CS0=0x%08x CTRL=0x%08x\n",
       *(volatile u32 *)VA_HAL_CH,
       *(volatile u32 *)VA_HAL_RATE,
       *(volatile u32 *)VA_HAL_CS0,
       *(volatile u32 *)VA_HAL_CTRL);
    return 0;
}

void cleanup_module(void)
{
    if (!saved) {
        return;
    }

    /* Restore baseline only if webOS has not already transitioned eARC to a new stream */
    if (*(volatile u32 *)VA_HAL_RATE == rate && *(volatile u32 *)VA_HAL_NONPCM == 1) {
        ((u32_fn)VA_SET_MUTE)(1);
        ((u32x2_fn)VA_SET_CHAN)(orig_ch, orig_acmod);
        ((u32x2_fn)VA_SET_FMT)(orig_nonpcm, orig_rate);
        ((u32x2_fn)VA_SET_CHAN)(orig_ch, orig_acmod);
        ((u32_fn)VA_SET_MUTE)(orig_mute);
        ((u32_fn)VA_SET_ON)(1);
    }
}

/* Freestanding ABI-matched struct module for target LG kernel */
struct target_module {
    u8 prefix[24];
    char name[56];
    u8 before_init[TARGET_MODULE_INIT - 80];
    int (*initialise)(void);
    u8 before_exit[TARGET_MODULE_EXIT - (TARGET_MODULE_INIT + 8)];
    void (*finish)(void);
    u8 suffix[TARGET_MODULE_SIZE - (TARGET_MODULE_EXIT + 8)];
};

_Static_assert(sizeof(struct target_module) == TARGET_MODULE_SIZE, "struct module size mismatch");
_Static_assert(__builtin_offsetof(struct target_module, initialise) == TARGET_MODULE_INIT, "init offset mismatch");
_Static_assert(__builtin_offsetof(struct target_module, finish) == TARGET_MODULE_EXIT, "exit offset mismatch");

struct target_module __this_module
    __attribute__((section(".gnu.linkonce.this_module"), aligned(64), used)) = {
    .name = "earc_avr_flag",
    .initialise = init_module,
    .finish = cleanup_module,
};

static int param_set_readonly(const char *val, const void *kp)
{
    (void)val;
    (void)kp;
    return -22; /* -EINVAL: reject load-time insmod hw_nonpcm=... / hw_rate=... */
}

struct target_param_ops {
    unsigned int flags;
    int (*set)(const char *, const void *);
    int (*get)(char *, const void *);
    void (*free)(void *);
};

static const struct target_param_ops uint_ops = { 0, param_set_uint, param_get_uint, (void *)0 };
static const struct target_param_ops uint_ro_ops = { 0, param_set_readonly, param_get_uint, (void *)0 };

struct target_param {
    const char *name;
    struct target_module *mod;
    const void *ops;
    unsigned short perm;
    signed char level;
    unsigned char flags;
    void *arg;
};
_Static_assert(sizeof(struct target_param) == 40, "kernel_param size mismatch");

static const struct target_param params[]
    __attribute__((section("__param"), aligned(8), used)) = {
    { "channels",  &__this_module, &uint_ops,    0400, -1, 0, &channels },
    { "rate",      &__this_module, &uint_ops,    0400, -1, 0, &rate },
    { "hw_nonpcm", &__this_module, &uint_ro_ops, 0400, -1, 0, (void *)VA_HAL_NONPCM },
    { "hw_rate",   &__this_module, &uint_ro_ops, 0400, -1, 0, (void *)VA_HAL_RATE },
};

static const char mod_desc[] __attribute__((section(".modinfo"), used)) =
    "description=eARC AVR bitstream flag helper";
static const char mod_license[] __attribute__((section(".modinfo"), used)) =
    "license=GPL";
static const char mod_depends[] __attribute__((section(".modinfo"), used)) =
    "depends=";
static const char mod_name[] __attribute__((section(".modinfo"), used)) =
    "name=earc_avr_flag";
static const char mod_vermagic[] __attribute__((section(".modinfo"), used)) =
    "vermagic=" TARGET_VERMAGIC;

/* Required Linux 6.x ELF module note & PLT sections for CONFIG_ARM64_MODULE_PLTS */
__asm__(
    ".pushsection .note.Linux,\"a\",%note\n"
    ".balign 4\n"
    ".byte 0x06, 0x00, 0x00, 0x00, 0x04, 0x00, 0x00, 0x00, 0x01, 0x01, 0x00, 0x00\n"
    ".byte 0x4c, 0x69, 0x6e, 0x75, 0x78, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00\n"
    ".byte 0x06, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00\n"
    ".byte 0x4c, 0x69, 0x6e, 0x75, 0x78, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00\n"
    ".popsection\n"
    ".pushsection .plt,\"ax\",%progbits\n.byte 0\n.popsection\n"
    ".pushsection .init.plt,\"a\",%progbits\n.byte 0\n.popsection\n"
    ".pushsection .text.ftrace_trampoline,\"ax\",%progbits\n.byte 0\n.popsection\n"
);
