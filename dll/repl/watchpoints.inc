/* first chance faults, logged before Frostbite's dump handler */
static volatile LONG g_debugFaults;

/* hardware write watchpoints. an inlined constructor writing a
   common offset cannot be found by pattern, so catch the store
   that actually executes */
#define HWBP_MAX 4

typedef struct {
    uint64_t addr;
    int len;
    int live;
    uint64_t hits;
    uint64_t lastRip;
    uint64_t lastVal;
    DWORD lastTid;
} HwBp;

static HwBp g_hwbp[HWBP_MAX];
static SRWLOCK g_hwLock = SRWLOCK_INIT;
/* set once any watch was ever put on a thread */
static volatile LONG g_hwUsed;

static int HwLenBits(int len) {
    if (len == 1) return 0;
    if (len == 2) return 1;
    if (len == 8) return 2;
    return 3;
}

static void HwApplyThread(HANDLE th) {
    CONTEXT c;
    memset(&c, 0, sizeof c);
    c.ContextFlags = CONTEXT_DEBUG_REGISTERS;
    if (!GetThreadContext(th, &c)) return;
    uint64_t dr7 = 0;
    for (int i = 0; i < HWBP_MAX; i++) {
        uint64_t *slot = (&c.Dr0) + i;
        if (!g_hwbp[i].live) { *slot = 0; continue; }
        *slot = g_hwbp[i].addr;
        dr7 |= (uint64_t)1 << (i * 2);
        /* 01 = write, plus the length encoding */
        dr7 |= (uint64_t)1 << (16 + i * 4);
        dr7 |= (uint64_t)HwLenBits(g_hwbp[i].len) << (18 + i * 4);
    }
    c.Dr6 = 0;
    c.Dr7 = dr7;
    c.ContextFlags = CONTEXT_DEBUG_REGISTERS;
    SetThreadContext(th, &c);
}

/* threads already carrying our debug registers. reapplying to
   every thread each pass suspended the whole process and made
   level loads crawl */
#define HW_SEEN_MAX 512
static DWORD g_hwSeen[HW_SEEN_MAX];
static int g_hwSeenN;

static int HwSeen(DWORD tid) {
    for (int i = 0; i < g_hwSeenN; i++)
        if (g_hwSeen[i] == tid) return 1;
    return 0;
}

static int HwApplyAll(void) {
    InterlockedExchange(&g_hwUsed, 1);
    HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPTHREAD, 0);
    if (snap == INVALID_HANDLE_VALUE) return 0;
    THREADENTRY32 te;
    te.dwSize = sizeof te;
    DWORD me = GetCurrentProcessId();
    int n = 0;
    if (Thread32First(snap, &te)) {
        do {
            if (te.th32OwnerProcessID != me) continue;
            if (HwSeen(te.th32ThreadID)) continue;
            HANDLE th = OpenThread(THREAD_GET_CONTEXT |
                                   THREAD_SET_CONTEXT |
                                   THREAD_SUSPEND_RESUME,
                                   FALSE, te.th32ThreadID);
            if (!th) continue;
            if (te.th32ThreadID != GetCurrentThreadId())
                SuspendThread(th);
            HwApplyThread(th);
            if (te.th32ThreadID != GetCurrentThreadId())
                ResumeThread(th);
            CloseHandle(th);
            if (g_hwSeenN < HW_SEEN_MAX)
                g_hwSeen[g_hwSeenN++] = te.th32ThreadID;
            n++;
        } while (Thread32Next(snap, &te));
    }
    CloseHandle(snap);
    return n;
}

/* a changed watchpoint has to reach every thread again */
static void HwForgetThreads(void) {
    g_hwSeenN = 0;
}

