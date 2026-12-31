#ifndef BF2042_LAUNCH_H
#define BF2042_LAUNCH_H

#include <windows.h>
#include <string.h>

/* SkyfallRuntime's startup calls the protected launch check here. Its
   return value is unused; the next call overwrites RAX. */
#define RVA_LAUNCH_CHECK_CALL 0x30d4362
#define LAUNCH_CHECK_CALL_LEN 5

static int patch_launch_check(void) {
    static const unsigned char original[LAUNCH_CHECK_CALL_LEN] =
        {0xe8, 0x99, 0x02, 0x00, 0x00};
    static const unsigned char skipped[LAUNCH_CHECK_CALL_LEN] =
        {0x90, 0x90, 0x90, 0x90, 0x90};
    unsigned char *base = (unsigned char *)GetModuleHandleA(NULL);
    if (!base) return 0;
    unsigned char *at = base + RVA_LAUNCH_CHECK_CALL;
    if (!memcmp(at, skipped, LAUNCH_CHECK_CALL_LEN)) return 1;
    if (memcmp(at, original, LAUNCH_CHECK_CALL_LEN)) return 0;
    DWORD old;
    if (!VirtualProtect(at, LAUNCH_CHECK_CALL_LEN,
                        PAGE_EXECUTE_READWRITE, &old)) return 0;
    memcpy(at, skipped, LAUNCH_CHECK_CALL_LEN);
    VirtualProtect(at, LAUNCH_CHECK_CALL_LEN, old, &old);
    FlushInstructionCache(GetCurrentProcess(), at, LAUNCH_CHECK_CALL_LEN);
    return 1;
}

#endif
