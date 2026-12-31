/* The server's own start, run where the game starts its client.
 * It does the client's setup without building a Client, starts
 * the online side, then puts the app on its server tick. */

/* Game vtable, and the two slots taken over */
#define NS_GAME_VT      0x470e220
#define NS_SLOT_TICK    0x20
#define NS_SLOT_INIT    0x48
#define NS_TICK         0x361e20
#define NS_CLIENT_INIT  0x35e6e0
#define NS_CREATE       0x3618c0

/* Object fields */
#define NS_APP_VT       0x470d800
#define NS_APP_SERVER   0x38
#define NS_GAME_MODULES 0x38
#define NS_GAME_LIST    0x40
#define NS_GAME_RATE    0x13c
#define NS_GAME_CREATOR 0x08

/* The Battlefield module owns the online objects at +0xc0 */
#define NS_ONLINE_VT    0x47a5a50
#define NS_ONLINE_OWNER 0xc0
#define NS_MOD_INIT     0xa0
#define NS_MOD_ONLINE   0x148
#define NS_MOD_RELAY    0x150

#define NS_PHASE_BEGIN  0x13c0140
#define NS_PHASE_END    0x13ca7d0
#define NS_PREPARE      0x138a420
#define NS_MAKE_CONTEXT 0x25912a0
#define NS_CONTEXT     0x5f31400
#define NS_USE_CONTEXT  0x22aea20
#define NS_SHARED_STATE 0x259af30
#define NS_STATICS      0x259ae10
#define NS_RENDER_CACHE 0x575a2d0
#define NS_ONLINE_FIRST 0xa450d0
#define NS_ONLINE_LAST  0xa452b0

#define NS_PHASE        3
#define NS_MAX_MODULES  1024

typedef void (*NsPhaseFn)(uint32_t phase);
typedef void (*NsPhaseEndFn)(uint32_t phase, uint8_t flag);
typedef void (*NsVoidFn)(void);
typedef uint64_t (*NsContextFn)(uint64_t context);
typedef void (*NsSharedFn)(uint64_t jobs, uint8_t render);
typedef void (*NsModuleFn)(uint64_t module, void *arg);
typedef uint8_t (*NsOnlineFn)(uint64_t module, void *desc, void *out);
typedef void (*NsUpdateFn)(uint64_t owner, void *update);
typedef void (*NsTickFn)(uint64_t game);

static unsigned char *g_nsBase;
static uint64_t g_nsOnline;
static NsTickFn g_nsRealTick;

static uint64_t NsAt(size_t rva) {
    return (uint64_t)(uintptr_t)g_nsBase + rva;
}

static uint64_t NsRead(uint64_t address) {
    return *(volatile uint64_t *)(uintptr_t)address;
}

static uint64_t NsSlot(uint64_t object, size_t slot) {
    return NsRead(NsRead(object) + slot);
}

static void NsLog(const char *what, uint64_t value) {
    char line[160];
    wsprintfA(line, "native server: %s 0x%08x%08x", what,
              (uint32_t)(value >> 32), (uint32_t)value);
    rlog(line);
}

/* The game holds two lists: every module, and the game modules
 * whose longer tables carry the online step. Zero if unreadable */
static size_t NsModules(uint64_t game, size_t field, uint64_t **first) {
    uint64_t list = NsRead(game + field);
    if (!list) return 0;
    uint64_t begin = NsRead(list), end = NsRead(list + 8);
    if (!begin || end < begin || (end - begin) % 8) return 0;
    size_t count = (size_t)((end - begin) / 8);
    *first = (uint64_t *)(uintptr_t)begin;
    return count > NS_MAX_MODULES ? 0 : count;
}

static uint64_t NsUseContext(void) {
    uint64_t context = NsRead(NsAt(NS_CONTEXT));
    return ((NsContextFn)NsAt(NS_USE_CONTEXT))(context ? context + 8 : 0);
}

