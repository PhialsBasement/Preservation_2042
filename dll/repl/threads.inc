
/* a suspended thread may hold the log or heap lock, so the
   dump is gathered first and logged after the resume */
static void DsDumpThread(DWORD tid, int frames) {
    HANDLE h = OpenThread(THREAD_GET_CONTEXT | THREAD_SUSPEND_RESUME |
                          THREAD_QUERY_INFORMATION, FALSE, tid);
    if (!h) { PLog("thread %lu: cannot open", tid); return; }
    if (SuspendThread(h) == (DWORD)-1) { CloseHandle(h); return; }
    CONTEXT ctx;
    memset(&ctx, 0, sizeof ctx);
    ctx.ContextFlags = CONTEXT_FULL;
    uint64_t at[32], off[32];
    int shown = 0, got = GetThreadContext(h, &ctx) != 0;
    if (frames > 32) frames = 32;
    if (got) {
        MEMORY_BASIC_INFORMATION mbi;
        uint64_t *sp = (uint64_t *)ctx.Rsp;
        size_t n = 0;
        if (VirtualQuery(sp, &mbi, sizeof mbi) && mbi.State == MEM_COMMIT)
            n = ((uint8_t *)mbi.BaseAddress + mbi.RegionSize -
                 (uint8_t *)sp) / 8;
        if (n > 0x400) n = 0x400;
        for (size_t i = 0; i < n && shown < frames; i++) {
            uint64_t v = sp[i];
            if (v >= (uint64_t)g_imageBase &&
                v < (uint64_t)g_imageBase + g_imageSize) {
                at[shown] = v;
                off[shown++] = i * 8;
            }
        }
    }
    ResumeThread(h);
    CloseHandle(h);
    if (!got) return;
    PLog("thread %lu: rip=%p rsp=%p rcx=%p rdx=%p", tid, (void *)ctx.Rip,
         (void *)ctx.Rsp, (void *)ctx.Rcx, (void *)ctx.Rdx);
    for (int i = 0; i < shown; i++)
        PLog("thread %lu:   stack+%03llx %p", tid,
             (unsigned long long)off[i], (void *)at[i]);
}

/* every other thread of this process, the game thread among them */
static void DumpAllThreads(int frames) {
    HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0);
    if (snap == INVALID_HANDLE_VALUE) return;
    THREADENTRY32 te;
    te.dwSize = sizeof te;
    DWORD me = GetCurrentThreadId(), pid = GetCurrentProcessId();
    for (BOOL ok = Thread32First(snap, &te); ok;
         ok = Thread32Next(snap, &te)) {
        if (te.th32OwnerProcessID == pid && te.th32ThreadID != me)
            DsDumpThread(te.th32ThreadID, frames);
    }
    CloseHandle(snap);
}
