/* Watches the launcher as the EA app does.
   Launches EAAntiCheat.GameServiceLauncher.exe, polls EnumWindows for a
   visible top-level window owned by the launcher's PID, checks that the window
   appears with no children and closes before the launcher exits, and prints
   the observed states and exit code. */

#include <windows.h>
#include <stdio.h>

#define POLL_INTERVAL_MS 25
#define MAX_WAIT_MS 10000

typedef struct {
    DWORD pid;
    HWND found;
} FindCtx;

static BOOL CALLBACK find_visible_window(HWND hwnd, LPARAM lparam) {
    FindCtx *ctx = (FindCtx *)lparam;
    DWORD owner = 0;
    GetWindowThreadProcessId(hwnd, &owner);
    if (owner != ctx->pid || !IsWindowVisible(hwnd)) return TRUE;
    ctx->found = hwnd;
    return FALSE;
}

static BOOL CALLBACK count_child(HWND hwnd, LPARAM lparam) {
    (void)hwnd;
    (*(int *)lparam)++;
    return TRUE;
}

int wmain(void) {
    SetEnvironmentVariableW(L"EALsxPort", L"3216");

    WCHAR cmd[256] = L"EAAntiCheat.GameServiceLauncher.exe -customarg hello";
    STARTUPINFOW si;
    PROCESS_INFORMATION pi;
    ZeroMemory(&si, sizeof si);
    ZeroMemory(&pi, sizeof pi);
    si.cb = sizeof si;
    if (!CreateProcessW(NULL, cmd, NULL, NULL, FALSE, 0, NULL, NULL, &si, &pi)) {
        fprintf(stderr, "CreateProcessW failed: %lu\n", GetLastError());
        return 1;
    }

    int saw_window = 0;
    int child_count = -1;
    int closed_while_running = 0;
    ULONGLONG deadline = GetTickCount64() + MAX_WAIT_MS;

    while (WaitForSingleObject(pi.hProcess, 0) == WAIT_TIMEOUT &&
           GetTickCount64() < deadline) {
        FindCtx ctx = {pi.dwProcessId, NULL};
        EnumWindows(find_visible_window, (LPARAM)&ctx);
        if (ctx.found && !saw_window) {
            saw_window = 1;
            child_count = 0;
            EnumChildWindows(ctx.found, count_child, (LPARAM)&child_count);
        } else if (!ctx.found && saw_window && !closed_while_running) {
            closed_while_running = 1;
        }
        Sleep(POLL_INTERVAL_MS);
    }

    WaitForSingleObject(pi.hProcess, MAX_WAIT_MS);
    DWORD exit_code = 0;
    GetExitCodeProcess(pi.hProcess, &exit_code);
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);

    printf("saw_window=%d child_count=%d closed_while_running=%d exit_code=%lu\n",
           saw_window, child_count, closed_while_running, exit_code);
    return 0;
}
