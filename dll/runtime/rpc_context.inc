/* ---- the send ----
   this is what the stub calls on the game thread. the repl
   command below is only a trigger for it, so the path under
   test is the same one the game uses */
static uint64_t g_rpcSent, g_rpcFailed;
static volatile uint64_t g_rpcClientCtx;
/* Standalone hosting owns an initialized native gateway. Its context
 * factory removes the dependency on observing a menu player's RPC. */
static uint64_t g_headlessRpcLower;

/* ---- the ClientContext ----
   RpcStream copies it by value, metadata map and all. its
   constructor is virtualized, so a copy is taken instead */
#define RVA_CTX_COPY  0x17e87d0
#define RVA_CTX_DTOR  0x17f84a0
/* the hook at the entry of RpcJob::initialize hands arg 7
   to CtxProbeHit, which runs EA's copy constructor while
   the game's own context is alive */
#define CTX_SIZE      0x68
/* layout per the RpcStream ctor FUN_141ea7ce0: weak hub +0,
   multimap +0x10 with root +0x20 and size +0x30, allocator
   +0x38, then userIndex, open timeout, options SharedPtr */
#define CTX_USERIDX   0x48
#define CTX_TIMEOUT   0x50
#define CTX_MAPSIZE   0x30
#define CTX_OPTIONS   0x58

typedef void *(__attribute__((ms_abi)) *CtxCopyFn)(void *, const void *);
typedef void (__attribute__((ms_abi)) *CtxDtorFn)(void *);

static CRITICAL_SECTION g_ctxCs;
static int g_ctxCsInit;
static uint8_t g_ctxCopy[CTX_SIZE] __attribute__((aligned(16)));
static uint8_t g_ctxLocal[CTX_SIZE] __attribute__((aligned(16)));
static int g_ctxHave;
static volatile LONG g_ctxSeen;

/* runs on whichever thread issues the game's own rpc, with
   the argument registers preserved by the trampoline */
static void __attribute__((ms_abi, force_align_arg_pointer))
CtxProbeHit(void *ctx) {
    if (!ctx || ctx == (void *)g_ctxLocal || !g_ctxCsInit) return;
    InterlockedIncrement(&g_ctxSeen);
    g_rpcClientCtx = (uint64_t)ctx;
    if (!TryEnterCriticalSection(&g_ctxCs)) return;
    if (g_ctxHave) ((CtxDtorFn)ImgAddr(RVA_CTX_DTOR))(g_ctxCopy);
    g_ctxHave = 0;
    ((CtxCopyFn)ImgAddr(RVA_CTX_COPY))(g_ctxCopy, ctx);
    g_ctxHave = 1;
    LeaveCriticalSection(&g_ctxCs);
}

/* the one install at facade arm time ran while the server hub
   was still being built and failed without a word on Windows:
   no context was ever captured, every server rpc was dropped and
   the joining player sat at the loading screen. the install is
   now retried from the tick until it takes */
static volatile int g_ctxProbeWanted;

