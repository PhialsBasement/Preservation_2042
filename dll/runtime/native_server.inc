/* Creates and reloads the server when dinput8 has replaced the
 * client. All of it runs on the server's own tick. */

#define RVA_NATIVE_INIT_SLOT 0x470e268
#define RVA_CLIENT_INIT_SLOT 0x35e6e0
#define RVA_NATIVE_BROADCAST 0x2573740
#define NATIVE_ACK_FLAGS     0xc0
#define NATIVE_SPAWN_SIZE    0x100
#define NATIVE_JOB_MS        180000

typedef void (*NativeBroadcastFn)(uint64_t setup, char announce,
                                  uint8_t flag);
typedef void (*NativeKickFn)(uint64_t creator);
typedef void (*NativeReleaseFn)(uint64_t object);

/* the engine keeps pointers into both for the server's life */
static uint8_t g_nativeSetup[0x40], g_nativeSpawn[NATIVE_SPAWN_SIZE];
static char g_nativeLevel[256], g_nativeIncl[224];
static volatile int g_nativeResult;

/* dinput8 swaps the slot at load, long before this DLL runs */
static int NativeArmed(void) {
    static int armed = -1;
    if (armed < 0)
        armed = *(uint64_t *)ImgAddr(RVA_NATIVE_INIT_SLOT) !=
                ImgAddr(RVA_CLIENT_INIT_SLOT);
    return armed;
}

/* settings the server constructor reads for itself */
static int NativeSettings(void) {
    uint64_t gs = FindSettings(ImgAddr(RVA_GAMESETTINGS));
    if (!gs) return 0;
    *(char **)(gs + GS_LEVEL) = _strdup(g_nativeLevel);
    *(char **)(gs + GS_INSTALL) = _strdup("");
    *(char **)(gs + GS_LAYERINCL) = _strdup(g_nativeIncl);
    *(uint8_t *)(gs + GS_LAYERENABLE) = 1;
    return 1;
}

static void NativeFillSetup(void) {
    uint64_t text = ImgAddr(RVA_EMPTY_STR);
    memset(g_nativeSetup, 0, sizeof g_nativeSetup);
    for (int at = 0; at < 0x20; at += 8)
        *(uint64_t *)(g_nativeSetup + at) = text;
    *(uint64_t *)(g_nativeSetup + 0x20) = ImgAddr(RVA_EMPTY_ARR);
    *(int32_t *)(g_nativeSetup + 0x28) = -1;
    ((StrAssignFn)ImgAddr(RVA_STR_ASSIGN))(
        g_nativeSetup + 0x10, g_nativeLevel, strlen(g_nativeLevel));
    ((LayerApplyFn)ImgAddr(RVA_LAYER_APPLY))(g_nativeSetup, g_nativeIncl);
}

/* the same bytes the client writes for a joinable match */
static void NativeFillSpawn(void) {
    char dedicated[8] = "";
    CfgGet("BF2042_COPY_DEDICATED", dedicated, sizeof dedicated);
    memset(g_nativeSpawn, 0, sizeof g_nativeSpawn);
    *(uint64_t *)(g_nativeSpawn + 0x20) = (uint64_t)g_nativeSetup;
    g_nativeSpawn[0x2e] = dedicated[0] != '0';
    g_nativeSpawn[0x31] = ((LevelIsMpFn)ImgAddr(RVA_LEVEL_ISMP))(
        *(void **)(g_nativeSetup + 0x10));
    *(uint64_t *)(g_nativeSpawn + 0x38) = ImgAddr(RVA_EMPTY_ARR);
}

static void NativeCreate(uint64_t creator) {
    NativeFillSetup();
    NativeFillSpawn();
    PLog("native: creating a server for %s %s, dedicated %d",
         g_nativeLevel, g_nativeIncl, g_nativeSpawn[0x2e]);
    ((CreateServerFn)ImgAddr(RVA_CREATE_SERVER))(creator, g_nativeSpawn);
    uint64_t server = *(uint64_t *)(creator + 0x100);
    uint64_t shared = *(uint64_t *)(g_nativeSpawn + 0x58);
    if (shared) {
        *(uint64_t *)(g_nativeSpawn + 0x58) = 0;
        ((NativeReleaseFn)(*(uint64_t **)shared)[1])(shared);
    }
    if (!server) {
        PLog("native: the creator gave no server");
        return;
    }
    ((NativeKickFn)(*(uint64_t **)creator)[0x70 / 8])(creator);
    PLog("native: server %p made, level load started", (void *)server);
    g_nativeResult = 1;
}

