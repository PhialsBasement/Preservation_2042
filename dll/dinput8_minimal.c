#include <windows.h>
#include <string.h>

#include "bf2042_guard.h"
#include "bf2042_launch.h"
#include "bf2042_launcher.h"

static HMODULE g_real;

static FARPROC real_proc(const char *name) {
    if (!g_real) {
        char path[MAX_PATH];
        UINT n = GetSystemDirectoryA(path, MAX_PATH);
        if (n && n + sizeof("\\dinput8.dll") <= MAX_PATH) {
            memcpy(path + n, "\\dinput8.dll", sizeof("\\dinput8.dll"));
            g_real = LoadLibraryA(path);
        }
    }
    return g_real ? GetProcAddress(g_real, name) : NULL;
}

HRESULT WINAPI DirectInput8Create(void *a, DWORD b, void *c, void **d, void *e) {
    typedef HRESULT (WINAPI *fn)(void *, DWORD, void *, void **, void *);
    static fn p;
    if (!p) p = (fn)(void *)real_proc("DirectInput8Create");
    return p ? p(a, b, c, d, e) : E_FAIL;
}

HRESULT WINAPI DllCanUnloadNow(void) {
    typedef HRESULT (WINAPI *fn)(void);
    static fn p;
    if (!p) p = (fn)(void *)real_proc("DllCanUnloadNow");
    return p ? p() : S_FALSE;
}

HRESULT WINAPI DllGetClassObject(REFCLSID rclsid, REFIID riid, LPVOID *ppv) {
    typedef HRESULT (WINAPI *fn)(REFCLSID, REFIID, LPVOID *);
    static fn p;
    if (!p) p = (fn)(void *)real_proc("DllGetClassObject");
    return p ? p(rclsid, riid, ppv) : E_FAIL;
}

HRESULT WINAPI DllRegisterServer(void) {
    typedef HRESULT (WINAPI *fn)(void);
    static fn p;
    if (!p) p = (fn)(void *)real_proc("DllRegisterServer");
    return p ? p() : E_FAIL;
}

HRESULT WINAPI DllUnregisterServer(void) {
    typedef HRESULT (WINAPI *fn)(void);
    static fn p;
    if (!p) p = (fn)(void *)real_proc("DllUnregisterServer");
    return p ? p() : E_FAIL;
}

void *WINAPI GetdfDIJoystick(void) {
    typedef void *(WINAPI *fn)(void);
    static fn p;
    if (!p) p = (fn)(void *)real_proc("GetdfDIJoystick");
    return p ? p() : NULL;
}

BOOL WINAPI DllMain(HINSTANCE h, DWORD reason, LPVOID reserved) {
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(h);
        stop_near_anticheat(NULL);
        if (become_launcher()) return TRUE;
        patch_launch_check();
    }
    return TRUE;
}
