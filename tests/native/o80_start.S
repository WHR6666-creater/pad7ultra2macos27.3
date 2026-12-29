/* Linux/AArch64 user-mode test process only. No firmware path. */
.text
.globl _start
.type _start, %function
_start:
    // Linux builds argc, argv, envp, then the auxiliary vector.
    ldr     x9, [sp]
    add     x9, sp, x9, lsl #3
    add     x9, x9, #16
1:  ldr     x10, [x9], #8
    cbnz    x10, 1b
2:  ldp     x10, x11, [x9], #16
    cbz     x10, 4f
    cmp     x10, #16                  // AT_HWCAP
    b.ne    2b
    tbz     x11, #30, 4f             // HWCAP_PACA
    tbz     x11, #31, 4f             // HWCAP_PACG
    bl      o80_test_main
    b       5f
4:  mov     x0, #77                  // no call to the authenticated test code
5:  mov     x8, #93                  // Linux exit
    svc     #0
.size _start, .-_start
.section .note.GNU-stack,"",%progbits
