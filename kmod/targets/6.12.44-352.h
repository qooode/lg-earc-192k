/* SPDX-License-Identifier: GPL-2.0-only */
/*
 * Target profile: LG webOS O24 (OLED G4 / C4) — Linux 6.12.44-352 (aarch64)
 *
 * Extracted from /proc/kallsyms + /boot/Image.lz4-6.12.44-352 + stock .ko ABI.
 * 16-byte function prolog fingerprints prevent execution if firmware differs.
 */
#ifndef EARC_AVR_TARGET_H
#define EARC_AVR_TARGET_H

#define TARGET_KERNEL_RELEASE "6.12.44-352"
#define TARGET_VERMAGIC       "6.12.44 SMP preempt mod_unload aarch64"

/* struct module layout from stock LG 6.12.44-352 .ko (.gnu.linkonce.this_module) */
#define TARGET_MODULE_SIZE    0x4c0
#define TARGET_MODULE_INIT    0x138
#define TARGET_MODULE_EXIT    0x480

/* Kernel & LG Audio HAL eARC entry points */
#define VA_PRINTK             0xffffffc08013ef54UL /* _printk */
#define VA_SET_ON             0xffffffc081059948UL /* audio_hal_earc_set_on */
#define VA_SET_FMT            0xffffffc081059d94UL /* audio_hal_earc_set_output_format */
#define VA_SET_MUTE           0xffffffc08105a0b8UL /* audio_hal_earc_set_mute */
#define VA_SET_CHAN           0xffffffc08105a234UL /* audio_hal_earc_set_channel */

/* LG Audio HAL eARC runtime shadow state words */
#define VA_HAL_CS0            0xffffffc082a866c8UL /* IEC-60958 Channel Status word 0 */
#define VA_HAL_CS2            0xffffffc082a866d0UL /* IEC-60958 CS2 (bit 18 = mute) */
#define VA_HAL_NONPCM         0xffffffc082a866d4UL /* 0 = LPCM, 1 = IEC-61937 non-PCM */
#define VA_HAL_CH             0xffffffc0827b0d28UL /* Active channel count (2 or 8) */
#define VA_HAL_CTRL           0xffffffc0827b0d34UL /* eARC TX layout/HBR control word */
#define VA_HAL_RATE           0xffffffc0827b0d88UL /* Active eARC sample rate (Hz) */
#define VA_HAL_ACMOD          0xffffffc0827b0d8cUL /* Active channel allocation mode */

/* First 16 instruction bytes of each target HAL function (PACIASP + frame setup) */
#define TARGET_PROLOG_CHECKS \
    { VA_SET_ON,   { 0x3f, 0x23, 0x03, 0xd5, 0xfd, 0x7b, 0xbd, 0xa9, 0xfd, 0x03, 0x00, 0x91, 0xf3, 0x53, 0x01, 0xa9 } }, \
    { VA_SET_FMT,  { 0x3f, 0x23, 0x03, 0xd5, 0xfd, 0x7b, 0xbd, 0xa9, 0x68, 0xd1, 0x00, 0xb0, 0xfd, 0x03, 0x00, 0x91 } }, \
    { VA_SET_MUTE, { 0x3f, 0x23, 0x03, 0xd5, 0xfd, 0x7b, 0xbd, 0xa9, 0x61, 0xd1, 0x00, 0x90, 0xfd, 0x03, 0x00, 0x91 } }, \
    { VA_SET_CHAN, { 0x3f, 0x23, 0x03, 0xd5, 0xfd, 0x7b, 0xbc, 0xa9, 0x6a, 0xd1, 0x00, 0x90, 0xfd, 0x03, 0x00, 0x91 } }

#endif /* EARC_AVR_TARGET_H */
