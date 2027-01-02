#ifndef BF2042_LAUNCHER_H
#define BF2042_LAUNCHER_H

#include <windows.h>
#include <string.h>
#include <wchar.h>

#include "bf2042_guard.h"

/* A copy of the game under the name of EA's launcher starts the real
   BF2042.exe and waits for it. EA shows its splash until the program it
   started has no window left, so the game must not be that program. */

/* Where the game starts, once EA's licence wrapper has unpacked it */
#define RVA_GAME_START 0x12dd1020
#define GAME_START_LEN 12

#define LAUNCH_PATH_MAX 1024
#define LAUNCH_COMMAND_MAX 32768
/* EA looks for a window every 50 ms */
#define LAUNCH_WINDOW_MS 300
#define LAUNCH_WINDOW_AT (-32000)    /* off every screen */
#define LAUNCH_WINDOW_CLASS L"BF2042LaunchSignal"

/* the command line after the program's own name */
static const WCHAR *launch_arguments(void) {
    const WCHAR *at = GetCommandLineW();
    if (*at != L'"') return at + wcscspn(at, L" \t");
    const WCHAR *end = wcschr(at + 1, L'"');
    return end ? end + 1 : L"";
}

/* A window that opens and closes tells EA its anti-cheat is done. */
static void launch_signal(void) {
    WNDCLASSW kind = {.lpfnWndProc = DefWindowProcW,
                      .hInstance = GetModuleHandleW(NULL),
                      .lpszClassName = LAUNCH_WINDOW_CLASS};
    RegisterClassW(&kind);
    HWND window = CreateWindowExW(WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE,
        LAUNCH_WINDOW_CLASS, L"", WS_POPUP, LAUNCH_WINDOW_AT,
        LAUNCH_WINDOW_AT, 1, 1, NULL, NULL, kind.hInstance, NULL);
    if (!window) return;
    ShowWindow(window, SW_SHOWNOACTIVATE);
    Sleep(LAUNCH_WINDOW_MS);
    DestroyWindow(window);
}

/* Takes the place of the game's start, and never returns to it. */
__attribute__((noreturn, force_align_arg_pointer))
static void launch_game(void) {
    static WCHAR game[LAUNCH_PATH_MAX], command[LAUNCH_COMMAND_MAX];
    const WCHAR *arguments = launch_arguments();
    const WCHAR *name =
        wcsstr(arguments, L"-trial") ? L"BF2042Trial.exe" : L"BF2042.exe";
    STARTUPINFOW startup = {.cb = sizeof startup};
    PROCESS_INFORMATION child;
    DWORD code = 1;

    DWORD len = GetModuleFileNameW(NULL, game, LAUNCH_PATH_MAX);
    WCHAR *slash = len < LAUNCH_PATH_MAX ? wcsrchr(game, L'\\') : NULL;
    if (!slash || slash + 1 - game + wcslen(name) >= LAUNCH_PATH_MAX ||
        wcslen(arguments) + LAUNCH_PATH_MAX + 2 >= LAUNCH_COMMAND_MAX)
        ExitProcess(code);
    wcscpy(slash + 1, name);
    wcscpy(command, L"\"");
    wcscat(command, game);
    wcscat(command, L"\"");
    wcscat(command, arguments);

    if (!CreateProcessW(game, command, NULL, NULL, FALSE, 0, NULL, NULL,
                        &startup, &child)) {
        MessageBoxW(NULL, L"BF2042.exe could not be started.",
                    L"Battlefield 2042", MB_ICONERROR);
        ExitProcess(code);
    }
    AllowSetForegroundWindow(child.dwProcessId);
    launch_signal();
    WaitForSingleObject(child.hProcess, INFINITE);
    GetExitCodeProcess(child.hProcess, &code);
    ExitProcess(code);
}

/* 1 when this process will only start the game. Another version of the
   game starts elsewhere; that copy is left to run as the game itself. */
static int become_launcher(void) {
    static const unsigned char original[GAME_START_LEN] =
        {0x48, 0x8d, 0x64, 0x24, 0xd8, 0x50, 0x51, 0x52, 0x80, 0x3d, 0xd1, 0xff};
    /* mov rax,launch_game; jmp rax */
    unsigned char jump[GAME_START_LEN] =
        {0x48, 0xb8, 0, 0, 0, 0, 0, 0, 0, 0, 0xff, 0xe0};
    void *target = (void *)&launch_game;
    unsigned char *at =
        (unsigned char *)GetModuleHandleA(NULL) + RVA_GAME_START;
    DWORD old;
    if (!has_launcher_name() ||
        own_image_size() < RVA_GAME_START + GAME_START_LEN) return 0;
    memcpy(jump + 2, &target, sizeof target);
    if (!VirtualProtect(at, GAME_START_LEN, PAGE_EXECUTE_READWRITE, &old))
        return 0;
    int known = !memcmp(at, original, GAME_START_LEN);
    if (known) memcpy(at, jump, GAME_START_LEN);
    VirtualProtect(at, GAME_START_LEN, known ? PAGE_EXECUTE_READ : old, &old);
    FlushInstructionCache(GetCurrentProcess(), at, GAME_START_LEN);
    return known;
}

#endif
