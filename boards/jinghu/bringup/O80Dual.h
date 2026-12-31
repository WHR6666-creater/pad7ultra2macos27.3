/* SPDX-License-Identifier: MIT */
#ifndef O80_DUAL_H
#define O80_DUAL_H
#include <stdint.h>
#include <stddef.h>

#ifdef __cplusplus
extern "C" {
#endif

/* Decimal GB per the 1 TB dual-system policy. A free-space floor, not a
 * partition size and never an instruction to shrink or edit userdata. */
#define O80_HYPEROS_FLOOR UINT64_C(256000000000)
enum {
    O80_GPT_SECTOR = 4096, O80_GPT_ENTRY = 128, O80_GPT_MAX = 512,
    O80_GPT_OK = 1, O80_GPT_INPUT = -1, O80_GPT_MBR = -2, O80_GPT_CRC = -3,
    O80_GPT_MIRROR = -4, O80_GPT_RANGE = -5, O80_GPT_ID = -6, O80_GPT_OVERLAP = -7,
    O80_GPT_ROLE = -8,
    O80_STORAGE_FS = 1, O80_STORAGE_OTA_CLEAR = 2, O80_STORAGE_STOCK_INTACT = 4,
    O80_STORAGE_INDEPENDENT = 8, O80_STORAGE_OWNER_BOUND = 16, O80_STORAGE_PROVED = 31,
    O80_STORAGE_UNKNOWN = 0, O80_STORAGE_LOW = 1, O80_STORAGE_SEPARATE = 2,
    O80_STORAGE_TOO_SMALL = 3, O80_STORAGE_FITS = 4,
    O80_DEFAULT = 0, O80_SELECT_MAC, O80_RETURNED, O80_AFTER_EXIT,
    O80_STOCK = 1, O80_MAC_REQUEST, O80_STOP,
    O80_RESTORE_PROVEN = 1, O80_FIRMWARE_PERMITS = 2, O80_HANDOFF_READY = 4,
    O80_PRODUCTION_26C62 = 8, O80_COMPONENTS_READY = 16, O80_TRUST_CONFIRMED = 32,
    O80_BOOT_REQUIRED = 63
};

typedef struct {
    uint64_t session, total_bytes, occupied_bytes, userdata_bytes, dedicated_bytes;
    uint32_t lun, entries;
} O80StorageLayout;
/* Snapshots contain LBA 0, 1 and the primary array, and the backup array and
 * last header. No partition content, identifiers, offsets or commands returned.
 * The caller matches these to one READ CAPACITY(16) and one LUN. */
int o80_gpt_review(const uint8_t *front, size_t front_size,
                   const uint8_t *rear, size_t rear_size,
                   const uint8_t *capacity, size_t capacity_size,
                   uint64_t session, uint32_t lun, O80StorageLayout *out);

typedef struct {
    uint64_t session, fs_total, fs_free, ota_headroom, mac_required;
    uint32_t lun, proof;
} O80Space;
typedef struct {
    uint64_t session, stock_surplus, shortfall, separate_capacity;
    uint32_t lun, status;
} O80Budget;

int o80_storage_budget(const O80StorageLayout *layout, const O80Space *space, O80Budget *out);
/* No saved preference. A fresh cold boot always starts with O80_DEFAULT.
 * This reducer is advisory. Neither boot services nor disk I/O are called. */
uint32_t o80_boot_choice(uint32_t event, uint32_t proof, uint64_t session,
                         uint32_t lun, const O80Budget *budget);

enum { O80_KEY_MAC = 1, O80_KEY_CONFIRM, O80_KEY_STOCK, O80_KEY_TIMEOUT, O80_KEY_CANCEL };
typedef struct {
    uint64_t session;
    uint32_t lun, armed, finished;
} O80BootMenu;
/* A zero result waits for a separate confirmation. A completed session
 * cannot launch twice. Firmware must give the timeout priority over input. */
uint32_t o80_boot_key(O80BootMenu *menu, uint32_t key, uint32_t proof,
                      uint64_t session, uint32_t lun, const O80Budget *budget);
#ifdef __cplusplus
}
#endif
#endif
