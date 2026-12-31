/* ---- pumping the EADP hub on the server copy ----
   the client drives its online systems from the client realm
   update, which never runs once the copy hosts. so the hub
   never idles, and every queued rpc sits unsent. drive EA's
   own EadpHubServiceImpl_update from the game thread instead */
#define RVA_EADPSVC_VT     0x48e6038
#define RVA_EADPSVC_UPDATE 0x163b860
#define RVA_EADPHUB_VT     0x49ef910

typedef void (__attribute__((ms_abi)) *EadpUpdateFn)(void *);
static uint64_t g_eadpSvc;
static uint64_t g_eadpPumps;
static DWORD g_eadpLastScan;

/* the vtable value turns up in unrelated memory too, so
   require a hub at +0x18 whose own vtable is the image's */
static uint64_t EadpFindService(void) {
    uint64_t want = (uint64_t)ImgAddr(RVA_EADPSVC_VT);
    uint64_t hubVt = (uint64_t)ImgAddr(RVA_EADPHUB_VT);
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
                uint64_t hub = scan[i + 3];
                if (!hub || !CanReadNow((void *)hub, 8)) continue;
                if (*(uint64_t *)hub != hubVt) continue;
                return (uint64_t)&scan[i];
            }
        }
        if (next <= p) break;
        p = next;
    }
    return 0;
}

static void EadpHubPump(void) {
    /* Headless startup also needs transport progress while parked, before
       a match supplies any local realm updates. */
    if (!g_dsIsChild || (g_dsState != DS_LIVE &&
                        !(g_dsDiscoverNativeHub && g_eadpSvc))) return;
    if (!g_eadpSvc) {
        DWORD now = GetTickCount();
        if (now - g_eadpLastScan < 1000) return;
        g_eadpLastScan = now;
        g_eadpSvc = EadpFindService();
        if (!g_eadpSvc) return;
        PLog("eadp: pumping hub service %p, hub %p",
             (void *)g_eadpSvc, (void *)((uint64_t *)g_eadpSvc)[3]);
    }
    ((EadpUpdateFn)ImgAddr(RVA_EADPSVC_UPDATE))((void *)g_eadpSvc);
    g_eadpPumps++;
}

/* rpcsend <service> <url> [persona nucleus] | on | off | info
   a trigger for the function above, nothing more */
static void CmdRpcSend(Resp *r, const char *line) {
    char as[32] = {0}, us[160] = {0}, ps[32] = {0}, ns[32] = {0};
    sscanf(line, "%*s %31s %159s %31s %31s", as, us, ps, ns);
    if (strcmp(as, "info") == 0 || !as[0]) {
        if (g_dsDiscoverNativeHub)
            RAppend(r, "headless native context provider %p, hub service %p\n",
                    (void *)g_headlessRpcLower, (void *)g_eadpSvc);
        RAppend(r, "client context %p, %ld seen, copy %s\n",
                (void *)g_rpcClientCtx, (long)g_ctxSeen,
                g_ctxHave ? "held" : "none");
        if (g_ctxHave)
            RAppend(r, "  userIndex %u timeout %u metadata %u\n",
                    *(uint32_t *)(g_ctxCopy + CTX_USERIDX),
                    *(uint32_t *)(g_ctxCopy + CTX_TIMEOUT),
                    *(uint32_t *)(g_ctxCopy + CTX_MAPSIZE));
        RAppend(r, "persistence %p strong %u\n", (void *)g_persistCtrl,
                g_persistCtrl ? *(uint32_t *)(g_persistCtrl + 8) : 0);
        RAppend(r, "stub sending %s, sent=%llu failed=%llu\n",
                g_rpcOn ? "on" : "off",
                (unsigned long long)g_rpcSent,
                (unsigned long long)g_rpcFailed);
        RAppend(r, "usage: rpcsend <method> [persona nucleus] [category]\n");
        RAppend(r, "       rpcsend on | off\n");
        RAppend(r, "queued %ld, methods:", (long)(g_rpcQTail - g_rpcQHead));
        for (int i = 0; i < RPC_NMETHODS; i++)
            RAppend(r, " %s", RPC_METHODS[i].name);
        RAppend(r, "\n");
        return;
    }
    if (strcmp(as, "on") == 0 || strcmp(as, "off") == 0) {
        g_rpcOn = (as[0] == 'o' && as[1] == 'n');
        if (g_rpcOn) InstallCtxProbe();
        RAppend(r, "stub sending %s, service %p\n",
                g_rpcOn ? "on" : "off", (void *)g_rpcService);
        if (g_rpcOn && !g_rpcService)
            RAppend(r, "no service set, use: rpcsend svc <addr>\n");
        return;
    }
    if (strcmp(as, "svc") == 0) {
        g_rpcService = ParseHex(us);
        RAppend(r, "service %p\n", (void *)g_rpcService);
        return;
    }
    if (strcmp(as, "skip") == 0 || strcmp(as, "unskip") == 0) {
        int slot = us[0] ? atoi(us) : -1;
        if (slot < 0 || slot > 31) {
            RAppend(r, "usage: rpcsend skip|unskip <slot>\n");
            return;
        }
        if (as[0] == 's') g_rpcSkipMask |= 1u << slot;
        else g_rpcSkipMask &= ~(1u << slot);
        RAppend(r, "skip mask %08x\n", (unsigned)g_rpcSkipMask);
        return;
    }
    const RpcMethod *m = RpcMethodByName(as);
    if (!m) {
        RAppend(r, "unknown method %s\n", as);
        return;
    }
    LONG head = g_rpcQHead, tail = g_rpcQTail;
    if (tail - head >= RPC_QUEUE) {
        RAppend(r, "queue full\n");
        return;
    }
    RpcPending *p = &g_rpcQueue[tail % RPC_QUEUE];
    memset(p, 0, sizeof *p);
    p->method = m;
    if (us[0] && ps[0]) {
        *(uint64_t *)(p->args.players[0] + 0) = ParseHex(us);
        *(uint64_t *)(p->args.players[0] + 8) = ParseHex(ps);
        *(uint32_t *)(p->args.players[0] + 0x10) = 1;
        p->args.nplayers = 1;
    }
    if (ns[0]) {
        lstrcpynA(p->args.cats[0], ns, sizeof p->args.cats[0]);
        p->args.ncats = 1;
    }
    /* no provider future behind a manual send, so the promise
       stays empty and the response is only logged. the hub
       takes locks the game thread owns, hence the queue */
    MemoryBarrier();
    InterlockedExchange(&g_rpcQTail, tail + 1);
    RAppend(r, "%s handed to the game thread\n", m->url);
}

