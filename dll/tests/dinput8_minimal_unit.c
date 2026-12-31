#include <windows.h>
#include <stdio.h>
#include <string.h>

#include "../bf2042_launch.h"

typedef HRESULT (WINAPI *DllCanUnloadNow_t)(void);

static int fail(const char *test_name, const char *detail) {
    fprintf(stderr, "FAIL %s: %s\n", test_name, detail);
    return 1;
}

static int test_exports_present(HMODULE proxy) {
    static const char *const expected_exports[] = {
        "DirectInput8Create",
        "DllCanUnloadNow",
        "DllGetClassObject",
        "DllRegisterServer",
        "DllUnregisterServer",
        "GetdfDIJoystick",
    };
    const size_t export_count = sizeof(expected_exports) / sizeof(expected_exports[0]);
    for (size_t i = 0; i < export_count; i++) {
        if (!GetProcAddress(proxy, expected_exports[i]))
            return fail("test_exports_present", expected_exports[i]);
    }
    DllCanUnloadNow_t can_unload =
        (DllCanUnloadNow_t)(void *)GetProcAddress(proxy, "DllCanUnloadNow");
    HRESULT hr = can_unload();
    if (hr != S_OK && hr != S_FALSE)
        return fail("test_exports_present", "unexpected DllCanUnloadNow HRESULT");
    return 0;
}

static int test_launch_check_patched(void) {
    const unsigned char original_call[LAUNCH_CHECK_CALL_LEN] =
        {0xe8, 0x99, 0x02, 0x00, 0x00};
    const unsigned char expected_nops[LAUNCH_CHECK_CALL_LEN] =
        {0x90, 0x90, 0x90, 0x90, 0x90};
    unsigned char *base = (unsigned char *)GetModuleHandleA(NULL);
    unsigned char *call_site = base + RVA_LAUNCH_CHECK_CALL;
    if (memcmp(call_site, expected_nops, LAUNCH_CHECK_CALL_LEN) != 0)
        return fail("test_launch_check_patched", "DllMain did not skip the launch-check call");

    memcpy(call_site, original_call, LAUNCH_CHECK_CALL_LEN);
    if (!patch_launch_check())
        return fail("test_launch_check_patched", "patch rejected the original call bytes");
    if (memcmp(call_site, expected_nops, LAUNCH_CHECK_CALL_LEN) != 0)
        return fail("test_launch_check_patched", "call was not replaced with five NOPs");
    return 0;
}

int main(void) {
    const unsigned char original_call[LAUNCH_CHECK_CALL_LEN] =
        {0xe8, 0x99, 0x02, 0x00, 0x00};
    unsigned char *base = (unsigned char *)GetModuleHandleA(NULL);
    unsigned char *call_site = base + RVA_LAUNCH_CHECK_CALL;
    LPVOID allocated = VirtualAlloc(call_site, LAUNCH_CHECK_CALL_LEN,
                                    MEM_RESERVE | MEM_COMMIT, PAGE_EXECUTE_READWRITE);
    if (!allocated)
        return fail("setup", "could not create the launch-check call site");
    memcpy(call_site, original_call, LAUNCH_CHECK_CALL_LEN);

    HMODULE proxy = LoadLibraryA("dinput8.dll");
    if (!proxy)
        return fail("setup", "LoadLibraryA(dinput8.dll) failed");

    if (test_exports_present(proxy)) return 1;
    if (test_launch_check_patched()) return 1;

    puts("PASS minimal dinput8 checks");
    return 0;
}
