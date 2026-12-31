/* Startup work runs outside the loader lock. This DLL is process-lifetime:
 * live hooks and workers can still reference it after a client disconnects.
 */
static DWORD WINAPI ReplMain(LPVOID param) {
    HMODULE pinned = NULL;
    (void)param;
    if (!GetModuleHandleExA(GET_MODULE_HANDLE_EX_FLAG_FROM_ADDRESS |
                            GET_MODULE_HANDLE_EX_FLAG_PIN,
                            (LPCSTR)&ReplMain, &pinned)) return 1;
    char mark[16], who[64] = "";
    int child = ServerOnly() ||
                CfgGet("BF2042_SERVER_OF", mark, sizeof mark) > 0;
    /* one log per instance: two players on a machine used to
       write over each other's */
    char logname[128] = "bf2042_repl.log";
    if (child)
        lstrcpynA(logname, "bf2042_repl_server.log", sizeof logname);
    else if (CfgGet("BF2042_USERNAME", who, sizeof who) > 0 && who[0])
        snprintf(logname, sizeof logname, "bf2042_repl_%s.log", who);
    g_log = fopen(logname, "w");
    g_imageBase = (uint8_t *)GetModuleHandleA(NULL);
    MapSections();
    InitializeCriticalSection(&g_capCs);
    g_cap = (uint8_t *)VirtualAlloc(NULL, CAP_MAX,
                    MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE);
    if (!g_cap) { PLog("capture allocation failed"); return 1; }
    RefreshRanges();
    if (!AddVectoredExceptionHandler(1, DebugFaultHandler)) {
        PLog("exception handler registration failed");
        return 1;
    }
    WSADATA wsa;
    if (WSAStartup(MAKEWORD(2, 2), &wsa)) {
        PLog("WSAStartup failed");
        return 1;
    }
    /* the shim forces this at load, since the names register
       before we arrive. this only covers a hand loaded debugger */
    if (CfgOn("BF2042_SERVERCMDS")) UnlockServerCommands();
    /* Retain the original initialization delay for game integration. */
    if (RuntimeRequested()) Sleep(3000);
    RuntimeStart();
    AdminStart();
    AdminApplyConfig();
    if (CfgOn("BF2042_REGISTER_SETTINGS"))
        CreateThread(NULL, 0, RegisterHiddenThread, NULL, 0, NULL);
    PLog("debugger ready; game runtime %s", g_runtimeEnabled ? "enabled" : "disabled");
    return ReplServe();
}

BOOL WINAPI DllMain(HINSTANCE inst, DWORD reason, LPVOID reserved) {
    (void)reserved;
    if (reason == DLL_PROCESS_ATTACH) {
        DisableThreadLibraryCalls(inst);
        HANDLE thread = CreateThread(NULL, 0, ReplMain, NULL, 0, NULL);
        if (!thread) return FALSE;
        CloseHandle(thread);
    }
    return TRUE;
}
