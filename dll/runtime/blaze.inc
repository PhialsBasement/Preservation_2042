static DWORD WINAPI DsWatchdogThread(LPVOID param) {
    (void)param;
    uint64_t last = 0;
    int still = 0;
    for (;;) {
        Sleep(500);
        uint64_t now = g_dsTicks;
        if (now != last) { last = now; still = 0; continue; }
        if (!g_dsTickTid || g_dsState < DS_CREATE) continue;
        if (++still < 8 || g_dsWatchFired) continue;
        g_dsWatchFired = 1;
        PLog("blaze: watchdog: no tick for 4s, state %s",
             DS_NAMES[g_dsState]);
        DsDumpThread(g_dsTickTid, 24);
    }
    return 0;
}

static void __attribute__((ms_abi))
DsVerbCb(Functor *f, uint32_t err, uint32_t job, uint64_t game) {
    (void)f; (void)game;
    g_dsLastErr = err;
    PLog("blaze: verb cb err=%08x job=%u", err, job);
}

static int DsReadable(const void *p, size_t n);
static void CtxProbeRetry(void);
static int EadpHeadlessStartup(void);
static uint64_t *volatile g_dsHubSlot;
static int g_dsDiscoverNativeHub;

/* the slot and hub are fresh heap: a stale range cache failed
   this once and the copy never logged in, so it retries */
static int DsTakeHub(uint64_t *slot) {
    if (g_dsClientHub) return 1;
    if (!slot || !DsReadable(slot, 8) || !*slot) return 0;
    if (!DsReadable((void *)*slot, 0xc90)) return 0;
    if (*(uint64_t *)(*slot + 0xbd8) != ImgAddr(0x4846cd0)) return 0;
    g_dsClientHub = *slot;
    PLog("blaze: client hub %p", (void *)g_dsClientHub);
    return 1;
}

/* pass-through: only learns the client's hub from the login */
static void __attribute__((ms_abi))
DsAuthCodeHook(void *state, const char *code, const char *product,
               uint64_t x) {
    /* state+0x38 -> LoginManager's hub pointer slot */
    uint64_t *slot = *(uint64_t **)((uint8_t *)state + 0x38);
    if (slot) g_dsHubSlot = slot;
    DsTakeHub(slot);
    PLog("blaze: player login seen, client hub %p", (void *)g_dsClientHub);
    ((AuthCodeFn)ImgAddr(RVA_AUTHCODE_REAL))(state, code, product, x);
}

/* 1 patched, 0 code not present yet, -1 unexpected bytes */
static int DsPatchThunk(uint64_t rva, uint64_t realRva, void *target,
                        const char *what) {
    uint8_t *thunk = (uint8_t *)ImgAddr(rva);
    if (!CanRead(thunk, 5) || thunk[0] != 0xE9) return 0;
    int32_t rel;
    memcpy(&rel, thunk + 1, 4);
    uint64_t dest = (uint64_t)thunk + 5 + (int64_t)rel;
    if (dest != ImgAddr(realRva)) {
        PLog("blaze: %s thunk %p goes to %p, expected %p", what, thunk,
             (void *)dest, (void *)ImgAddr(realRva));
        return -1;
    }
    uint8_t *stub = AllocNear((uint64_t)thunk);
    if (!stub) { PLog("blaze: %s alloc near failed", what); return -1; }
    stub[0] = 0xFF; stub[1] = 0x25;
    memset(stub + 2, 0, 4);
    memcpy(stub + 6, &target, 8);
    int32_t d32 = (int32_t)((int64_t)stub - (int64_t)(thunk + 5));
    DWORD old;
    VirtualProtect(thunk, 5, PAGE_EXECUTE_READWRITE, &old);
    thunk[0] = 0xE9;
    memcpy(thunk + 1, &d32, 4);
    VirtualProtect(thunk, 5, old, &old);
    FlushInstructionCache(GetCurrentProcess(), thunk, 5);
    PLog("blaze: %s thunk %p -> %p", what, thunk, target);
    return 1;
}

/* the new server and its engine are fresh heap objects: a stale
   range cache reported them unreadable until a REPL command
   refreshed it, which is why the copy sat at loading until asked */
static uint32_t DsServerLoadState(void) {
    uint64_t creator = ServerCreator();
    if (!creator) return 0xffffffff;
    uint64_t server = *(uint64_t *)(creator + 0x100);
    if (!server || !DsReadable((void *)server, 0x100)) return 0xffffffff;
    uint64_t eng = *(uint64_t *)(server + 0xc0);
    if (!eng || !DsReadable((void *)eng, 0x3980)) return 0xffffffff;
    return *(uint32_t *)(eng + 0x3978);
}

