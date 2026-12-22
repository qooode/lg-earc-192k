// SPDX-License-Identifier: GPL-2.0-only
/*
 * earc_avr_flag.c — Optional eARC IEC-60958 NONAUDIO=1 + HBR flag helper for LG webOS
 *
 * NOTE: Not needed for Sonos or auto-sniffing eARC soundbars (those work purely in
 * userland via /proc/lg/hdmi20/portN/edid_file_rw).
 *
 * Purpose:
 *   When an upstream HDMI player sends IEC-61937 compressed audio bursts (TrueHD Atmos,
 *   DTS-HD MA / DTS:X, or DD+ Atmos) inside an unflagged 192 kHz LPCM carrier
 *   (AES0_NONAUDIO = 0), strict eARC AV Receivers and soundbars (Denon, Marantz, Yamaha,
 *   Sony) refuse to sniff unflagged 192 kHz streams unless the eARC transmitter stamps
 *   IEC-60958 Channel Status bit 1 (NONAUDIO = 1) and, for 8-channel 192 kHz HBR streams,
 *   the 768 kHz HBR frame rate nibble (0x9).
 *
 * Safety:
 *   1. Verifies 48-byte instruction fingerprints of all target LG eARC HAL functions
 *      and .data/.bss shadow global offsets before calling or writing anything;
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

#ifdef VA_PRINTK
typedef int (*printk_fn)(const char *, ...);
#define klog ((printk_fn)VA_PRINTK)
#else
extern int printk(const char *, ...);
#define klog printk
#endif
typedef void (*u32_fn)(u32);
typedef void (*u32x2_fn)(u32, u32);
#ifdef TARGET_O20N_ADEC_ES
typedef int (*imc_param_fn)(u32, u32, u32, const void *);
typedef int (*imc_cmd_fn)(u32, u32);
typedef const volatile u32 *(*get_dec_fn)(u32);
typedef u32 (*find_mod_fn)(const void *, u32);

#define AIMC_CMD_START        0x10010000U
#define AIMC_CMD_STOP         0x10020000U
#define HDMI_CMD_SET_MODE     0x4301000cU
#define HDMI_CMD_SET_PCM_CH   0x43020004U
#define ARC_CMD_OUT_FORMAT    (0x60000000U | (TARGET_ARC_FMT_WORDS * 4U))
#define ARC_CMD_ES_OUT        0x60050004U
#define ARC_CMD_CHANNELS      0x60060004U
#define ARC_CMD_BYTE0_MODE    0x60070004U
#endif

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
#ifdef TARGET_O20N_ADEC_ES
static u32 saved_arc_uid;
static u32 saved_hdmi_uid;
static u32 saved_hdmi_port;
static u32 orig_hdmi_ch;
static u32 orig_es_flag;
static u32 orig_arc_fmt[TARGET_ARC_FMT_WORDS];

static int find_active_hdmi_decoder(u32 *out_port, u32 *out_uid, u32 *out_pcm_ch)
{
    for (u32 idx = 0; idx < 8U; idx++) {
        const volatile u32 *dec = ((get_dec_fn)VA_GET_DEC_INFO)(idx);
        if (!dec) {
            continue;
        }
        u32 inp = dec[0x18 / 4];
        if (inp < 5U || inp > 8U) {
            continue;
        }
        const void *dev = *(const void * const volatile *)((const volatile u8 *)dec + 0x21f8);
        if (!dev) {
            continue;
        }
        u32 huid = ((find_mod_fn)VA_FIND_MOD_TYPE)(dev, 1U);
        if (!((huid >= 0x10U && huid <= 0x1fU) || (huid & 0xffff0000U) == 0x02180000U)) {
            continue;
        }
        *out_port = inp - 5U;
        *out_uid = huid;
        if (out_pcm_ch) {
            u32 pch = dec[0x68 / 4];
            *out_pcm_ch = (pch == 2U || pch == 8U) ? pch : 0U;
        }
        return 1;
    }
    return 0;
}
#endif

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
    for (unsigned int c = 0; c < sizeof(prolog_checks) / sizeof(prolog_checks[0]); c++) {
        const volatile u8 *p = (const volatile u8 *)prolog_checks[c].addr;
        for (unsigned int i = 0; i < TARGET_PROLOG_LEN; i++) {
            if (p[i] != prolog_checks[c].bytes[i]) {
                /* Never call hardcoded VA_PRINTK after detecting kernel .text mismatch. */
                return -22; /* -EINVAL */
            }
        }
    }

    if ((channels != 2 && channels != 8) || (rate != 48000 && rate != 192000)) {
        return -22; /* -EINVAL */
    }

