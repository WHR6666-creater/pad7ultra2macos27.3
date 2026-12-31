/* SPDX-License-Identifier: MIT
 * Console-only application for the isolated QEMU test. No persistent state,
 * storage changes or slot access. Transfer exists only in the QEMU build. */
#ifndef O80_VIRT_TEST
#error "This test requires the isolated virtual firmware runner"
#endif
#include <Uefi.h>
#include "O80Dual.h"

void *memset(void *d, int value, size_t n)
{
    uint8_t *p = d;
    for (size_t i = 0; i < n; ++i) p[i] = (uint8_t)value;
    return d;
}

void *memcpy(void *d, const void *s, size_t n)
{
    uint8_t *p = d;
    const uint8_t *q = s;
    for (size_t i = 0; i < n; ++i) p[i] = q[i];
    return d;
}

static UINT32 select_test(EFI_SYSTEM_TABLE *st, const O80Budget *budget)
{
    EFI_BOOT_SERVICES *bs = st->BootServices;
    if (!st->ConIn || !st->ConIn->WaitForKey) return O80_STOCK;
    EFI_EVENT events[2];
    events[1] = st->ConIn->WaitForKey;
    if (EFI_ERROR(bs->CreateEvent(EVT_TIMER, TPL_APPLICATION, NULL, NULL, &events[0])))
        return O80_STOCK;
    UINT32 answer = O80_STOCK;
    O80BootMenu menu = {7, 2, 0, 0};
    if (!EFI_ERROR(bs->SetTimer(events[0], TimerRelative, 50000000u))) {
        st->ConOut->OutputString(st->ConOut, L"O80 CHOOSE  HyperOS [default]   macOS [M + Enter]\r\n");
        for (;;) {
            UINTN index = 0;
            if (EFI_ERROR(bs->WaitForEvent(2, events, &index))) break;
            UINT32 event = O80_KEY_TIMEOUT;
            if (index == 1u) {
                EFI_INPUT_KEY input;
                if (EFI_ERROR(st->ConIn->ReadKeyStroke(st->ConIn, &input))) break;
                CHAR16 c = input.UnicodeChar;
                event = c == L'm' || c == L'M' ? O80_KEY_MAC :
                        c == L'\r' ? O80_KEY_CONFIRM : O80_KEY_CANCEL;
            }
            answer = o80_boot_key(&menu, event, O80_BOOT_REQUIRED, 7, 2, budget);
            if (answer) break;
            st->ConOut->OutputString(st->ConOut, L"O80 CONFIRM macOS test\r\n");
        }
    }
    bs->CloseEvent(events[0]);
    return answer;
}

EFI_STATUS EFIAPI EfiMain(EFI_HANDLE image, EFI_SYSTEM_TABLE *st)
{
    if (!image || !st || !st->ConOut || !st->BootServices) return EFI_INVALID_PARAMETER;
    EFI_SIMPLE_TEXT_OUTPUT_PROTOCOL *con = st->ConOut;
    con->OutputString(con, L"O80 test only: 256 GB free for HyperOS\r\n");
    UINTN bytes = 0, key = 0, stride = 0;
    UINT32 version = 0;
    if (st->BootServices->GetMemoryMap(&bytes, NULL, &key, &stride, &version) != EFI_BUFFER_TOO_SMALL ||
        !bytes || stride < sizeof(EFI_MEMORY_DESCRIPTOR) || version != EFI_MEMORY_DESCRIPTOR_VERSION)
        return EFI_UNSUPPORTED;
    O80StorageLayout layout = {7, UINT64_C(896) << 30, UINT64_C(860) << 30,
                       UINT64_C(384) << 30, UINT64_C(448) << 30, 2, 5};
    O80Space allocation = {7, UINT64_C(380000000000), UINT64_C(272000000000),
                           UINT64_C(16000000000), UINT64_C(400000000000), 2, O80_STORAGE_PROVED};
    O80Budget b;
    if (!o80_storage_budget(&layout, &allocation, &b) || b.status != O80_STORAGE_FITS ||
        o80_boot_choice(O80_DEFAULT, O80_BOOT_REQUIRED, 7, 2, &b) != O80_STOCK)
        return EFI_ABORTED;
    con->OutputString(con, L"O80 DEFAULT HyperOS\r\n");
    for (UINT32 i = 0; i < 64; ++i) {
        UINT32 choice = o80_boot_choice(O80_SELECT_MAC, i, 7, 2, &b);
        if (choice != (i == 63u ? O80_MAC_REQUEST : O80_STOCK)) return EFI_ABORTED;
    }
    con->OutputString(con, L"O80 MANUAL macOS 26C62 simulated request only\r\n");
    if (o80_boot_choice(O80_RETURNED, O80_BOOT_REQUIRED, 7, 2, &b) != O80_STOCK ||
        o80_boot_choice(O80_AFTER_EXIT, O80_BOOT_REQUIRED, 7, 2, &b) != O80_STOP)
        return EFI_ABORTED;
    --allocation.fs_free;
    if (!o80_storage_budget(&layout, &allocation, &b) || b.status != O80_STORAGE_LOW ||
        b.shortfall != 1 || o80_boot_choice(O80_SELECT_MAC, O80_BOOT_REQUIRED, 7, 2, &b) != O80_STOCK)
        return EFI_ABORTED;
    con->OutputString(con, L"O80 FALLBACK HyperOS\r\n");
    con->OutputString(con, L"O80 POLICY OK\r\n");
    ++allocation.fs_free;
    if (!o80_storage_budget(&layout, &allocation, &b)) return EFI_ABORTED;
    if (select_test(st, &b) != O80_MAC_REQUEST) {
        con->OutputString(con, L"O80 SELECTED HyperOS\r\n");
        return EFI_SUCCESS;
    }
    con->OutputString(con, L"O80 SELECTED macOS test\r\n");
#ifdef O80_ISOLATED_LOADER
    return test_transfer(image, st);
#else
    return EFI_SUCCESS;
#endif
}