/* a load in progress: a loader exists, no world does, or the
   engine is short of its loaded state */
static int DsServerBusy(void) {
    uint64_t creator = ServerCreator();
    uint64_t server = creator ? *(uint64_t *)(creator + 0x100) : 0;
    if (!server || !DsReadable((void *)server, 0x100)) return 1;
    return *(uint64_t *)(server + 0xe8) || !*(uint64_t *)(server + 0x70) ||
           DsServerLoadState() != LOADER_DONE;
}

/* the level path the server object is running */
static int DsServerLevel(char *out, size_t max) {
    out[0] = 0;
    uint64_t creator = ServerCreator();
    if (!creator) return 0;
    uint64_t server = *(uint64_t *)(creator + 0x100);
    if (!server || !DsReadable((void *)server, 0x190)) return 0;
    const char *path = *(const char **)(server + SERVER_LEVELSETUP + 0x10);
    if (!path || !DsReadable(path, 8)) return 0;
    lstrcpynA(out, path, (int)max);
    return out[0] != 0;
}

/* the server sometimes never leaves the startup level after a
   hostlocal: no loader appears and the engine's heartbeat kills
   the process two minutes later. the load is reissued instead */
static DWORD g_dsLoadStartTick;
static int g_dsLoadRetries;
#define DS_LOAD_STALL_MS 15000

/* hostlocal is proven from its own thread, so keep it there */
static DWORD WINAPI DsLoadThread(LPVOID param) {
    (void)param;
    ArenaServerPrepare(g_dsLevel, g_dsIncl);
    if (NativeArmed()) {
        /* no client to walk through its states: the server's own
           tick creates it, or hands a running one its next level */
        int hosted = NativeHost(g_dsLevel, g_dsIncl);
        g_dsLoadStartTick = GetTickCount();
        g_dsState = hosted ? DS_LOADING : DS_OFF;
        if (!hosted) PLog("blaze: native host failed, stop");
        return 0;
    }
    char line[512];
    /* dedicated unless BF2042_COPY_DEDICATED=0: in dedicated
       mode the server's sim timing may expect to own the loop */
    char dv[8] = {0};
    CfgGet("BF2042_COPY_DEDICATED", dv, sizeof dv);
    snprintf(line, sizeof line, "hostlocal %s %s retail noconnect%s",
             g_dsLevel, g_dsIncl, dv[0] == '0' ? "" : " dedicated");
    Resp rr;
    RInit(&rr);
    CmdHostLocal(&rr, line);
    PLog("blaze: %s\n%.*s", line, rr.len, rr.buf);
    RFree(&rr);
    g_dsLoadStartTick = GetTickCount();
    g_dsState = DS_LOADING;
    return 0;
}

/* bf2042_reset.txt in the game folder: two lines, written by the
   emulator right before it pushes the reset */
static int DsReadRecipe(void) {
    FILE *f = NULL;
    for (int i = 0; i < 20 && !f; i++) {
        f = fopen("bf2042_reset.txt", "r");
        if (!f) Sleep(100);
    }
    if (!f) return 0;
    char lvl[256] = "", incl[192] = "";
    int ok = fgets(lvl, sizeof lvl, f) && fgets(incl, sizeof incl, f);
    fclose(f);
    if (!ok) return 0;
    lvl[strcspn(lvl, "\r\n")] = 0;
    incl[strcspn(incl, "\r\n")] = 0;
    if (!lvl[0] || !incl[0]) return 0;
    lstrcpynA(g_dsLevel, lvl, sizeof g_dsLevel);
    lstrcpynA(g_dsIncl, incl, sizeof g_dsIncl);
    return 1;
}

static void DsFunctor(Functor *f, void *invoke) {
    f->invoke = invoke; f->obj = NULL; f->fn = NULL; f->adj = 0;
}

static int DsReadable(const void *p, size_t n);

static uint64_t DsServerPeer(void) {
    uint64_t creator = ServerCreator();
    if (!creator) return 0;
    uint64_t server = *(uint64_t *)(creator + 0x100);
    if (!server || !DsReadable((void *)server, 0x190)) return 0;
    uint64_t peer = *(uint64_t *)(server + SERVER_PEER);
    if (!peer || !DsReadable((void *)peer, 0x4500)) return 0;
    return peer;
}

static void DsArmDiagnostics(int child);

/* the arena stream's announce names it "<undefined>" when its
   name is empty, as it is on client data; EA's server sends
   GameArenaStream, which the joining client waits 10s for */