/* Each game module's online step, as the Client constructor does */
static void NsStartOnline(uint64_t game) {
    uint64_t out[8] = {0}, desc[5] = {0}, *modules = NULL;
    size_t count = NsModules(game, NS_GAME_LIST, &modules);
    NsLog("game modules", count);
    *(uint8_t *)&out[4] = 1;
    desc[0] = *(uint32_t *)(uintptr_t)(game + NS_GAME_RATE);
    desc[1] = game + NS_GAME_CREATOR;
    desc[2] = NsRead(game + NS_GAME_MODULES);
    desc[3] = NsRead(game + NS_GAME_LIST);
    for (size_t i = 0; i < count; i++)
        ((NsOnlineFn)NsSlot(modules[i], NS_MOD_ONLINE))(modules[i],
                                                       desc, out);
    if (g_nsOnline)
        ((NsModuleFn)NsSlot(g_nsOnline, NS_MOD_RELAY))(g_nsOnline, NULL);
}

/* Game slot +0x48: same signature and result as client init */
static uint8_t NativeServerInit(uint64_t game, uint64_t desc) {
    uint64_t app = NsRead(desc + 8), *modules = NULL;
    size_t count = NsModules(game, NS_GAME_MODULES, &modules);
    if (!app || NsRead(app) != NsAt(NS_APP_VT) || !count) {
        NsLog("start refused, app or modules unknown", app);
        return 0;
    }
    NsLog("start, game", game);
    /* a client asking for DirectInput normally sets this off. the
       redirect has to be in place before the online side opens */
    maybe_start_repl();
    ((NsPhaseFn)NsAt(NS_PHASE_BEGIN))(NS_PHASE);
    ((NsVoidFn)NsAt(NS_PREPARE))();
    ((NsVoidFn)NsAt(NS_MAKE_CONTEXT))();
    uint64_t before = NsUseContext();

    uint64_t settings = NsRead(NsAt(NS_RENDER_CACHE));
    uint8_t render = settings ?
        *(uint8_t *)(uintptr_t)(settings + 0x16c) : 0;
    for (size_t i = 0; i < count; i++) {
        if (NsRead(modules[i]) == NsAt(NS_ONLINE_VT))
            g_nsOnline = modules[i];
        ((NsModuleFn)NsSlot(modules[i], NS_MOD_INIT))(modules[i], &render);
    }
    NsLog("modules ready", count);
    ((NsSharedFn)NsAt(NS_SHARED_STATE))(NsRead(desc + 0x18), render);
    ((NsVoidFn)NsAt(NS_STATICS))();
    rlog("native server: shared state ready");

    NsStartOnline(game);
    uint64_t owner = g_nsOnline ? NsRead(g_nsOnline + NS_ONLINE_OWNER) : 0;
    NsLog("online owner", owner);

    /* from here the app drives game slot +0x20 every frame */
    *(volatile uint8_t *)(uintptr_t)(app + NS_APP_SERVER) = 1;
    ((NsPhaseEndFn)NsAt(NS_PHASE_END))(NS_PHASE, 0);
    ((NsContextFn)NsAt(NS_USE_CONTEXT))(before);
    rlog("native server: ready, the app is on its server tick");
    return 1;
}

/* Nanoseconds since the last frame, held to a quarter second */
static int64_t NsFrameTime(void) {
    static LARGE_INTEGER rate, last;
    LARGE_INTEGER now;
    if (!rate.QuadPart) QueryPerformanceFrequency(&rate);
    QueryPerformanceCounter(&now);
    double seconds = last.QuadPart ?
        (double)(now.QuadPart - last.QuadPart) / (double)rate.QuadPart : 0;
    last = now;
    if (seconds > 0.25) seconds = 0.25;
    return (int64_t)(seconds * 1e9);
}

/* A client frame pumps the online side before and after the
 * simulation. The server frame here does the same. */
static void NativeServerTick(uint64_t game) {
    int64_t update[8] = {0};
    update[2] = update[3] = NsFrameTime();
    uint64_t owner = g_nsOnline ? NsRead(g_nsOnline + NS_ONLINE_OWNER) : 0;
    int online = owner && NsRead(owner + 8);
    if (online) {
        uint64_t before = NsUseContext();
        ((NsUpdateFn)NsAt(NS_ONLINE_FIRST))(owner, update);
        ((NsContextFn)NsAt(NS_USE_CONTEXT))(before);
    }
    g_nsRealTick(game);
    if (online) {
        uint64_t before = NsUseContext();
        ((NsUpdateFn)NsAt(NS_ONLINE_LAST))(owner, update);
        ((NsContextFn)NsAt(NS_USE_CONTEXT))(before);
    }
}

