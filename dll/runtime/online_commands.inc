static void CmdStubInfo(Resp *r) {
    for (int i = 0; i < g_nhooks; i++) {
        if ((uint64_t)g_hooks[i].addr !=
            (uint64_t)ImgAddr(RVA_CLIENT_RANK))
            continue;
        uint8_t *stub = g_hooks[i].stub;
        uint64_t self = *(uint64_t *)(stub + HK_REGS[2].slot);
        RAppend(r, "provider %p calls=%llu\n", (void *)self,
                (unsigned long long)*(uint64_t *)(stub + HK_COUNT));
        if (self && CanRead((void *)self, 0x20)) {
            g_csProvider = self;
            g_csStub = *(uint64_t *)(self + 0x10);
            g_csRetry = *(uint64_t *)(self + 0x18);
            RAppend(r, "  stub  %p\n", (void *)g_csStub);
            RAppend(r, "  retry %p\n", (void *)g_csRetry);
            if (g_csStub && CanRead((void *)g_csStub, 8))
                RAppend(r, "  stub vtable %p\n",
                        (void *)*(uint64_t *)g_csStub);
        }
        return;
    }
    RAppend(r, "client rank provider not hooked\n");
}

/* slot +0x68 hands back a shared pointer, not the connection:
   callers read [X+8] as a control block and refcount it. giving
   them the raw object made them refcount static rdata and die */
#define SVC_CONN_FIELD 0x178
static uint64_t g_scPair[2], g_scCtrl[4], g_scCtrlVt[8];
static uint64_t g_scSavedOnline, g_scSavedConn;
static int g_scArmed;

static void __attribute__((ms_abi)) ScNoop(void *self) { (void)self; }

/* +0x180 is 0 on the menu services object and the client one.
   going online there blocks the game thread within seconds, so
   only the match server instance is answered online */
static int ScIsMatchServer(void *self) {
    if (self == NULL || !CanRead(self, SVC_IS_SERVER + 1)) return 0;
    return ((unsigned char *)self)[SVC_IS_SERVER] != 0;
}

static char __attribute__((ms_abi)) ScIsOnline(void *self) {
    if (!ScIsMatchServer(self)) return 0;
    return *(uint64_t *)((char *)self + SVC_CONN_FIELD) ? 1 : 0;
}

static void *__attribute__((ms_abi)) ScGetConn(void *self) {
    if (!ScIsMatchServer(self)) return NULL;
    uint64_t conn = *(uint64_t *)((char *)self + SVC_CONN_FIELD);
    if (conn == 0) return NULL;
    g_scPair[0] = conn;
    g_scPair[1] = (uint64_t)g_scCtrl;
    return g_scPair;
}

static void CmdSvcOnline(Resp *r, const char *line) {
    char as[16] = {0};
    sscanf(line, "%*s %15s", as);
    uint64_t vt = (uint64_t)ImgAddr(RVA_SVC_VTABLE);
    DWORD old;
    if (!VirtualProtect((void *)vt, 0x80, PAGE_READWRITE, &old)) {
        RAppend(r, "VirtualProtect failed %lu\n", GetLastError());
        return;
    }
    if (strcmp(as, "off") == 0) {
        if (g_scArmed) {
            *(uint64_t *)(vt + SVC_ISONLINE) = g_scSavedOnline;
            *(uint64_t *)(vt + SVC_CONN) = g_scSavedConn;
            g_scArmed = 0;
        }
        VirtualProtect((void *)vt, 0x80, old, &old);
        RAppend(r, "services vtable restored\n");
        return;
    }
    for (int i = 0; i < 8; i++) g_scCtrlVt[i] = (uint64_t)&ScNoop;
    g_scCtrl[0] = (uint64_t)g_scCtrlVt;
    /* strong and weak counts far from 1, so nothing is freed */
    ((uint32_t *)g_scCtrl)[2] = 0x40000000;
    ((uint32_t *)g_scCtrl)[3] = 0x40000000;
    if (!g_scArmed) {
        g_scSavedOnline = *(uint64_t *)(vt + SVC_ISONLINE);
        g_scSavedConn = *(uint64_t *)(vt + SVC_CONN);
    }
    *(uint64_t *)(vt + SVC_ISONLINE) = (uint64_t)&ScIsOnline;
    *(uint64_t *)(vt + SVC_CONN) = (uint64_t)&ScGetConn;
    VirtualProtect((void *)vt, 0x80, old, &old);
    FlushInstructionCache(GetCurrentProcess(), (void *)vt, 0x80);
    g_scArmed = 1;
    RAppend(r, "online only where +0x180 is set, conn = shared pair\n");
    RAppend(r, "pair %p ctrl %p, saved %p / %p\n", (void *)g_scPair,
            (void *)g_scCtrl, (void *)g_scSavedOnline,
            (void *)g_scSavedConn);
    PLog("svconline armed");
}