#define RVA_UNDEFINED_NAME 0x47bb898
static void DsNameArenaStream(void) {
    static const char want[16] = "GameArenaStream";
    static const char orig[16] = "<undefined>";
    uint8_t *at = (uint8_t *)ImgAddr(RVA_UNDEFINED_NAME);
    if (memcmp(at, want, 16) == 0) return;
    if (memcmp(at, orig, 16) != 0) {
        PLog("arena stream: unexpected bytes at %p, left alone", at);
        return;
    }
    DWORD old;
    if (!VirtualProtect(at, 16, PAGE_READWRITE, &old)) {
        PLog("arena stream: VirtualProtect failed %lu", GetLastError());
        return;
    }
    memcpy(at, want, 16);
    VirtualProtect(at, 16, old, &old);
    PLog("arena stream: announce renamed to GameArenaStream");
}

#define SERVER_LOADING_DONE 0xe4

/* the server waits for its local client to finish loading
   before serving joiners; the copy's client never will */
static int DsSetLoadingDone(void) {
    uint64_t creator = ServerCreator();
    if (!creator) return 0;
    uint64_t server = *(uint64_t *)(creator + 0x100);
    if (!server || !DsReadable((void *)server, 0x100)) return 0;
    uint8_t *flag = (uint8_t *)server + SERVER_LOADING_DONE;
    if (!*flag) {
        *flag = 1;
        PLog("blaze: server %p loading-done flag set", (void *)server);
    }
    return 1;
}

/* EA's server built a DirtySockSocketManager and the engine's
   peer used it. the local host path built a plain one; swap */
static int DsInstallSockMgr(void) {
    if (g_dsSockMgr) return 1;
    uint64_t peer = DsServerPeer();
    if (!peer) { PLog("blaze: sockmgr: no server peer yet"); return 0; }
    uint64_t arena = *(uint64_t *)ImgAddr(RVA_ARENA_CLIENT);
    void *mem = (void *)((MsgAlloc)ImgAddr(RVA_MSG_ALLOC))(DSSM_SIZE, arena);
    if (!mem) { PLog("blaze: sockmgr: alloc failed"); return 0; }
    memset(mem, 0, DSSM_SIZE);
    ((DssmCtorFn)ImgAddr(RVA_DSSM_CTOR))(mem, arena, DSSM_PACKET);
    g_dsOldSockMgr = *(void **)(peer + PEER_SOCKMGR);
    *(void **)(peer + PEER_SOCKMGR) = mem;
    g_dsSockMgr = mem;
    PLog("blaze: sockmgr: DirtySock %p on peer %p, replaced %p", mem,
         (void *)peer, g_dsOldSockMgr);
    void *sock = ((DssmListenFn)ImgAddr(RVA_DSSM_LISTEN))(mem, "", 0);
    if (!sock) { PLog("blaze: sockmgr: listen gave no socket"); return 1; }
    void *raw = *(void **)(peer + PEER_SOCKET);
    *(void **)(peer + PEER_SOCKET) = sock;
    PLog("blaze: sockmgr: peer socket %p replaced raw %p", sock, raw);
    return 1;
}

/* bf2042_link.txt: one "gameId playerId slot" per active link,
   written by the emulator on the server's own mesh report */
static void DsWireLinks(uint64_t hub, uint64_t game) {
    FILE *f = fopen("bf2042_link.txt", "r");
    if (!f) return;
    char line[128];
    int index = 0;
    while (fgets(line, sizeof line, f)) {
        if (index++ < g_dsLinksWired) continue;
        unsigned long long gid = 0, pid = 0;
        unsigned slot = 0;
        if (sscanf(line, "%llu %llu %u", &gid, &pid, &slot) != 3) continue;
        g_dsLinksWired++;
        if (!g_dsSockMgr && !DsInstallSockMgr()) continue;
        uint64_t api = *(uint64_t *)(hub + HUB_GMAPI);
        uint64_t adapter = api ? *(uint64_t *)(api + API_ADAPTER) : 0;
        void *connApi = adapter ? ((AdapterConnApiFn)ImgAddr(
            RVA_ADAPTER_CONNAPI))(adapter, game + GAME_MESH) : NULL;
        if (!connApi) { PLog("blaze: link: no ConnApi for game"); continue; }
        if (g_dsConnApi != connApi) {
            ((DssmAddApiFn)ImgAddr(RVA_DSSM_ADDAPI))(g_dsSockMgr, connApi);
            ((DssmSetHandleFn)ImgAddr(RVA_DSSM_SETHANDLE))(g_dsSockMgr, gid);
            g_dsConnApi = connApi;
            PLog("blaze: link: sockmgr bound to ConnApi %p, handle %llu",
                 connApi, gid);
        }
        uint8_t *list = (uint8_t *)((ConnApiListFn)ImgAddr(
            RVA_CONNAPI_LIST))(connApi);
        int max = list ? *(int32_t *)(list + 4) : 0;
        if (!list || (int)slot >= max) {
            PLog("blaze: link: slot %u outside client list (%d)", slot, max);
            continue;
        }
        void *client = list + CONNAPI_CLIENTS_AT + slot * CONNAPI_CLIENT_SIZE;
        uint8_t addr[SOCKADDR_SIZE];
        memset(addr, 0, sizeof addr);
        *(uint64_t *)addr = gid;
        *(uint64_t *)(addr + 8) = pid;
        addr[SOCKADDR_KIND] = SOCKADDR_BLAZE;
        ((DssmAddConnFn)ImgAddr(RVA_DSSM_ADDCONN))(g_dsSockMgr, addr,
                                                     connApi, client);
        PLog("blaze: link: player %llu wired on slot %u (client %p, id %u)",
             pid, slot, client, *(uint32_t *)client);
    }
    fclose(f);
}