/* follows a level change until the new level is really up */
static void SwapBegin(const char *level);

/* a running server takes its next level by message */
static void NativeReload(uint64_t server) {
    uint64_t setup = server + SERVER_LEVELSETUP;
    SwapBegin(g_nativeLevel);
    *(char **)(setup + 0x10) = _strdup(g_nativeLevel);
    ((LayerApplyFn)ImgAddr(RVA_LAYER_APPLY))((void *)setup, g_nativeIncl);
    ((NativeBroadcastFn)ImgAddr(RVA_NATIVE_BROADCAST))(setup, 1, 0);
    PLog("native: server %p told to load %s %s", (void *)server,
         g_nativeLevel, g_nativeIncl);
    g_nativeResult = 1;
}

static void NativeHostJob(void) {
    uint64_t creator = ServerCreator();
    if (!creator || !NativeSettings()) {
        PLog("native: creator %p or game settings missing",
             (void *)creator);
        return;
    }
    uint64_t server = *(uint64_t *)(creator + 0x100);
    if (server) NativeReload(server);
    else NativeCreate(creator);
}

/* returns 1 once the server exists or has its new level */
static int NativeHost(const char *level, const char *mode) {
    Resp rr;
    lstrcpynA(g_nativeLevel, level, sizeof g_nativeLevel);
    snprintf(g_nativeIncl, sizeof g_nativeIncl, "%s%s",
             strncmp(mode, "GameMode=", 9) ? "GameMode=" : "", mode);
    g_nativeResult = 0;
    RInit(&rr);
    int ran = RunOnGameThread(&rr, NativeHostJob, NATIVE_JOB_MS);
    PLog("native: host job %s: %.*s", ran ? "ran" : "did not finish",
         rr.len, rr.buf);
    RFree(&rr);
    return ran && g_nativeResult;
}

/* A level swap waits for two answers a local client would give.
 * There is none here, so they are given once the unload asks. */
static uint64_t NativeShutdownAck(DsHeadlessAckFn invoke) {
    uint64_t creator = ServerCreator(), server, current, engine, loader;
    uint32_t loaded;
    uint8_t flags[0x30];
    if (!creator || !invoke ||
        !DsHeadlessReadAt(creator, 0x100, &server, sizeof server) ||
        !DsHeadlessReadAt(server, NATIVE_ACK_FLAGS, flags, sizeof flags))
        return 0;
    memcpy(&engine, flags, sizeof engine);
    memcpy(&loader, flags + 0x28, sizeof loader);
    if (!flags[0x09] || !flags[0x22] || loader ||
        (flags[0x24] && flags[0x25]))
        return 0;
    if (!DsHeadlessReadAt(server, 0x70, &current, sizeof current) ||
        !current ||
        !DsHeadlessReadAt(engine, 0x3978, &loaded, sizeof loaded) ||
        loaded != LOADER_DONE)
        return 0;
    invoke(server);
    return server;
}

/* The app's server branch has no limiter. Without a server the
 * frame is held here; with one the Dedicated mode holds it. */
static void NativeFrame(void (*pace)(void)) {
    static DWORD since;
    static unsigned frames;
    uint64_t creator = ServerCreator(), server = 0;
    if (creator) DsHeadlessReadAt(creator, 0x100, &server, sizeof server);
    if (!server || CfgOn("BF2042_NATIVE_PACE")) pace();
    DWORD now = GetTickCount();
    if (!since) since = now;
    frames++;
    if (now - since < 30000) return;
    PLog("native: %u frames in %lu ms, server %p", frames,
         (unsigned long)(now - since), (void *)server);
    since = now;
    frames = 0;
}