static LONG HwOnSingleStep(EXCEPTION_POINTERS *ep) {
    CONTEXT *c = ep->ContextRecord;
    uint64_t dr6 = c->Dr6;
    int any = 0;
    for (int i = 0; i < HWBP_MAX; i++) {
        if (((dr6 >> i) & 1) == 0 || !g_hwbp[i].live) continue;
        any = 1;
        g_hwbp[i].hits++;
        g_hwbp[i].lastRip = c->Rip;
        g_hwbp[i].lastTid = GetCurrentThreadId();
        if (CanRead((void *)g_hwbp[i].addr, 8))
            g_hwbp[i].lastVal = *(uint64_t *)g_hwbp[i].addr;
        PLog("hwbp%d hit: rip %p wrote %llx at %p (thread %lu)", i,
             (void *)c->Rip,
             (unsigned long long)g_hwbp[i].lastVal,
             (void *)g_hwbp[i].addr,
             (unsigned long)GetCurrentThreadId());
        PLog("hwbp%d rax=%p rbx=%p rcx=%p rdx=%p", i, (void *)c->Rax,
             (void *)c->Rbx, (void *)c->Rcx, (void *)c->Rdx);
        PLog("hwbp%d rsi=%p rdi=%p r8=%p r9=%p rsp=%p", i,
             (void *)c->Rsi, (void *)c->Rdi, (void *)c->R8,
             (void *)c->R9, (void *)c->Rsp);
        uint64_t *sp = (uint64_t *)c->Rsp;
        uint64_t lo = (uint64_t)g_imageBase, hi = lo + g_imageSize;
        int shown = 0;
        for (int k = 0; k < 0x80 && shown < 8; k++) {
            if (!CanRead(sp + k, 8)) break;
            if (sp[k] >= lo && sp[k] < hi) {
                PLog("hwbp%d   caller? stack+%03x %p", i, k * 8,
                     (void *)sp[k]);
                shown++;
            }
        }
    }
    /* a thread can still hit a watch that was just taken off.
       it is ours, and the game would die of it */
    if (!any && !(g_hwUsed && (dr6 & 0xF))) return EXCEPTION_CONTINUE_SEARCH;
    c->Dr6 = 0;
    c->EFlags |= 0x10000;
    return EXCEPTION_CONTINUE_EXECUTION;
}

/* arm a watchpoint the moment a pointer chain resolves. the
   join happens faster than a repl round trip, so the decision
   has to be made in process */
static uint64_t g_hwChain[8];
static int g_hwChainLen, g_hwChainLive, g_hwChainLen2;
static int g_hwChainSlot = -1;
static uint64_t g_hwChainArmed;
static volatile LONG g_hwChainBeat;

static uint64_t HwResolve(void) {
    uint64_t p = g_hwChain[0];
    for (int i = 1; i < g_hwChainLen; i++) {
        if (!CanRead((void *)p, 8)) return 0;
        p = *(uint64_t *)p;
        if (!p) return 0;
        p += g_hwChain[i];
    }
    return p;
}

static DWORD WINAPI HwChainThread(LPVOID arg) {
    (void)arg;
    int tick = 0;
    while (g_hwChainLive) {
        /* debug registers are per thread and the game spawns
           more during load, so reapply or the write lands on
           a thread that never got them */
        if (g_hwChainArmed && ++tick >= 100) {
            tick = 0;
            AcquireSRWLockExclusive(&g_hwLock);
            HwApplyAll();
            ReleaseSRWLockExclusive(&g_hwLock);
        }
        uint64_t t = HwResolve();
        if (t && t != g_hwChainArmed && CanRead((void *)t, 8)) {
            AcquireSRWLockExclusive(&g_hwLock);
            /* reuse one slot, or a reloading chain eats all four */
            int slot = g_hwChainSlot;
            if (slot < 0)
                for (int i = 0; i < HWBP_MAX; i++)
                    if (!g_hwbp[i].live) { slot = i; break; }
            if (slot >= 0) {
                g_hwChainSlot = slot;
                memset(&g_hwbp[slot], 0, sizeof g_hwbp[slot]);
                g_hwbp[slot].addr = t;
                g_hwbp[slot].len = g_hwChainLen2;
                g_hwbp[slot].live = 1;
                HwForgetThreads();
                int n = HwApplyAll();
                g_hwChainArmed = t;
                PLog("hwchain armed hwbp%d on %llx (%d threads)",
                     slot, (unsigned long long)t, n);
            }
            ReleaseSRWLockExclusive(&g_hwLock);
        }
        InterlockedIncrement(&g_hwChainBeat);
        Sleep(1);
    }
    return 0;
}

/* the poller dies if it faults on a pointer being torn down,
   which silently stops the watch. respawn it */
