/* Game-thread jobs and the persistent runtime tick belong to the runtime. */
static void (*volatile g_gtJob)(void);
static volatile LONG g_gtState;
static volatile DWORD g_gtTid;
static volatile int g_tickOn, g_dsState;
static void DsTick(void);
static void RpcDrainPending(void);
static void EadpHubPump(void);
static void CfgFireTick(void);
static void InvStreamTick(void);
static void ScriptTick(void);
static void DsNoteOutbound(const uint8_t *ptr, uint32_t len);

#define RVA_NATIVE_TICK 0x361e20
static int NativeArmed(void);

static int RuntimeCapture(uint32_t dir, const uint8_t *ptr, uint32_t len) {
    /* saved registers run rax, rbx, rcx; rcx is the game there */
    if (dir == 42 && !g_nativeGame && ptr && len >= 24 && NativeArmed())
        g_nativeGame = *(const uint64_t *)(ptr + 16);
    if (dir == 42 && InterlockedCompareExchange(&g_gtState, 2, 1) == 1) {
        g_gtTid = GetCurrentThreadId();
        g_gtJob();
        InterlockedExchange(&g_gtState, 3);
    }
    if (dir == 42 && g_tickOn && g_dsState) {
        DsTick();
        RpcDrainPending();
        EadpHubPump();
        CfgFireTick();
        InvStreamTick();
        ScriptTick();
        return 1;
    }
    if (dir == 0 && ptr && len >= 8) DsNoteOutbound(ptr, len);
    return 0;
}

static void UnhookSlot(int k) {
    if (k < 0 || k >= g_nhooks) return;
    DWORD old;
    void *a = (void *)g_hooks[k].addr;
    int n = g_hooks[k].len;
    VirtualProtect(a, n, PAGE_EXECUTE_READWRITE, &old);
    memcpy(a, g_hooks[k].orig, n);
    VirtualProtect(a, n, old, &old);
    FlushInstructionCache(GetCurrentProcess(), a, n);
    for (int i = k; i + 1 < g_nhooks; i++) g_hooks[i] = g_hooks[i + 1];
    g_nhooks--;
}

/* client per-frame state dispatcher: main thread, client
   lock held, server lock free, same as the stock handler */
#define RVA_CLIENT_DISPATCH 0x259e8c0

/* the server's own frame where dinput8 replaced the client. both
   sites open with six bytes that move safely */
static uint64_t TickSite(void) {
    return ImgAddr(NativeArmed() ? RVA_NATIVE_TICK : RVA_CLIENT_DISPATCH);
}

/* run job inside a game frame via a temporary regcap hook */
static int RunOnGameThread(Resp *r, void (*job)(void), int ms) {
    if (g_gtState == 1 || g_gtState == 2) {
        RAppend(r, "a game-thread job is already pending\n");
        return 0;
    }
    g_gtJob = job;
    g_gtTid = 0;
    g_gtState = 1;
    /* the dedicated tick hook is a dir 42 trampoline on this very
       site and already runs queued jobs. hooking on top of it
       lands on our own stub and splits its first instruction, so
       with the tick on the job rides the existing hook */
    int slot = -1;
    if (!g_tickOn) {
        slot = g_nhooks;
        char buf[96];
        snprintf(buf, sizeof(buf), "regcap %llx 6",
                 (unsigned long long)TickSite());
        AcquireSRWLockExclusive(&g_hkLock);
        g_hkDir = 42;
        g_hkCap = 1;
        g_hkRegCap = 1;
        BuildHook(r, buf);
        g_hkRegCap = 0;
        ReleaseSRWLockExclusive(&g_hkLock);
        if (g_nhooks == slot) {
            g_gtState = 0;
            RAppend(r, "trampoline hook failed\n");
            return 0;
        }
    }
    int waited = 0;
    while (g_gtState != 3 && waited < ms) {
        Sleep(10);
        waited += 10;
    }
    if (g_gtState != 3) {
        /* a job that never ran used to leave the state set and
           the trampoline in place, which refused every later job
           for the life of the process. one that is still running
           keeps its hook, since pulling it under the game thread
           would land it in freed bytes */
        RAppend(r, "job did not finish within %d ms\n", ms);
        if (g_gtState == 1) {
            if (slot >= 0) UnhookSlot(slot);
            g_gtState = 0;
        }
        return 0;
    }
    if (slot >= 0) UnhookSlot(slot);
    g_gtState = 0;
    RAppend(r, "job ran on thread %lu after %d ms\n",
            (unsigned long)g_gtTid, waited);
    return 1;
}