/* fresh heap objects are outside the cached ranges at first */
static int DsReadable(const void *p, size_t n) {
    static volatile ULONGLONG last;
    if (CanRead(p, n)) return 1;
    /* a full map walk is costly under Wine; a miss within
       100 ms of the last walk is taken as a real miss */
    ULONGLONG now = GetTickCount64();
    if (now - last < 100) return 0;
    last = now;
    RefreshRanges();
    return CanRead(p, n);
}

/* the server's game time grows a fixed 1/45 s per frame (measured
   3.75x real time at 164 fps), so the copy must run exactly 45
   frames a second; runs once per frame from the tick hook */
static void DsPaceFrame(void) {
    static LARGE_INTEGER freq, next;
    LARGE_INTEGER now;
    if (!freq.QuadPart) QueryPerformanceFrequency(&freq);
    QueryPerformanceCounter(&now);
    LONGLONG period = freq.QuadPart / 45;
    if (!next.QuadPart || now.QuadPart - next.QuadPart > period)
        next.QuadPart = now.QuadPart;
    LONGLONG wait = next.QuadPart - now.QuadPart;
    if (wait > 0) {
        DWORD ms = (DWORD)(wait * 1000 / freq.QuadPart);
        if (ms > 1) Sleep(ms - 1);
        do QueryPerformanceCounter(&now); while (now.QuadPart < next.QuadPart);
    }
    next.QuadPart += period;
}