static DWORD WINAPI HwChainWatchdog(LPVOID arg) {
    (void)arg;
    LONG last = -1;
    while (g_hwChainLive) {
        Sleep(1000);
        LONG now = g_hwChainBeat;
        if (now == last && g_hwChainLive) {
            PLog("hwchain poller died, respawning");
            CloseHandle(CreateThread(NULL, 0, HwChainThread, NULL, 0,
                                     NULL));
        }
        last = now;
    }
    return 0;
}

static void CmdHwChain(Resp *r, const char *line) {
    char a[8][32] = {{0}};
    sscanf(line, "%*s %31s %31s %31s %31s %31s %31s %31s %31s",
           a[0], a[1], a[2], a[3], a[4], a[5], a[6], a[7]);
    if (strcmp(a[0], "off") == 0) {
        g_hwChainLive = 0;
        g_hwChainSlot = -1;
        RAppend(r, "chain watcher stopped\n");
        return;
    }
    if (!a[0][0] || !a[1][0]) {
        RAppend(r, "usage: hwchain <base> <off1> [off2..off6] <len>\n"
                   "  waits for the chain to resolve, then watches it\n");
        return;
    }
    int n = 0;
    while (n < 8 && a[n][0]) n++;
    g_hwChainLen2 = (int)ParseHex(a[n - 1]);
    if (g_hwChainLen2 != 1 && g_hwChainLen2 != 2 &&
        g_hwChainLen2 != 4 && g_hwChainLen2 != 8) {
        RAppend(r, "last argument is the length, 1 2 4 or 8\n");
        return;
    }
    g_hwChainLen = n - 1;
    for (int i = 0; i < g_hwChainLen; i++)
        g_hwChain[i] = ParseAddr(a[i]);
    g_hwChainArmed = 0;
    if (!g_hwChainLive) {
        g_hwChainLive = 1;
        CloseHandle(CreateThread(NULL, 0, HwChainThread, NULL, 0,
                                 NULL));
        CloseHandle(CreateThread(NULL, 0, HwChainWatchdog, NULL, 0,
                                 NULL));
    }
    RAppend(r, "watching chain: [%p]", (void *)g_hwChain[0]);
    for (int i = 1; i < g_hwChainLen; i++)
        RAppend(r, " -> +%llx", (unsigned long long)g_hwChain[i]);
    RAppend(r, "  len %d\n", g_hwChainLen2);
    RAppend(r, "arms itself as soon as it resolves\n");
}

static void CmdHwBp(Resp *r, const char *line) {
    char as[32] = {0}, ls[16] = {0};
    sscanf(line, "%*s %31s %15s", as, ls);

    if (strcmp(as, "info") == 0 || !as[0]) {
        for (int i = 0; i < HWBP_MAX; i++)
            RAppend(r, "hwbp%d live=%d addr=%p len=%d hits=%llu "
                       "rip=%p val=%llx tid=%lu\n", i, g_hwbp[i].live,
                    (void *)g_hwbp[i].addr, g_hwbp[i].len,
                    (unsigned long long)g_hwbp[i].hits,
                    (void *)g_hwbp[i].lastRip,
                    (unsigned long long)g_hwbp[i].lastVal,
                    (unsigned long)g_hwbp[i].lastTid);
        return;
    }
    if (strcmp(as, "off") == 0) {
        AcquireSRWLockExclusive(&g_hwLock);
        memset(g_hwbp, 0, sizeof g_hwbp);
        HwForgetThreads();
        int n = HwApplyAll();
        ReleaseSRWLockExclusive(&g_hwLock);
        RAppend(r, "all watchpoints cleared on %d threads\n", n);
        return;
    }

    uint64_t addr = ParseAddr(as);
    int len = ls[0] ? (int)ParseHex(ls) : 8;
    if (len != 1 && len != 2 && len != 4 && len != 8) {
        RAppend(r, "len must be 1, 2, 4 or 8\n");
        return;
    }
    if (addr & (uint64_t)(len - 1)) {
        RAppend(r, "addr must be %d byte aligned\n", len);
        return;
    }
    AcquireSRWLockExclusive(&g_hwLock);
    int slot = -1;
    for (int i = 0; i < HWBP_MAX; i++)
        if (!g_hwbp[i].live) { slot = i; break; }
    if (slot < 0) {
        ReleaseSRWLockExclusive(&g_hwLock);
        RAppend(r, "all %d debug registers in use, try hwbp off\n",
                HWBP_MAX);
        return;
    }
    memset(&g_hwbp[slot], 0, sizeof g_hwbp[slot]);
    g_hwbp[slot].addr = addr;
    g_hwbp[slot].len = len;
    g_hwbp[slot].live = 1;
    HwForgetThreads();
    int n = HwApplyAll();
    ReleaseSRWLockExclusive(&g_hwLock);
    RAppend(r, "hwbp%d watching writes to %p (%d bytes) on %d "
               "threads\n", slot, (void *)addr, len, n);
    PLog("hwbp%d armed on %llx len %d", slot,
         (unsigned long long)addr, len);
}