typedef struct { size_t rva; unsigned char bytes[8]; } NsSite;

/* First bytes of each routine used, from build 26933356 */
static const NsSite NS_SITES[] = {
    { NS_TICK,         {0x40,0x53,0x48,0x83,0xec,0x50,0x8b,0x81} },
    { NS_CREATE,       {0x40,0x53,0x55,0x56,0x57,0x41,0x56,0x41} },
    { NS_PHASE_BEGIN,  {0x48,0x89,0x5c,0x24,0x08,0x48,0x89,0x6c} },
    { NS_PHASE_END,    {0x48,0x89,0x5c,0x24,0x08,0x48,0x89,0x6c} },
    { NS_USE_CONTEXT,  {0x48,0x89,0x5c,0x24,0x08,0x57,0x48,0x83} },
    { NS_STATICS,      {0x48,0x83,0xec,0x28,0x80,0x3d,0xb9,0x36} },
    { NS_ONLINE_FIRST, {0x40,0x57,0x48,0x81,0xec,0xf0,0x00,0x00} },
    { NS_ONLINE_LAST,  {0x48,0x8b,0x49,0x08,0x0f,0x57,0xc0,0xf2} },
};

/* Table entries that prove the object layouts still hold */
static const struct { size_t slot, target; } NS_TABLE[] = {
    { NS_GAME_VT + NS_SLOT_TICK,     NS_TICK },
    { NS_GAME_VT + 0x40,             0x35ef90 },
    { NS_GAME_VT + NS_SLOT_INIT,     NS_CLIENT_INIT },
    { NS_GAME_VT + 0x130,            NS_CREATE },
    { NS_APP_VT + 0x138,             0x35d7e0 },
    { NS_ONLINE_VT + NS_MOD_INIT,    0xa38110 },
    { NS_ONLINE_VT + NS_MOD_ONLINE,  0xa35500 },
    { NS_ONLINE_VT + NS_MOD_RELAY,   0xa384b0 },
    { NS_ONLINE_VT + 0x198,          0xa36020 },
    { NS_ONLINE_VT + 0x1a0,          0xa35fb0 },
};

static int NsMatches(unsigned char *base) {
    for (size_t i = 0; i < sizeof NS_SITES / sizeof NS_SITES[0]; i++)
        if (memcmp(base + NS_SITES[i].rva, NS_SITES[i].bytes, 8)) {
            NsLog("code differs at", NS_SITES[i].rva);
            return 0;
        }
    for (size_t i = 0; i < sizeof NS_TABLE / sizeof NS_TABLE[0]; i++)
        if (NsRead((uint64_t)(uintptr_t)base + NS_TABLE[i].slot) !=
            (uint64_t)(uintptr_t)base + NS_TABLE[i].target) {
            NsLog("table differs at", NS_TABLE[i].slot);
            return 0;
        }
    return 1;
}

static int NativeServerApply(unsigned char *base) {
    DWORD old;
    if (!NsMatches(base)) return 0;
    uint64_t *table = (uint64_t *)(base + NS_GAME_VT);
    size_t span = NS_SLOT_INIT + 8;
    if (!VirtualProtect(table, span, PAGE_EXECUTE_READWRITE, &old))
        return 0;
    g_nsBase = base;
    g_nsRealTick = (NsTickFn)(base + NS_TICK);
    table[NS_SLOT_TICK / 8] = (uint64_t)(uintptr_t)&NativeServerTick;
    table[NS_SLOT_INIT / 8] = (uint64_t)(uintptr_t)&NativeServerInit;
    VirtualProtect(table, span, old, &old);
    return 1;
}

/* Rides on headless, which keeps terrain and the window right */
static void install_native_server(void) {
    if (!CfgOn("BF2042_NATIVE_SERVER") || !HeadlessRequested()) return;
    if (!g_headlessActive) {
        rlog("native server: headless is off here, so this stays off");
        return;
    }
    if (NativeServerApply((unsigned char *)GetModuleHandleA(NULL)))
        rlog("native server: installed in place of the client");
    else
        rlog("native server: build mismatch, the client path is kept");
}