static void DsTick(void) {
    /* one functor per request kind: the SDK keeps the pointer for
       the life of the request, so none may be reused in flight */
    static Functor cbConnect, cbCreate, cbPark, cbInit, cbStart;
    static uint32_t job;
    if (NativeArmed()) NativeFrame(DsPaceFrame);
    else DsPaceFrame();
    g_dsTickTid = GetCurrentThreadId();
    g_dsTicks++;
    CtxProbeRetry();
    DsHeadlessAckFn ack =
        (DsHeadlessAckFn)ImgAddr(RVA_HEADLESS_SHUTDOWN_ACK);
    uint64_t acknowledged = NativeArmed() ? NativeShutdownAck(ack) :
        DsHeadlessShutdownAck(g_dsDiscoverNativeHub, ack);
    if (acknowledged)
        PLog("blaze: headless old server %p unload acknowledged",
             (void *)acknowledged);
    /* idle first: callbacks fire inside it and set the game */
    if (g_dsHub) ((HubIdleFn)ImgAddr(RVA_HUB_IDLE))(g_dsHub);
    g_dsTicks++;
    uint64_t hub = g_dsHub, game = g_dsGame;
    if (g_dsDestroyed && g_dsState >= DS_PARK) {
        /* the game destroyed itself. its players were sent back
           to the menu by the backend, so start over at createGame
           and rejoin the pool with a fresh game */
        InterlockedExchange(&g_dsDestroyed, 0);
        PLog("blaze: game %p destroyed itself in state %s, creating a "
             "new one", (void *)game, DS_NAMES[g_dsState]);
        g_dsGame = 0;
        g_dsResetPending = 0;
        g_dsSockMgr = NULL;
        g_dsOldSockMgr = NULL;
        g_dsLinksWired = 0;
        g_dsConnApi = NULL;
        g_dsState = DS_CREATE;
        return;
    }
    if (g_dsState >= DS_PARK && (!game || !DsReadable((void *)game, 0x800))) {
        PLog("blaze: state %s with no readable game %p, stop",
             DS_NAMES[g_dsState], (void *)game);
        g_dsState = DS_OFF;
        return;
    }
    if (g_dsState == DS_LOAD || g_dsState == DS_LOADING) ArenaServerGuard();
    else if (g_swapState) {
        char running[256];
        DsServerLevel(running, sizeof running);
        SwapStep(DsServerBusy(), running);
        if (!g_swapState) DsSetLoadingDone();
    }
    switch (g_dsState) {
    case DS_WAIT_CLIENT:
        if (!g_dsClientHub && g_dsDiscoverNativeHub) {
            uint64_t native = DsDiscoverClientHub();
            if (native && DsTakeHub(&native))
                PLog("blaze: native client Hub/API ready; player login not required");
        }
        if (!g_dsClientHub && g_dsHubSlot) DsTakeHub(g_dsHubSlot);
        if (g_dsClientHub) g_dsState = DS_INIT_HUB;
        return;
    case DS_INIT_HUB: {
        uint64_t src = g_dsClientHub + HUB_INIT_COPY;
        if (!DsReadable((void *)src, INIT_SIZE)) return;
        memcpy(g_dsInit, (void *)src, INIT_SIZE);
        *(uint32_t *)(g_dsInit + INIT_CLIENTTYPE) = CLIENT_DEDICATED;
        if (g_dsGamePort > 0 && g_dsGamePort < 65536)
            *(uint16_t *)(g_dsInit + INIT_GAMEPORT) = (uint16_t)g_dsGamePort;
        PLog("blaze: server hub game port %u (client's %u)",
             *(uint16_t *)(g_dsInit + INIT_GAMEPORT),
             *(uint16_t *)(src + INIT_GAMEPORT));
        void *alloc = *(void **)ImgAddr(RVA_ALLOC_TABLE);
        uint64_t out = 0;
        g_dsState = DS_OFF;
        uint64_t rc = ((HubInitFn)ImgAddr(RVA_HUB_INIT_REAL))(
            &out, g_dsInit, alloc, NULL, NULL, NULL, NULL);
        PLog("blaze: server hub init rc=%08x hub=%p (client hub %p)",
             (uint32_t)rc, (void *)out, (void *)g_dsClientHub);
        if ((uint32_t)rc != 0 || !out) return;
        g_dsHub = out;
        if (g_persistAuto) {
            PersistArmServices(out);
            PersistArmFacade(PERSIST_MASK);
        }
        g_dsState = DS_CREATE_API;
        return;
    }
    case DS_CREATE_API: {
        /* GameManagerApiParams copied off the client's own API */
        static uint8_t params[API_PARAMS_SIZE];
        if (!DsReadable((void *)hub, 0xc90)) return;
        uint64_t apiC = *(uint64_t *)(g_dsClientHub + HUB_GMAPI);
        if (!apiC || !DsReadable((void *)apiC, 0x80)) {
            PLog("blaze: client has no GameManagerAPI yet");
            return;
        }
        /* the server gets its own ConnApiAdapter: the client's
           config with demangler and voip off, as EA's server did */
        uint64_t adapterC = *(uint64_t *)(apiC + API_ADAPTER);
        if (!adapterC || !DsReadable((void *)adapterC, ADAPTER_SIZE)) return;
        uint8_t cfg[ADAPTER_CFG_SIZE];
        memcpy(cfg, (void *)(adapterC + ADAPTER_CONFIG), ADAPTER_CFG_SIZE);
        cfg[CFG_DEMANGLER] = 0;
        cfg[CFG_VOIP] = 0;
        void *alloc = *(void **)ImgAddr(RVA_ALLOC_TABLE);
        g_dsState = DS_OFF;
        void *mem = ((AllocFn)(*(void ***)alloc)[2])(alloc, ADAPTER_SIZE, 0, 1);
        if (!mem) { PLog("blaze: adapter alloc failed"); return; }
        memset(mem, 0, ADAPTER_SIZE);
        ((AdapterCtorFn)ImgAddr(RVA_ADAPTER_CTOR))(mem, cfg);
        *(void **)params = mem;
        memcpy(params + 8, (void *)(apiC + API_PARAMS_COPY),
               API_PARAMS_SIZE - 8);
        ((CreateApiFn)ImgAddr(RVA_GM_CREATEAPI))(hub, params, NULL, NULL);
        uint64_t api = *(uint64_t *)(hub + HUB_GMAPI);
        PLog("blaze: server GameManagerAPI %p adapter %p (client api %p "
             "adapter %p)", (void *)api, mem, (void *)apiC, (void *)adapterC);
        if (!api) return;
        g_dsState = DS_CONNECT;
        return;
    }
    case DS_CONNECT: {
        if (!DsReadable((void *)hub, 0xc90)) return;
        uint64_t cm = *(uint64_t *)(hub + HUB_CONNMGR);
        if (!cm) { PLog("blaze: server hub has no connmgr"); g_dsState = DS_OFF; return; }
        if (!DsReadable((void *)cm, 0x1960)) return;
        DsFunctor(&cbConnect, (void *)&DsVerbCb);
        g_dsState = DS_WAIT_CONNECT;
        uint64_t rc = ((BlazeConnectFn)ImgAddr(RVA_CONN_CONNECT))(cm, &cbConnect, 0);
        PLog("blaze: server hub connect rc=%llu connmgr %p",
             (unsigned long long)rc, (void *)cm);
        return;
    }
    case DS_WAIT_CONNECT: {
        uint64_t cm = *(uint64_t *)(hub + HUB_CONNMGR);
        if (!*(uint8_t *)(cm + CONNMGR_READY)) return;
        PLog("blaze: server hub connected");
        g_dsState = DS_LOGIN;
        return;
    }
    case DS_LOGIN: {
        uint64_t lms = *(uint64_t *)(hub + HUB_LOGINMGRS);
        uint64_t lm = lms && DsReadable((void *)lms, 8) ? *(uint64_t *)lms : 0;
        if (!lm) { PLog("blaze: server hub has no LoginManager"); g_dsState = DS_OFF; return; }
        if (!DsReadable((void *)lm, 0x100)) return;
        void **vt = *(void ***)lm;
        PLog("blaze: trusted login as %s via LoginManager %p slot %d",
             g_dsName, (void *)lm, LM_TRUSTED_SLOT);
        g_dsState = DS_WAIT_LOGIN;
        ((TrustedFn)vt[LM_TRUSTED_SLOT])((void *)lm, "server", g_dsName,
                                         "dedicatedServer");
        return;
    }
    case DS_WAIT_LOGIN: {
        if (!hub || !DsReadable((void *)hub, 0xc90)) return;
        uint64_t um = *(uint64_t *)(hub + HUB_USERMGR);
        if (!um || !DsReadable((void *)um, 0x320)) return;
        uint64_t arr = *(uint64_t *)(um + USERMGR_LOCALS);
        if (!arr || !DsReadable((void *)arr, 8) || !*(uint64_t *)arr) return;
        /* A player may join as soon as we enter the pool. Bring up the
         * native persistence transport first, without a menu login. */
        if (g_dsDiscoverNativeHub && !EadpHeadlessStartup()) return;
        /* the hub still sends its network info after this; a
           createGame ahead of it is refused, so let it settle */
        g_dsCreateAt = GetTickCount() + DS_CREATE_SETTLE_MS;
        g_dsCreateRetries = 0;
        PLog("blaze: local user present, logged in; createGame in %d ms",
             DS_CREATE_SETTLE_MS);
        g_dsState = DS_CREATE;
        return;
    }
    case DS_CREATE: {
        if ((LONG)(GetTickCount() - g_dsCreateAt) < 0) return;
        void *api = *(void **)(hub + HUB_GMAPI);
        if (!api) { PLog("blaze: no GameManagerAPI, stop"); g_dsState = DS_OFF; return; }
        uint32_t group = *(uint8_t *)ImgAddr(RVA_GM_MEMGROUP);
        void *alloc = ((AllocGetFn)ImgAddr(RVA_ALLOC_GET))(group);
        uint8_t *p = g_dsParams;
        memset(p, 0, PARAMS_SIZE);
        *(const char **)(p + 0x00) = g_dsName;
        *(uint32_t *)(p + 0x20) = 0x107;
        *(uint32_t *)(p + 0x2c) = 1;
        *(uint32_t *)(p + 0x34) = 1;
        *(uint16_t *)(p + 0xd0) = 128;
        *(uint16_t *)(p + 0xd2) = 1;
        *(uint16_t *)(p + 0xd4) = 128;
        *(const char **)(p + 0x170) = g_dsEmpty;
        *(const char **)(p + 0x188) = g_dsEmpty;
        *(const char **)(p + 0x1a0) = g_dsEmpty;
        *(const char **)(p + 0x1e8) = g_dsEmpty;
        ((TdfNewFn)ImgAddr(RVA_ROLEINFO_NEW))(alloc, g_dsEmpty,
                                              p + ROLEINFO_AT);
        g_dsJoinData = ((TdfNewFn)ImgAddr(RVA_JOINDATA_NEW))(
            alloc, g_dsEmpty, NULL);
        DsFunctor(&cbCreate, (void *)&DsCreateGameCb);
        g_dsState = DS_WAIT_CREATE;
        ((CreateGameFn)ImgAddr(RVA_GM_CREATEGAME))(api, &job, p,
                                                   g_dsJoinData, &cbCreate);
        PLog("blaze: createGame sent, job %u, api %p, alloc %p",
             job, api, alloc);
        return;
    }
    case DS_PARK: {
        /* the host's game network must exist before anyone joins */
        uint64_t api = *(uint64_t *)(hub + HUB_GMAPI);
        uint64_t ad = api ? *(uint64_t *)(api + API_ADAPTER) : 0;
        if (ad && DsReadable((void *)ad, ADAPTER_SIZE))
            PLog("blaze: host network: tunnel %p, %u mesh(es)",
                 *(void **)(ad + ADAPTER_TUNNEL),
                 *(uint32_t *)(ad + ADAPTER_NETCOUNT));
        else
            PLog("blaze: host network: adapter unreadable");
        DsFunctor(&cbPark, (void *)&DsVerbCb);
        g_dsState = DS_PARKED;
        PLog("blaze: returnDedicatedServerToPool calling, game %p state %d "
             "topology %d", (void *)game, *(int *)(game + GAME_STATE),
             *(int *)(game + 0x7c0));
        ((GameVerbFn)ImgAddr(RVA_GAME_TOPOOL))((void *)game, &job, &cbPark);
        PLog("blaze: returnDedicatedServerToPool sent, job %u", job);
        return;
    }
    case DS_PARKED: {
        if (!g_dsResetPending) return;
        g_dsResetPending = 0;
        /* the recipe is a text file the emulator wrote at reset:
           level path, layer inclusion, game id. no game memory read */
        if (!DsReadRecipe()) {
            PLog("blaze: reset arrived but no recipe file, staying parked");
            return;
        }
        PLog("blaze: reset -> %s %s", g_dsLevel, g_dsIncl);
        /* this copy is the server; nobody is at its menu */
        g_dsState = DS_LOAD;
        CreateThread(NULL, 0, DsLoadThread, NULL, 0, NULL);
        return;
    }
    case DS_LOADING: {
        /* the menu level is already "loaded", so wait until the
           loader has left that state for the new level first */
        /* loaded: loader done and running the reset's level; the
           loading-done flag is then set so the server serves
           joiners before Blaze seats anyone */
        char running[256];
        int have = DsServerLevel(running, sizeof running);
        /* a running server still reads as loaded, under the new
           name, until its next level starts coming up */
        if (g_swapState) {
            SwapStep(DsServerBusy(), have ? running : "");
            if (g_swapState) return;
        }
        if (GetTickCount() - g_dsLoadStartTick > DS_LOAD_STALL_MS &&
            (!have || _stricmp(running, g_dsLevel) != 0) &&
            g_dsLoadRetries < 4) {
            g_dsLoadRetries++;
            PLog("blaze: level load stalled on %s for %u ms, hostlocal "
                 "again (retry %d)", have ? running : "(no server level)",
                 (unsigned)(GetTickCount() - g_dsLoadStartTick),
                 g_dsLoadRetries);
            g_dsState = DS_LOAD;
            CreateThread(NULL, 0, DsLoadThread, NULL, 0, NULL);
            return;
        }
        if (DsServerLoadState() != LOADER_DONE) return;
        if (!have) return;
        if (_stricmp(running, g_dsLevel) != 0) return;
        g_dsLoadRetries = 0;
        /* m_clientLoadingLevelDone: the one byte the local
           client's join flipped (measured). set, the server
           serves joiners without a local client */
        if (!DsSetLoadingDone()) return;
        ArenaServerVerify("level loaded");
        PLog("blaze: level loaded (%s), initGameComplete", running);
        /* socket swap waits for the first link: the copy's own
           client joins through the server's plain manager. the
           manager belongs to this level's peer, so never reuse one */
        g_dsSockMgr = NULL;
        g_dsOldSockMgr = NULL;
        g_dsLinksWired = 0;
        g_dsConnApi = NULL;
        DsFunctor(&cbInit, (void *)&DsVerbCb);
        g_dsState = DS_INIT_SENT;
        ((GameVerbFn)ImgAddr(RVA_GAME_INITDONE))((void *)game, &job, &cbInit);
        return;
    }
    case DS_LIVE: {
        static int every = 0;
        if (g_dsResetPending) {
            /* the match ended and Blaze parked us. the loader
               takes the next level over the running one, the
               same way it took the first over the menu */
            g_dsResetPending = 0;
            if (DsReadRecipe()) {
                PLog("blaze: reset while live -> %s %s",
                     g_dsLevel, g_dsIncl);
                /* the peer this manager sits on dies with the
                   level, so stop pumping it and let the next
                   load install a fresh one */
                g_dsSockMgr = NULL;
                g_dsOldSockMgr = NULL;
                g_dsLinksWired = 0;
                g_dsConnApi = NULL;
                g_dsState = DS_LOAD;
                CreateThread(NULL, 0, DsLoadThread, NULL, 0, NULL);
                return;
            }
            PLog("blaze: reset while live, no recipe, staying live");
        }
        if (g_dsSockMgr) ((DssmPumpFn)ImgAddr(RVA_DSSM_PUMP))(g_dsSockMgr);
        if (++every % 30 == 0) DsWireLinks(hub, game);
        return;
    }
    case DS_INIT_SENT:
        if (g_dsSockMgr) ((DssmPumpFn)ImgAddr(RVA_DSSM_PUMP))(g_dsSockMgr);
        if (!CanRead((void *)game, 0x40) ||
            *(int *)(game + GAME_STATE) != GS_PRE_GAME) return;
        ArenaServerVerify("before the round");
        PLog("blaze: PRE_GAME, startGame");
        DsFunctor(&cbStart, (void *)&DsVerbCb);
        g_dsState = DS_LIVE;
        ((GameVerbFn)ImgAddr(RVA_GAME_START))((void *)game, &job, &cbStart);
        return;
    default:
        return;
    }
}