static int InstallCtxProbe(void) {
    static int done, warned;
    static uint8_t *tr;
    if (done) return 1;
    g_ctxProbeWanted = 1;
    uint64_t site = (uint64_t)ImgAddr(RVA_JOB_INIT);
    if (!CanReadNow((void *)site, 5)) {
        if (!warned++)
            PLog("rpc: context probe site %p unreadable, retrying",
                 (void *)site);
        return 0;
    }
    if (!g_ctxCsInit) {
        InitializeCriticalSection(&g_ctxCs);
        g_ctxCsInit = 1;
    }
    /* E9 is a rel32 jump, so the trampoline has to land
       within 2GB of the site. a plain VirtualAlloc came back
       3.6GB away and the game jumped into nothing. kept across
       retries so a failed attempt leaks nothing */
    if (!tr) tr = AllocNear(site);
    if (!tr) {
        if (!warned++)
            PLog("rpc: context probe: no trampoline near %p, retrying",
                 (void *)site);
        return 0;
    }
    int64_t reach = (int64_t)tr - (int64_t)(site + 5);
    if (reach > 0x7FFF0000LL || reach < -0x7FFF0000LL) {
        PLog("rpc: trampoline %p too far from %p, refusing",
             tr, (void *)site);
        g_ctxProbeWanted = 0;
        return 0;
    }
    memset(tr, 0xCC, 0x100);
    int o = 0;
    /* push rcx rdx r8 r9 r10 r11 rax, then room for xmm0..3.
       entry rsp is 8 mod 16, minus 0x78 lands on 16 */
    static const uint8_t pushes[] = {
        0x51, 0x52, 0x41, 0x50, 0x41, 0x51, 0x41, 0x52,
        0x41, 0x53, 0x50, 0x48, 0x83, 0xEC, 0x40,
        0x0F, 0x11, 0x04, 0x24, 0x0F, 0x11, 0x4C, 0x24, 0x10,
        0x0F, 0x11, 0x54, 0x24, 0x20, 0x0F, 0x11, 0x5C, 0x24, 0x30,
    };
    memcpy(tr + o, pushes, sizeof pushes); o += sizeof pushes;
    /* mov rcx,[rsp+0xB0]: arg 7 sat at [rsp+0x38] on entry */
    tr[o++] = 0x48; tr[o++] = 0x8B; tr[o++] = 0x8C; tr[o++] = 0x24;
    { uint32_t d = 0x78 + 0x38; memcpy(tr + o, &d, 4); o += 4; }
    tr[o++] = 0x48; tr[o++] = 0x83; tr[o++] = 0xEC; tr[o++] = 0x20;
    tr[o++] = 0x48; tr[o++] = 0xB8;
    { void *fp = (void *)&CtxProbeHit; memcpy(tr + o, &fp, 8); o += 8; }
    tr[o++] = 0xFF; tr[o++] = 0xD0;
    tr[o++] = 0x48; tr[o++] = 0x83; tr[o++] = 0xC4; tr[o++] = 0x20;
    static const uint8_t pops[] = {
        0x0F, 0x10, 0x04, 0x24, 0x0F, 0x10, 0x4C, 0x24, 0x10,
        0x0F, 0x10, 0x54, 0x24, 0x20, 0x0F, 0x10, 0x5C, 0x24, 0x30,
        0x48, 0x83, 0xC4, 0x40,
        0x58, 0x41, 0x5B, 0x41, 0x5A, 0x41, 0x59, 0x41, 0x58,
        0x5A, 0x59,
    };
    memcpy(tr + o, pops, sizeof pops); o += sizeof pops;
    /* the stolen five bytes are mov [rsp+8],rbx, which needs
       the entry rsp, restored by now */
    memcpy(tr + o, (void *)site, 5); o += 5;
    tr[o++] = 0xFF; tr[o++] = 0x25;
    { uint32_t z = 0; memcpy(tr + o, &z, 4); o += 4; }
    { uint64_t back = site + 5; memcpy(tr + o, &back, 8); o += 8; }

    DWORD old;
    if (!VirtualProtect((void *)site, 16, PAGE_EXECUTE_READWRITE, &old)) {
        if (!warned++)
            PLog("rpc: context probe: VirtualProtect %p failed %lu, "
                 "retrying", (void *)site, GetLastError());
        return 0;
    }
    uint8_t jmp[5];
    jmp[0] = 0xE9;
    { int32_t rel = (int32_t)((int64_t)tr - (int64_t)(site + 5));
      memcpy(jmp + 1, &rel, 4); }
    memcpy((void *)site, jmp, 5);
    VirtualProtect((void *)site, 16, old, &old);
    FlushInstructionCache(GetCurrentProcess(), (void *)site, 16);
    done = 1;
    g_ctxProbeWanted = 0;
    PLog("rpc: context probe on %p, trampoline %p%s", (void *)site, tr,
         warned ? " (after retrying)" : "");
    return 1;
}

/* from the server tick: a probe that was asked for and has not
   gone in yet is tried again, four times a second at most */
static void CtxProbeRetry(void) {
    static DWORD last;
    if (!g_ctxProbeWanted) return;
    DWORD now = GetTickCount();
    if (now - last < 250) return;
    last = now;
    InstallCtxProbe();
}

/* ---- entry probes on the stats module ----
   the load result sometimes lands in a map node whose optional
   holds garbage, and the flush that follows frees it. these
   probes log every optional assignment and every store with
   its caller, so the order of events is read, not guessed */
typedef void (__attribute__((ms_abi)) *ProbeFn)(uint64_t, uint64_t,
                                                uint64_t, uint64_t);