#ifdef VA_HAL_ON
    if (*(volatile u8 *)VA_HAL_ON == 0U) {
        return -16; /* -EBUSY: eARC TX is currently off / suspended */
    }
#endif

    orig_nonpcm = *(volatile u32 *)VA_HAL_NONPCM;
    orig_rate   = *(volatile u32 *)VA_HAL_RATE;
    orig_ch     = *(volatile u32 *)VA_HAL_CH;
    orig_acmod  = *(volatile u32 *)VA_HAL_ACMOD;
    orig_mute   = (*(volatile u32 *)VA_HAL_CS2 >> 18) & 1U;

    if (orig_rate != rate) {
        return -16; /* -EBUSY */
    }

#ifdef TARGET_O20N_ADEC_ES
    u32 arc_uid = *(volatile u32 *)VA_ARC_UID;
    if (arc_uid != TARGET_ARC_UID && (arc_uid & 0xffff0000U) != TARGET_ARC_UID_PREFIX) {
        return -19; /* -ENODEV */
    }

    u32 active_hdmi_port = 0;
    u32 active_hdmi_uid = 0;
    u32 active_hdmi_ch = 0;
    if (!find_active_hdmi_decoder(&active_hdmi_port, &active_hdmi_uid, &active_hdmi_ch)) {
        return -16; /* -EBUSY */
    }

    saved_arc_uid = arc_uid;
    saved_hdmi_uid = active_hdmi_uid;
    saved_hdmi_port = active_hdmi_port;
    orig_hdmi_ch = active_hdmi_ch ? active_hdmi_ch : orig_ch;
    orig_es_flag = *(volatile u32 *)VA_ARC_ES_FLAG;
    volatile u32 *arc_fmt_p = (volatile u32 *)VA_ARC_FMT;
    for (int i = 0; i < TARGET_ARC_FMT_WORDS; i++) {
        orig_arc_fmt[i] = arc_fmt_p[i];
    }
    /* Guard against self-poisoning if a prior HAL reset left stale ES cache while nonpcm == 0 */
    if (orig_nonpcm == 0U && (orig_es_flag != 0U || orig_arc_fmt[0] != 0U)) {
        orig_es_flag = 0U;
        orig_arc_fmt[0] = 0U;
        orig_arc_fmt[1] = orig_rate;
        orig_arc_fmt[2] = 2U;
        for (int i = 3; i < TARGET_ARC_FMT_WORDS; i++) {
            orig_arc_fmt[i] = 0U;
        }
    }

    /* Switch DSP0 HDMI_IN from 32-bit PCM (0) to 2:1 16-bit ES packing (4:HBR for 8ch, 6:BYTE0 for 2ch) */
    u32 hdmi_mode_param[3] = { (channels == 8U) ? 4U : 6U, active_hdmi_port, 0U };
    ((imc_cmd_fn)VA_IMC_CMD)(AIMC_CMD_STOP, active_hdmi_uid);
    int hrc = ((imc_param_fn)VA_IMC_PARAM)(HDMI_CMD_SET_MODE, active_hdmi_uid, 12, hdmi_mode_param);
    int s_rc = ((imc_cmd_fn)VA_IMC_CMD)(AIMC_CMD_START, active_hdmi_uid);
    if (hrc != 0 || s_rc != 0) {
        if (hrc == 0) {
            u32 rollback_mode[3] = { 0U, active_hdmi_port, 0U };
            ((imc_param_fn)VA_IMC_PARAM)(HDMI_CMD_SET_MODE, active_hdmi_uid, 12, rollback_mode);
            ((imc_cmd_fn)VA_IMC_CMD)(AIMC_CMD_START, active_hdmi_uid);
        }
        return -16; /* -EBUSY */
    }

    saved = 1;
    ((u32_fn)VA_SET_MUTE)(1);

    /* Configure DSP1 ARC for ES [23:8] framing + valid-bit=1 + IEC-60958 CSD0/CSD1 */
    u32 es_out = 1U;
    u32 b0_mode = 1U;
    u32 arc_ch = channels;
    u32 new_fmt[TARGET_ARC_FMT_WORDS] = { 1U, rate, 2U };
    ((imc_cmd_fn)VA_IMC_CMD)(AIMC_CMD_STOP, arc_uid);
    ((imc_param_fn)VA_IMC_PARAM)(ARC_CMD_ES_OUT, arc_uid, 4, &es_out);
    ((imc_param_fn)VA_IMC_PARAM)(ARC_CMD_BYTE0_MODE, arc_uid, 4, &b0_mode);
    ((imc_param_fn)VA_IMC_PARAM)(ARC_CMD_CHANNELS, arc_uid, 4, &arc_ch);
    ((imc_param_fn)VA_IMC_PARAM)(ARC_CMD_OUT_FORMAT, arc_uid, sizeof(new_fmt), new_fmt);
    *(volatile u32 *)VA_ARC_ES_FLAG = es_out;
    for (int i = 0; i < TARGET_ARC_FMT_WORDS; i++) {
        arc_fmt_p[i] = new_fmt[i];
    }

    ((u32x2_fn)VA_SET_FMT)(1, rate);
    ((u32x2_fn)VA_SET_CHAN)(channels, 2);
    ((u32_fn)VA_SET_MUTE)(orig_mute);
    ((u32_fn)VA_SET_ON)(1);
    ((imc_cmd_fn)VA_IMC_CMD)(AIMC_CMD_START, arc_uid);
    __asm__ volatile("dsb sy" ::: "memory");