static void DsInstallTick(void) {
    if (g_tickOn) return;
    Resp rr;
    RInit(&rr);
    char buf[96];
    snprintf(buf, sizeof buf, "regcap %llx 6",
             (unsigned long long)TickSite());
    AcquireSRWLockExclusive(&g_hkLock);
    g_hkDir = 42; g_hkCap = 1; g_hkRegCap = 1;
    int before = g_nhooks;
    BuildHook(&rr, buf);
    g_hkRegCap = 0;
    ReleaseSRWLockExclusive(&g_hkLock);
    g_tickOn = g_nhooks > before;
    PLog("blaze: tick hook %s: %.*s", g_tickOn ? "on" : "FAILED",
         rr.len, rr.buf);
    RFree(&rr);
}

/* the server copy has no one at its window: keep it minimized.
   asynchronous, so this thread never blocks on the game's own
   window thread, and only once the client sits in its menu:
   a blocking show during boot stalled the engine's heartbeat */
static BOOL CALLBACK DsMinimizeWindow(HWND h, LPARAM pid) {
    DWORD owner = 0;
    GetWindowThreadProcessId(h, &owner);
    if (owner != (DWORD)pid || !IsWindowVisible(h)) return TRUE;
    if (!IsIconic(h)) ShowWindowAsync(h, SW_MINIMIZE);
    return TRUE;
}