static void PersistArmFacade(uint32_t mask) {
    uint64_t vt = (uint64_t)ImgAddr(RVA_FACADE_VT);
    DWORD old;
    if (!VirtualProtect((void *)vt, 0x88, PAGE_READWRITE, &old)) {
        PLog("persist: facade VirtualProtect failed %lu",
             GetLastError());
        return;
    }
    g_fgAll = 0;
    g_fgMask = mask & 0x7ff;
    if (!g_evtReady) {
        for (int i = 0; i < 16; i++) FgMakeEvent(g_evt[i]);
        g_evtReady = 1;
    }
    for (int i = 0; i < FG_SLOTS; i++)
        g_fgVt[i] = (uint64_t)FG_HANDLERS[i];
    for (int i = 0; i < 16; i++)
        g_auxVt[i] = (uint64_t)FG_AUXH[i];
    g_fgObj[0] = (uint64_t)g_fgVt;
    g_auxObj[0] = (uint64_t)g_auxVt;
    if (!g_fgArmed) {
        g_fgSavedVt[0] = *(uint64_t *)(vt + 0x08);
        g_fgSavedVt[1] = *(uint64_t *)(vt + 0x10);
        g_fgSavedVt[2] = *(uint64_t *)(vt + 0x18);
    }
    *(uint64_t *)(vt + 0x08) = (uint64_t)&FgIsOnline;
    *(uint64_t *)(vt + 0x10) = (uint64_t)&FgGetStub;
    *(uint64_t *)(vt + 0x18) = (uint64_t)&FgGetAux;
    VirtualProtect((void *)vt, 0x88, old, &old);
    FlushInstructionCache(GetCurrentProcess(), (void *)vt, 0x88);
    g_fgArmed = 1;
    PLog("persist: facade armed, mask %03x", (unsigned)g_fgMask);
    /* the placeholder future only suits slots no row answers.
       the stat module reads a record vector out of it and dies,
       so sending is on from the moment the facade exists */
    if (!g_rpcOn) {
        g_rpcOn = 1;
        InstallCtxProbe();
        InstallStatsProbes();
        PLog("rpc: sending armed with the facade");
    }
}