#else
    saved = 1;
    ((u32_fn)VA_SET_MUTE)(1);
    ((u32x2_fn)VA_SET_CHAN)(channels, 2);
    ((u32x2_fn)VA_SET_FMT)(1, rate);
    ((u32x2_fn)VA_SET_CHAN)(channels, 2);
    ((u32_fn)VA_SET_MUTE)(orig_mute);
    ((u32_fn)VA_SET_ON)(1);
#endif

    klog("\0016earc_avr_flag: active ch=%u rate=%u CS0=0x%08x CTRL=0x%08x\n",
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

#ifdef TARGET_O20N_ADEC_ES
    u32 cur_rate = *(volatile u32 *)VA_HAL_RATE;
    u32 cur_nonpcm = *(volatile u32 *)VA_HAL_NONPCM;
    u32 cur_ch = *(volatile u32 *)VA_HAL_CH;
    u32 cur_es = *(volatile u32 *)VA_ARC_ES_FLAG;
    volatile u32 *arc_fmt_p = (volatile u32 *)VA_ARC_FMT;

    int same_stream = (cur_rate == rate && cur_ch == channels && (cur_nonpcm == 1U || cur_es == 1U));
    int stale_es_after_drop = (!same_stream && cur_nonpcm == 0U &&
                               (cur_es == 1U || (arc_fmt_p[0] == 1U && arc_fmt_p[1] == rate)));

    if (same_stream || stale_es_after_drop) {
        if (same_stream) {
            ((u32_fn)VA_SET_MUTE)(1);
        }

        u32 cur_port = 0;
        u32 cur_huid = 0;
        u32 cur_hdmi_ch = 0;
        if (find_active_hdmi_decoder(&cur_port, &cur_huid, &cur_hdmi_ch) &&
            cur_port == saved_hdmi_port && cur_huid == saved_hdmi_uid) {
            u32 pcm_ch = same_stream
                ? (orig_hdmi_ch ? orig_hdmi_ch : orig_ch)
                : (cur_hdmi_ch ? cur_hdmi_ch : ((cur_ch == 2U || cur_ch == 8U) ? cur_ch : 2U));
            u32 pcm_mode[3] = { 0U, saved_hdmi_port, 0U };
            ((imc_cmd_fn)VA_IMC_CMD)(AIMC_CMD_STOP, saved_hdmi_uid);
            ((imc_param_fn)VA_IMC_PARAM)(HDMI_CMD_SET_PCM_CH, saved_hdmi_uid, 4, &pcm_ch);
            ((imc_param_fn)VA_IMC_PARAM)(HDMI_CMD_SET_MODE, saved_hdmi_uid, 12, pcm_mode);
            ((imc_cmd_fn)VA_IMC_CMD)(AIMC_CMD_START, saved_hdmi_uid);
        }

        u32 es_out = same_stream ? orig_es_flag : 0U;
        u32 b0_mode = 0U;
        u32 cur_arc_uid = *(volatile u32 *)VA_ARC_UID;
        if (cur_arc_uid == saved_arc_uid) {
            ((imc_cmd_fn)VA_IMC_CMD)(AIMC_CMD_STOP, saved_arc_uid);
            ((imc_param_fn)VA_IMC_PARAM)(ARC_CMD_ES_OUT, saved_arc_uid, 4, &es_out);
            ((imc_param_fn)VA_IMC_PARAM)(ARC_CMD_BYTE0_MODE, saved_arc_uid, 4, &b0_mode);
            if (same_stream) {
                u32 ch = orig_ch;
                ((imc_param_fn)VA_IMC_PARAM)(ARC_CMD_CHANNELS, saved_arc_uid, 4, &ch);
                ((imc_param_fn)VA_IMC_PARAM)(ARC_CMD_OUT_FORMAT, saved_arc_uid, sizeof(orig_arc_fmt), orig_arc_fmt);
                for (int i = 0; i < TARGET_ARC_FMT_WORDS; i++) {
                    arc_fmt_p[i] = orig_arc_fmt[i];
                }
            } else if (arc_fmt_p[0] == 1U && arc_fmt_p[1] == rate) {
                u32 pcm_fmt[TARGET_ARC_FMT_WORDS] = { 0U, cur_rate ? cur_rate : 48000U, 2U };
                ((imc_param_fn)VA_IMC_PARAM)(ARC_CMD_OUT_FORMAT, saved_arc_uid, sizeof(pcm_fmt), pcm_fmt);
                for (int i = 0; i < TARGET_ARC_FMT_WORDS; i++) {
                    arc_fmt_p[i] = pcm_fmt[i];
                }
            }
            *(volatile u32 *)VA_ARC_ES_FLAG = es_out;
        }

        if (same_stream) {
            ((u32x2_fn)VA_SET_FMT)(orig_nonpcm, orig_rate);
            ((u32x2_fn)VA_SET_CHAN)(orig_ch, orig_acmod);
            ((u32_fn)VA_SET_MUTE)(orig_mute);
            ((u32_fn)VA_SET_ON)(1);
        }
        if (cur_arc_uid == saved_arc_uid) {
            ((imc_cmd_fn)VA_IMC_CMD)(AIMC_CMD_START, saved_arc_uid);
        }
        __asm__ volatile("dsb sy" ::: "memory");
    }
#else
    /* Restore baseline only if eARC is still on and webOS has not transitioned to a new stream */
    if (
#ifdef VA_HAL_ON
        *(volatile u8 *)VA_HAL_ON != 0U &&
#endif
        *(volatile u32 *)VA_HAL_RATE == rate &&
        *(volatile u32 *)VA_HAL_NONPCM == 1 &&
        *(volatile u32 *)VA_HAL_CH == channels) {
        ((u32_fn)VA_SET_MUTE)(1);
        ((u32x2_fn)VA_SET_CHAN)(orig_ch, orig_acmod);
        ((u32x2_fn)VA_SET_FMT)(orig_nonpcm, orig_rate);
        ((u32x2_fn)VA_SET_CHAN)(orig_ch, orig_acmod);
        ((u32_fn)VA_SET_MUTE)(orig_mute);
        ((u32_fn)VA_SET_ON)(1);
    }
#endif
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
    __attribute__((section(".gnu.linkonce.this_module"), aligned(128), used)) = {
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

static int param_get_hw_uint(char *buf, const void *kp)
{
    if (!saved) {
        return -16; /* -EBUSY: refuse VA_HAL_* read before prolog verification succeeds */
    }
    return param_get_uint(buf, kp);
}

struct target_param_ops {
    unsigned int flags;
    int (*set)(const char *, const void *);
    int (*get)(char *, const void *);
    void (*free)(void *);
};

static const struct target_param_ops uint_ops = { 0, param_set_uint, param_get_uint, (void *)0 };
static const struct target_param_ops uint_ro_ops = { 0, param_set_readonly, param_get_hw_uint, (void *)0 };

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

#ifdef TARGET_LINUX_6X_ABI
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
#elif defined(TARGET_LINUX_5X_ABI)
/* Required Linux 5.x ELF module note & PLT sections for CONFIG_ARM64_MODULE_PLTS (no PAC/BTI) */
__asm__(
    ".pushsection .note.Linux,\"a\",%note\n"
    ".balign 4\n"
    ".byte 0x06, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00\n"
    ".byte 0x4c, 0x69, 0x6e, 0x75, 0x78, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00\n"
    ".popsection\n"
    ".pushsection .plt,\"ax\",%progbits\n.byte 0\n.popsection\n"
    ".pushsection .init.plt,\"a\",%progbits\n.byte 0\n.popsection\n"
    ".pushsection .text.ftrace_trampoline,\"ax\",%progbits\n.byte 0\n.popsection\n"
);
#endif