static int InstallEntryProbe(uint32_t rva, int steal, void *handler,
                             const char *what) {
    uint64_t site = (uint64_t)ImgAddr(rva);
    if (!CanReadNow((void *)site, 16)) return 0;
    uint8_t *tr = AllocNear(site);
    if (!tr) return 0;
    int64_t reach = (int64_t)tr - (int64_t)(site + 5);
    if (reach > 0x7FFF0000LL || reach < -0x7FFF0000LL) return 0;
    memset(tr, 0xCC, 0x100);
    int o = 0;
    static const uint8_t pushes[] = {
        0x51, 0x52, 0x41, 0x50, 0x41, 0x51, 0x41, 0x52,
        0x41, 0x53, 0x50, 0x48, 0x83, 0xEC, 0x40,
        0x0F, 0x11, 0x04, 0x24, 0x0F, 0x11, 0x4C, 0x24, 0x10,
        0x0F, 0x11, 0x54, 0x24, 0x20, 0x0F, 0x11, 0x5C, 0x24, 0x30,
    };
    memcpy(tr + o, pushes, sizeof pushes); o += sizeof pushes;
    /* rcx, rdx, r8 as pushed, r9 = the return address */
    static const uint8_t loads[] = {
        0x48, 0x8B, 0x4C, 0x24, 0x70,
        0x48, 0x8B, 0x54, 0x24, 0x68,
        0x4C, 0x8B, 0x44, 0x24, 0x60,
        0x4C, 0x8B, 0x4C, 0x24, 0x78,
        0x48, 0x83, 0xEC, 0x20,
        0x48, 0xB8,
    };
    memcpy(tr + o, loads, sizeof loads); o += sizeof loads;
    memcpy(tr + o, &handler, 8); o += 8;
    tr[o++] = 0xFF; tr[o++] = 0xD0;
    tr[o++] = 0x48; tr[o++] = 0x83; tr[o++] = 0xC4; tr[o++] = 0x20;
    static const uint8_t pops[] = {
        0x0F, 0x10, 0x04, 0x24, 0x0F, 0x10, 0x4C, 0x24, 0x10,
        0x0F, 0x10, 0x54, 0x24, 0x20, 0x0F, 0x10, 0x5C, 0x24, 0x30,
        0x48, 0x83, 0xC4, 0x40,
        0x58, 0x41, 0x5B, 0x41, 0x5A, 0x41, 0x59, 0x41, 0x58,
        0x5A, 0x59,
    };
    memcpy(tr + o, pops, sizeof pops); o += sizeof pops;
    memcpy(tr + o, (void *)site, (size_t)steal); o += steal;
    tr[o++] = 0xFF; tr[o++] = 0x25;
    { uint32_t z = 0; memcpy(tr + o, &z, 4); o += 4; }
    { uint64_t back = site + (uint64_t)steal; memcpy(tr + o, &back, 8);
      o += 8; }
    DWORD old;
    if (!VirtualProtect((void *)site, 16, PAGE_EXECUTE_READWRITE, &old))
        return 0;
    uint8_t jmp[16];
    memset(jmp, 0x90, sizeof jmp);
    jmp[0] = 0xE9;
    { int32_t rel = (int32_t)((int64_t)tr - (int64_t)(site + 5));
      memcpy(jmp + 1, &rel, 4); }
    memcpy((void *)site, jmp, (size_t)steal);
    VirtualProtect((void *)site, 16, old, &old);
    FlushInstructionCache(GetCurrentProcess(), (void *)site, 16);
    PLog("probe: %s at %p, trampoline %p", what, (void *)site, tr);
    return 1;
}

/* FUN_141B39D80(optional *dst, optional *src): the node side is
   {begin, end, cap, alloc, has}, the value side the same */
static void __attribute__((ms_abi, force_align_arg_pointer))
StatsOptProbe(uint64_t dst, uint64_t src, uint64_t r8, uint64_t ret) {
    (void)r8;
    uint64_t d[5] = {0}, s[5] = {0};
    if (dst && CanReadNow((void *)dst, 0x28)) memcpy(d, (void *)dst, 0x28);
    if (src && CanReadNow((void *)src, 0x28)) memcpy(s, (void *)src, 0x28);
    PLog("probe: optional assign from %p: node %p {has %d begin %p end %p "
         "cap %p} <- value %p {has %d begin %p end %p}",
         (void *)ret, (void *)dst, (int)(d[4] & 0xff), (void *)d[0],
         (void *)d[1], (void *)d[2], (void *)src, (int)(s[4] & 0xff),
         (void *)s[0], (void *)s[1]);
}