static void CmdGateway(Resp *r, const char *line) {
    char as[16] = {0};
    sscanf(line, "%*s %15s", as);
    uint64_t vt = (uint64_t)ImgAddr(RVA_FACADE_VT);
    DWORD old;

    if (strcmp(as, "info") == 0) {
        RAppend(r, "armed=%d online=%d offline=%d\n", g_fgArmed,
                g_fgOnlineHits, g_fgOfflineHits);
        for (int i = 0; i < FG_SLOTS; i++)
            if (g_fgCalls[i])
                RAppend(r, "  stub +0x%02x calls=%llu lastreq=%p\n",
                        i * 8, (unsigned long long)g_fgCalls[i],
                        (void *)g_fgLastReq[i]);
        for (int i = 0; i < 16; i++)
            if (g_auxCalls[i])
                RAppend(r, "  aux  +0x%02x calls=%llu\n", i * 8,
                        (unsigned long long)g_auxCalls[i]);
        RAppend(r, "stub %p aux %p\n", (void *)g_fgObj,
                (void *)g_auxObj);
        RAppend(r, "events %p.. one per aux slot, alloc %p\n",
                (void *)g_evt[0], (void *)g_evt[0][7]);
        RAppend(r, "mode=%s mask=%03x\n",
                g_fgAll ? "all 11" : "mask", (unsigned)g_fgMask);
        for (int i = 0; i < 11; i++)
            if (g_fgGateHits[i])
                RAppend(r, "  gate[%d] %p hits=%llu\n", i,
                        (void *)ImgAddr(FG_GATES[i]),
                        (unsigned long long)g_fgGateHits[i]);

        for (int k = 0; k < g_fgOtherCount; k++)
            RAppend(r, "  other %p hits=%llu\n", (void *)g_fgOtherRa[k],
                    (unsigned long long)g_fgOtherHits[k]);
        return;
    }
    if (!VirtualProtect((void *)vt, 0x88, PAGE_READWRITE, &old)) {
        RAppend(r, "VirtualProtect failed %lu\n", GetLastError());
        return;
    }
    if (strcmp(as, "off") == 0) {
        if (g_fgArmed) {
            *(uint64_t *)(vt + 0x08) = g_fgSavedVt[0];
            *(uint64_t *)(vt + 0x10) = g_fgSavedVt[1];
            *(uint64_t *)(vt + 0x18) = g_fgSavedVt[2];
            g_fgArmed = 0;
        }
        VirtualProtect((void *)vt, 0x88, old, &old);
        RAppend(r, "facade vtable restored\n");
        return;
    }
    if (strcmp(as, "reset") == 0) {
        memset(g_fgCalls, 0, sizeof g_fgCalls);
        memset(g_auxCalls, 0, sizeof g_auxCalls);
        memset(g_fgGateHits, 0, sizeof g_fgGateHits);
        g_fgOnlineHits = 0;
        g_fgOfflineHits = 0;
        VirtualProtect((void *)vt, 0x88, old, &old);
        RAppend(r, "counters cleared, mask stays %03x\n",
                (unsigned)g_fgMask);
        return;
    }
    VirtualProtect((void *)vt, 0x88, old, &old);
    if (strcmp(as, "all") == 0) {
        PersistArmFacade(0x7ff);
        g_fgAll = 1;
    } else if (strcmp(as, "arm") == 0) {
        PersistArmFacade(g_fgMask);
    } else if (strcmp(as, "rebuild") == 0) {
        char bs[8] = {0};
        sscanf(line, "%*s %*s %7s", bs);
        g_evtRebuild = strcmp(bs, "on") == 0;
        RAppend(r, "per level event rebuild %s\n", g_evtRebuild ? "on" : "off");
        return;
    } else if (as[0]) {
        PersistArmFacade((uint32_t)ParseHex(as));
    } else {
        /* a bare gw used to re-arm with the default mask, which
           on a fresh copy dropped gates 9 and 10; it only reports */
        RAppend(r, "mask %03x armed=%d. gw info | arm | all | <hex>\n",
                (unsigned)g_fgMask, g_fgArmed);
        return;
    }
    RAppend(r, "facade %p: +8 gated, +0x10 stub, +0x18 aux\n",
            (void *)vt);
    RAppend(r, "stub %p aux %p, saved %p %p %p\n", (void *)g_fgObj,
            (void *)g_auxObj, (void *)g_fgSavedVt[0],
            (void *)g_fgSavedVt[1], (void *)g_fgSavedVt[2]);
    RAppend(r, "gates: rank %p stats %p. reload a level\n",
            (void *)ImgAddr(GATE_RANK), (void *)ImgAddr(GATE_STATS));
    PLog("gateway armed");
}

/* ClientRankModuleDataProviderOnlineImpl::getRankStatus keeps
   its stub at +0x10 and its retry policy provider at +0x18.
   both are real and their futures complete, so the server side
   can borrow them instead of fabricating one */
#define RVA_CLIENT_RANK 0x19c7f50
static uint64_t g_csProvider, g_csStub, g_csRetry;

static char g_csScratch[512];

static DWORD WINAPI CapRankThread(LPVOID param) {
    (void)param;
    /* the image section is not committed for the first seconds,
       so this waits for the bytes rather than guessing a delay */
    uint64_t at = 0;
    for (int i = 0; i < 600; i++) {
        Sleep(200);
        at = (uint64_t)ImgAddr(RVA_CLIENT_RANK);
        if (at && CanRead((void *)at, 16)) break;
        at = 0;
    }
    if (at == 0) {
        PLog("client rank capture: never became readable");
        return 0;
    }
    char cmd[64];
    Resp dummy = {g_csScratch, 0, (int)sizeof g_csScratch};
    /* wsprintfA has no %llx, so the halves are written apart */
    wsprintfA(cmd, "hook %lx%08lx 5", (unsigned long)(at >> 32),
              (unsigned long)(at & 0xffffffffu));
    BuildHook(&dummy, cmd);
    PLog("client rank capture: %s", g_csScratch);
    return 0;
}