static DWORD WINAPI DsMinimizeThread(LPVOID param) {
    (void)param;
    for (;;) {
        Sleep(2000);
        uint64_t client = *(uint64_t *)ImgAddr(RVA_CLIENT_PTR);
        if (!client || !DsReadable((void *)client, 0x100)) continue;
        if (*(int *)(client + CLIENT_STATE) != 12) continue;
        EnumWindows(DsMinimizeWindow, (LPARAM)GetCurrentProcessId());
    }
    return 0;
}

static DWORD WINAPI DsArmThread(LPVOID param) {
    (void)param;
    g_dsDiscoverNativeHub = CfgOn("BF2042_HEADLESS");
    /* a minimised window may skip drawing on its own, which hides
       what turning the renderer off is worth. BF2042_MINIMIZE=0
       leaves the server's window up */
    char want[8];
    int minimise = 1;
    if (CfgGet("BF2042_MINIMIZE", want, sizeof want) > 0)
        minimise = CfgOn("BF2042_MINIMIZE");
    if (minimise)
        CreateThread(NULL, 0, DsMinimizeThread, NULL, 0, NULL);
    else
        PLog("minimiser off: the server keeps its window");
    for (int i = 0; i < 64; i++) g_dsListenerVt[i] = (void *)&DsNoop;
    g_dsListenerVt[1] = (void *)&DsOnPreGame;
    g_dsListenerVt[2] = (void *)&DsOnStarted;
    g_dsListenerVt[3] = (void *)&DsOnEnded;
    g_dsListenerVt[4] = (void *)&DsOnReset;
    g_dsListenerVt[5] = (void *)&DsOnPool;
    for (int i = 0; i < 3000 && !g_dsLoginHooked; i++) {
        RefreshRanges();
        int rc = DsPatchThunk(RVA_AUTHCODE_THUNK, RVA_AUTHCODE_REAL,
                              (void *)&DsAuthCodeHook, "auth login");
        if (rc < 0) return 0;
        g_dsLoginHooked = rc;
        if (!g_dsLoginHooked) Sleep(100);
    }
    if (!g_dsLoginHooked) {
        PLog("blaze: login thunk never appeared, dedicated mode off");
        return 0;
    }
    DsInstallTick();
    DsArmDiagnostics(1);
    if (g_tickOn) {
        g_dsState = DS_WAIT_CLIENT;
        CreateThread(NULL, 0, DsWatchdogThread, NULL, 0, NULL);
    }
    return 0;
}