static LONG CALLBACK DebugFaultHandler(EXCEPTION_POINTERS *ep) {
    if (ep->ExceptionRecord->ExceptionCode == EXCEPTION_SINGLE_STEP) {
        LONG got = HwOnSingleStep(ep);
        if (got != EXCEPTION_CONTINUE_SEARCH) return got;
    }
    DWORD code = ep->ExceptionRecord->ExceptionCode;
    if (code != EXCEPTION_ACCESS_VIOLATION &&
        code != EXCEPTION_ILLEGAL_INSTRUCTION &&
        code != EXCEPTION_INT_DIVIDE_BY_ZERO &&
        code != EXCEPTION_STACK_OVERFLOW &&
        code != 0xC0000374 && code != 0xE06D7363 && code != 0xC0000409)
        return EXCEPTION_CONTINUE_SEARCH;
    if (InterlockedIncrement(&g_debugFaults) > 4)
        return EXCEPTION_CONTINUE_SEARCH;
    CONTEXT *c = ep->ContextRecord;
    ULONG_PTR *info = ep->ExceptionRecord->ExceptionInformation;
    PLog("fault: code %08lx at %p thread %lu", code,
         ep->ExceptionRecord->ExceptionAddress, GetCurrentThreadId());
    if (code == EXCEPTION_ACCESS_VIOLATION)
        PLog("fault: %s %p", info[0] == 0 ? "read" : info[0] == 1 ?
             "write" : "exec", (void *)info[1]);
    PLog("fault: rax=%p rbx=%p rcx=%p rdx=%p", (void *)c->Rax,
         (void *)c->Rbx, (void *)c->Rcx, (void *)c->Rdx);
    PLog("fault: rsi=%p rdi=%p r8=%p r9=%p rsp=%p", (void *)c->Rsi,
         (void *)c->Rdi, (void *)c->R8, (void *)c->R9, (void *)c->Rsp);
    PLog("fault: r10=%p r11=%p r12=%p r13=%p r14=%p r15=%p",
         (void *)c->R10, (void *)c->R11, (void *)c->R12, (void *)c->R13,
         (void *)c->R14, (void *)c->R15);
    /* a real unwind through the image's unwind tables; frames
       without one (our stubs) pop a return address instead */
    CONTEXT uc = *c;
    for (int f = 0; f < 24; f++) {
        DWORD64 ib = 0;
        PRUNTIME_FUNCTION rf = RtlLookupFunctionEntry(uc.Rip, &ib, NULL);
        PLog("fault:   frame %2d rip %p rsp %p%s", f, (void *)uc.Rip,
             (void *)uc.Rsp, rf ? "" : " (no unwind info)");
        if (!rf) {
            if (!CanRead((void *)uc.Rsp, 8)) break;
            uc.Rip = *(uint64_t *)uc.Rsp;
            uc.Rsp += 8;
        } else {
            void *hd = NULL;
            DWORD64 est = 0;
            RtlVirtualUnwind(0, ib, uc.Rip, rf, &uc, &hd, &est, NULL);
        }
        if (!uc.Rip || !CanRead((void *)uc.Rip, 1)) break;
    }
    uint64_t *sp = (uint64_t *)c->Rsp;
    uint64_t lo = (uint64_t)g_imageBase, hi = lo + g_imageSize;
    int shown = 0;
    for (int i = 0; i < 0x300 && shown < 20; i++) {
        if (!CanRead(sp + i, 8)) break;
        uint64_t v = sp[i];
        if (v >= lo && v < hi) {
            PLog("fault:   stack+%03x %p", i * 8, (void *)v);
            shown++;
        }
    }
    return EXCEPTION_CONTINUE_SEARCH;
}
