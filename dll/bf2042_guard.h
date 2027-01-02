#ifndef BF2042_GUARD_H
#define BF2042_GUARD_H

#include <windows.h>
#include <string.h>
#include <tlhelp32.h>

/* This DLL must never run next to EA's real anti-cheat: that could get a
   player banned. The checks use only kernel32, as they run in DllMain. */
#define ANTICHEAT_SERVICE "eaanticheat.gameservice.exe"
#define ANTICHEAT_LAUNCHER "EAAntiCheat.GameServiceLauncher.exe"

/* EA's launcher is about 20 MB in memory, a copy of the game about 300 */
#define GAME_IMAGE_MIN (100u * 1024 * 1024)

/* EA starts this service for a protected game only. When processes cannot
   be listed, nobody knows, so that counts as running. */
static int anticheat_is_running(void) {
    PROCESSENTRY32 process = {.dwSize = sizeof process};
    HANDLE all = CreateToolhelp32Snapshot(TH32CS_SNAPPROCESS, 0);
    if (all == INVALID_HANDLE_VALUE) return 1;
    int found = 0;
    for (BOOL more = Process32First(all, &process); more && !found;
         more = Process32Next(all, &process))
        found = !lstrcmpiA(process.szExeFile, ANTICHEAT_SERVICE);
    CloseHandle(all);
    return found;
}

static int has_launcher_name(void) {
    char path[MAX_PATH];
    DWORD len = GetModuleFileNameA(NULL, path, sizeof path);
    if (!len || len >= sizeof path) return 0;
    const char *name = strrchr(path, '\\');
    return name && !lstrcmpiA(name + 1, ANTICHEAT_LAUNCHER);
}

static DWORD own_image_size(void) {
    const unsigned char *base = (const unsigned char *)GetModuleHandleA(NULL);
    const IMAGE_DOS_HEADER *dos = (const IMAGE_DOS_HEADER *)base;
    const IMAGE_NT_HEADERS *nt =
        (const IMAGE_NT_HEADERS *)(base + dos->e_lfanew);
    return nt->OptionalHeader.SizeOfImage;
}

/* Ends the process when EA's anti-cheat runs, or when this is EA's own
   launcher. Whoever loaded the DLL might go on without it, so refusing to
   load is not enough. */
static void stop_near_anticheat(void (*log)(const char *)) {
    int real_launcher =
        has_launcher_name() && own_image_size() < GAME_IMAGE_MIN;
    if (!real_launcher && !anticheat_is_running()) return;
    if (log)
        log("stopped: EA's real anti-cheat is running. Close other EA games, "
            "and see the README for replacing its launcher");
    TerminateProcess(GetCurrentProcess(), 1);
}

#endif