/* FUN_141B3BF60(result *value, functor *f): the functor storage
   carries the module at 0x20, the key at 0x28 and idx at 0x48 */
static void __attribute__((ms_abi, force_align_arg_pointer))
StatsStoreProbe(uint64_t value, uint64_t functor, uint64_t r8,
                uint64_t ret) {
    (void)r8;
    uint64_t tag = 0, beg = 0, end = 0, st = 0, mod = 0;
    int idx = -1;
    if (value && CanReadNow((void *)value, 0x30)) {
        tag = *(uint64_t *)value;
        beg = *(uint64_t *)(value + 8);
        end = *(uint64_t *)(value + 0x10);
    }
    if (functor && CanReadNow((void *)functor, 8)) st = *(uint64_t *)functor;
    if (st && CanReadNow((void *)st, 0x58)) {
        mod = *(uint64_t *)(st + 0x20);
        idx = *(int *)(st + 0x48);
    }
    PLog("probe: store from %p: value %p tag %llu begin %p end %p, module "
         "%p idx %d", (void *)ret, (void *)value, (unsigned long long)tag,
         (void *)beg, (void *)end, (void *)mod, idx);
}

#define RVA_STATS_OPT_ASSIGN 0x1b3a070
#define RVA_STATS_STORE      0x1b3c250
static void InstallStatsProbes(void) {
    static int done;
    if (done) return;
    done = 1;
    InstallEntryProbe(RVA_STATS_OPT_ASSIGN, 6, (void *)&StatsOptProbe,
                      "stats optional assign");
    InstallEntryProbe(RVA_STATS_STORE, 5, (void *)&StatsStoreProbe,
                      "stats store");
}

/* the rank service moves every launch, so find it rather than
   making someone paste the address back in each time. any
   object carrying the vtable with a live context and network
   handler will do, they all share one handler */
#define RVA_RANKSVC_VT 0x4f9a7d0

static uint64_t RpcFindService(void) {
    if (g_rpcService && CanReadNow((void *)g_rpcService, 0x20) &&
        *(uint64_t *)g_rpcService == (uint64_t)ImgAddr(RVA_RANKSVC_VT))
        return g_rpcService;
    /* Headless startup explicitly constructs its native service. There is
       no menu request to construct one elsewhere in the process. */
    if (g_dsDiscoverNativeHub) return 0;
    uint64_t want = (uint64_t)ImgAddr(RVA_RANKSVC_VT);
    MEMORY_BASIC_INFORMATION mbi;
    uint8_t *p = 0;
    while (VirtualQuery(p, &mbi, sizeof mbi) == sizeof mbi) {
        uint8_t *next = (uint8_t *)mbi.BaseAddress + mbi.RegionSize;
        if (mbi.State == MEM_COMMIT &&
            (mbi.Protect == PAGE_READWRITE ||
             mbi.Protect == PAGE_EXECUTE_READWRITE) &&
            mbi.RegionSize <= 0x40000000) {
            uint64_t *scan = (uint64_t *)mbi.BaseAddress;
            size_t count = mbi.RegionSize / 8;
            for (size_t i = 0; i + 4 < count; i++) {
                if (scan[i] != want) continue;
                /* the vtable value turns up in plenty of
                   memory that is not a service. demand a
                   context whose own vtable lives in the
                   image, and a network handler beside it */
                uint64_t ctx = scan[i + 1], net = scan[i + 2];
                if (!ctx || !net) continue;
                if (!CanReadNow((void *)ctx, 8)) continue;
                if (!CanReadNow((void *)net, 8)) continue;
                uint64_t cvt = *(uint64_t *)ctx;
                if (cvt < (uint64_t)g_imageBase ||
                    cvt >= (uint64_t)g_imageBase + g_imageSize)
                    continue;
                if (!CanReadNow((void *)cvt, 0x48)) continue;
                if (!*(uint64_t *)(cvt + 0x40)) continue;
                g_rpcService = (uint64_t)&scan[i];
                PLog("rpc: service %p ctx %p net %p",
                     (void *)g_rpcService, (void *)ctx, (void *)net);
                return g_rpcService;
            }
        }
        if (next <= p) break;
        p = next;
    }
    return 0;
}