static void CmdMkOnline(Resp *r, const char *line) {
    char as[64] = {0};
    sscanf(line, "%*s %63s", as);
    int live = strcmp(as, "live") == 0;
    uint64_t retry = (as[0] && !live) ? ParseHex(as) : 0;
    for (int i = 0; i < 16; i++) {
        g_onStubVt[i] = (uint64_t)&OnNull;
        g_onConnVt[i] = (uint64_t)&OnNull;
    }
    for (int i = 0; i < 8; i++) {
        g_onHolderVt[i] = (uint64_t)&OnNull;
        g_onRetryVt[i] = (uint64_t)&OnNull;
    }
    g_onRetryVt[VT_SLOT_38] = (uint64_t)&OnRetry38;
    g_onRetry[0] = (uint64_t)g_onRetryVt;
    if (!retry) retry = (uint64_t)g_onRetry;
    g_onStubVt[VT_SLOT_28] = (uint64_t)&OnStub28;
    g_onStubVt[VT_SLOT_38] = (uint64_t)&OnStub38;
    g_onHolderVt[VT_SLOT_28] = (uint64_t)&OnGetStub;
    g_onStub[0] = (uint64_t)g_onStubVt;
    g_onHolder[0] = (uint64_t)g_onHolderVt;
    memset(g_onConn, 0, sizeof g_onConn);
    g_onConn[0] = (uint64_t)g_onConnVt;
    g_onConn[5] = retry;                      /* +0x28 retry policy */
    g_onConn[6] = (uint64_t)g_onHolder;       /* +0x30 gives the stub */
    g_onConn[11] = (uint64_t)g_onStub;        /* +0x58 */
    g_onConn[15] = (uint64_t)g_onStub;        /* +0x78 */

    uint64_t vt = (uint64_t)ImgAddr(RVA_SVC_VTABLE);
    DWORD old;
    if (!CanRead((void *)vt, 0x80) ||
        !VirtualProtect((void *)vt, 0x80, PAGE_READWRITE, &old)) {
        RAppend(r, "cannot write services vtable %p\n", (void *)vt);
        return;
    }
    if (!g_onArmed) {
        g_onSavedOnline = *(uint64_t *)(vt + SVC_ISONLINE);
        g_onSavedConn = *(uint64_t *)(vt + SVC_CONN);
    }
    *(uint64_t *)(vt + SVC_ISONLINE) = (uint64_t)&OnIsOnline;
    *(uint64_t *)(vt + SVC_CONN) = (uint64_t)&OnGetConn;
    VirtualProtect((void *)vt, 0x80, old, &old);
    FlushInstructionCache(GetCurrentProcess(), (void *)vt, 0x80);
    g_onArmed = 1;
    if (live) {
        RAppend(r, "live: online providers, known to wedge the load\n");
    } else if (!g_onBranchesOn) {
        g_onBranchesOn = 1;
        RAppend(r, "forced %d module branches to the offline side\n",
                OnBranches(1));
    }
    RAppend(r, "conn %p holder %p stub %p retry %p\n",
            (void *)g_onConn, (void *)g_onHolder, (void *)g_onStub,
            (void *)retry);
    RAppend(r, "services vtable %p: +8 and +0x68 patched\n", (void *)vt);
    RAppend(r, "saved %p / %p. reload a level to take effect\n",
            (void *)g_onSavedOnline, (void *)g_onSavedConn);
    PLog("mkonline armed, retry provider %p", (void *)retry);
}

static void CmdRmOnline(Resp *r) {
    if (!g_onArmed) { RAppend(r, "not armed\n"); return; }
    uint64_t vt = (uint64_t)ImgAddr(RVA_SVC_VTABLE);
    DWORD old;
    if (!VirtualProtect((void *)vt, 0x80, PAGE_READWRITE, &old)) {
        RAppend(r, "VirtualProtect failed %lu\n", GetLastError());
        return;
    }
    *(uint64_t *)(vt + SVC_ISONLINE) = g_onSavedOnline;
    *(uint64_t *)(vt + SVC_CONN) = g_onSavedConn;
    VirtualProtect((void *)vt, 0x80, old, &old);
    g_onArmed = 0;
    RAppend(r, "services vtable restored\n");
    if (g_onBranchesOn) {
        g_onBranchesOn = 0;
        RAppend(r, "restored %d module branches\n", OnBranches(0));
    }
}
