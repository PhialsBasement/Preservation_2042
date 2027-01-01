/* ---- why the server ended ---- */

/* retail quits without a reason: every caller of the game's
   quit function lost its text, so the caller names it */
#define RVA_QUIT 0x92f970

typedef struct { uint32_t rva; const char *why; } QuitSite;

static const QuitSite QUIT_SITES[] = {
    {0x806799, "the last window closed"},
    {0x8079b4, "the window got the quit message 0x8011"},
    {0xa49efa, "Origin Error"},
    {0xad61e0, "the client got a message with 0xa0020000"},
    {0xde9c9f, "the client left a state with no way back"},
    {0xfcf49e, "the quit choice of a popup"},
    {0x15566dc, "message 0x29dcad92"},
    {0x25516fa, "shutdown: the player count fell to zero"},
    {0x2551792, "shutdown: the countdown ran out"},
    {0x2551f10, "shutdown: asked for with zero players"},
    {0x256fb0c, "the server got ServerStopMessage"},
    {0x258efdf, "the quit keys"},
    {0x3018ccb, "the main loop ended"},
    {0x301a608, "the game thread ended"},
    {0x301ac66, "the platform services' update failed"},
    {0x32aa840, "the render test was done"},
    {0x44c58b0, "Quit requested through schematics"},
    {0x9eb27fb, "the menu"},
    {0xb978baa, "a countdown of frames ran out"},
    {0xed5a764, "QuitGameOnServerDisconnect"},
};
#define QUIT_COUNT ((int)(sizeof QUIT_SITES / sizeof QUIT_SITES[0]))
#define QUIT_STUB 32

typedef uint64_t (__attribute__((ms_abi)) *QuitFn)(void);
static QuitFn g_quitReal;
static volatile LONG g_quitSeen[QUIT_COUNT];

/* stands in for the quit function at each of its callers. one
   line a caller, as some ask again every frame */
static uint64_t __attribute__((ms_abi, noinline)) QuitNoted(uint32_t site) {
    if (site < (uint32_t)QUIT_COUNT &&
        !InterlockedExchange(&g_quitSeen[site], 1))
        PLog("quit: asked for at %x: %s (returns to %p, thread %lu)",
             QUIT_SITES[site].rva, QUIT_SITES[site].why,
             __builtin_return_address(0), GetCurrentThreadId());
    return g_quitReal();
}

/* send one call or jump to its own stub, if it still goes to
   the quit function */
static int QuitRedirect(uint8_t *at, uint64_t quit, uint8_t *stub,
                        uint32_t site) {
    int32_t rel;
    if (!CanRead(at, 5) || (at[0] != 0xE8 && at[0] != 0xE9)) return 0;
    memcpy(&rel, at + 1, 4);
    if ((uint64_t)at + 5 + (int64_t)rel != quit) return 0;
    int64_t away = (int64_t)stub - (int64_t)(at + 5);
    if (away > INT32_MAX || away < INT32_MIN) return 0;
    /* mov ecx, site ; mov rax, QuitNoted ; jmp rax */
    uint64_t noted = (uint64_t)&QuitNoted;
    stub[0] = 0xB9; memcpy(stub + 1, &site, 4);
    stub[5] = 0x48; stub[6] = 0xB8; memcpy(stub + 7, &noted, 8);
    stub[15] = 0xFF; stub[16] = 0xE0;
    DWORD old;
    if (!VirtualProtect(at, 5, PAGE_EXECUTE_READWRITE, &old)) return 0;
    rel = (int32_t)away;
    memcpy(at + 1, &rel, 4);
    VirtualProtect(at, 5, old, &old);
    FlushInstructionCache(GetCurrentProcess(), at, 5);
    return 1;
}

static void QuitSitesArm(void) {
    uint64_t quit = (uint64_t)ImgAddr(RVA_QUIT);
    uint8_t *stubs = AllocNear(quit);
    if (!stubs) { PLog("quit: no room for the stubs"); return; }
    memset(stubs, 0xCC, 0x1000);
    g_quitReal = (QuitFn)quit;
    int armed = 0;
    for (int i = 0; i < QUIT_COUNT; i++) {
        uint8_t *at = (uint8_t *)ImgAddr(QUIT_SITES[i].rva);
        if (QuitRedirect(at, quit, stubs + i * QUIT_STUB, i)) armed++;
        else PLog("quit: the code at %x differs, skipped", QUIT_SITES[i].rva);
    }
    PLog("quit: reasons on for %d of %d callers", armed, QUIT_COUNT);
}

/* what an exit code says about how a process ended */
static const char *ExitMeaning(DWORD code) {
    switch (code) {
    case 0: return "a normal exit";
    case 0xC0000005: return "a crash: bad memory access";
    case 0x80000003: return "a crash: breakpoint";
    case 0x80000004: return "a crash: single step nobody took";
    case 0xC000001D: return "a crash: illegal instruction";
    case 0xC0000017: return "out of memory";
    case 0xC00000FD: return "a crash: stack overflow";
    case 0xC0000374: return "a crash: the heap was overwritten";
    case 0xC0000409: return "killed at once: the stack was overwritten";
    case 0xE06D7363: return "a crash: C++ exception nobody caught";
    }
    return (code >> 30) == 3 ? "a crash" : "an exit with an error";
}

/* outlives the server, so this line is there however it ends */
static DWORD WINAPI ExitWatchThread(LPVOID param) {
    HANDLE process = (HANDLE)param;
    DWORD pid = GetProcessId(process), code = 0;
    ULONGLONG from = GetTickCount64();
    if (WaitForSingleObject(process, INFINITE) == WAIT_OBJECT_0 &&
        GetExitCodeProcess(process, &code))
        PLog("server: pid %lu ended after %llu s with code %08lx, %s", pid,
             (unsigned long long)((GetTickCount64() - from) / 1000), code,
             ExitMeaning(code));
    else
        PLog("server: lost sight of pid %lu, error %lu", pid, GetLastError());
    CloseHandle(process);
    return 0;
}

static int ExitWatch(DWORD pid) {
    HANDLE process = OpenProcess(SYNCHRONIZE | PROCESS_QUERY_INFORMATION,
                                 FALSE, pid);
    HANDLE thread = process ? CreateThread(NULL, 0, ExitWatchThread, process,
                                           0, NULL) : NULL;
    if (thread) { CloseHandle(thread); return 1; }
    PLog("server: cannot watch pid %lu, error %lu", pid, GetLastError());
    if (process) CloseHandle(process);
    return 0;
}
