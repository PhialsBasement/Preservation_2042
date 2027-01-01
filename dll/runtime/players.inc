/* ---- proxy players: bodies that satisfy the round gate ---- */

#define RVA_PROXY_MGR   0x5ec9bf0
#define RVA_PROXY_ADD   0x23f6710
#define RVA_PLAYER_DROP 0x2581d80
#define WORLD_PLAYERMGR2 0xa8
#define PM_SLOTS        0x750
#define PM_MAXPLAYERS   0x10
#define PM_ROSTER_B     0xc8
#define PM_ROSTER_E     0xd0
#define PLAYER_NAME     0x194

typedef uint64_t (*ProxyAddFn)(uint64_t mgr, uint32_t team, void *name);
typedef void (*PlayerDropFn)(uint64_t playerMgr, uint64_t player);

static int g_pxWant, g_pxMade, g_pxKilled;
/* arena.inc: set while the server plays under an Arena */
static int g_srvArenaOn;

/* an empty inline string: length lives at byte 0xf, and the
   engine reads 0xf as "empty" rather than zero */
static void EmptyInlineStr(uint8_t *s) {
    memset(s, 0, 16);
    s[0xf] = 0xf;
}

static uint64_t ProxyManager(void) {
    return *(uint64_t *)ImgAddr(RVA_PROXY_MGR);
}

static uint64_t ServerPlayerMgr(void) {
    uint64_t world = *(uint64_t *)ImgAddr(RVA_SERVER_ENGINE);
    if (!world || !CanRead((void *)world, 0xf0)) return 0;
    return *(uint64_t *)(world + WORLD_PLAYERMGR2);
}

static int RosterCount(uint64_t pm) {
    if (!pm || !CanRead((void *)pm, 0x780)) return -1;
    uint64_t b = *(uint64_t *)(pm + PM_ROSTER_B);
    uint64_t e = *(uint64_t *)(pm + PM_ROSTER_E);
    return e >= b ? (int)((e - b) / 8) : -1;
}

/* runs on the game thread */
static void ProxyAddJob(void) {
    uint64_t mgr = ProxyManager();
    g_pxMade = 0;
    if (!mgr) return;
    uint8_t name[16];
    for (int i = 0; i < g_pxWant; i++) {
        EmptyInlineStr(name);
        uint32_t team = (i & 1) ? 2 : 1;
        if (((ProxyAddFn)ImgAddr(RVA_PROXY_ADD))(mgr, team, name))
            g_pxMade++;
    }
    PLog("proxyadd made %d of %d", g_pxMade, g_pxWant);
}

/* runs on the game thread: drop every proxy, keep real players */
static void ProxyKickJob(void) {
    g_pxKilled = 0;
    uint64_t pm = ServerPlayerMgr();
    if (!pm || !CanRead((void *)pm, 0x780)) return;
    uint64_t slots = *(uint64_t *)(pm + PM_SLOTS);
    int max = *(int32_t *)(pm + PM_MAXPLAYERS);
    if (!slots || max <= 0 || max > 256) return;
    if (!CanRead((void *)slots, (size_t)max * 8)) return;
    for (int i = 0; i < max; i++) {
        uint64_t p = *(uint64_t *)(slots + (uint64_t)i * 8);
        if (!p || !CanRead((void *)p, 0x200)) continue;
        const char *nm = (const char *)(p + PLAYER_NAME);
        if (memcmp(nm, "Proxy-", 6)) continue;
        ((PlayerDropFn)ImgAddr(RVA_PLAYER_DROP))(pm, p);
        g_pxKilled++;
    }
    PLog("proxykick dropped %d", g_pxKilled);
}

/* proxyadd <n>: add n proxy players, alternating teams */
static void CmdProxyAdd(Resp *r, const char *line) {
    int n = 0;
    sscanf(line, "%*s %d", &n);
    if (n <= 0 || n > 128) n = 32;
    uint64_t mgr = ProxyManager();
    if (!mgr) {
        RAppend(r, "no proxy manager, is a server running\n");
        return;
    }
    uint64_t pm = ServerPlayerMgr();
    RAppend(r, "proxy mgr %p roster %d\n", (void *)mgr, RosterCount(pm));
    g_pxWant = n;
    g_pxMade = 0;
    if (!RunOnGameThread(r, ProxyAddJob, 8000)) return;
    RAppend(r, "added %d of %d, roster now %d\n", g_pxMade, n,
            RosterCount(ServerPlayerMgr()));
}

/* proxykick: remove every Proxy-N, leaving real players */
static void CmdProxyKick(Resp *r) {
    uint64_t pm = ServerPlayerMgr();
    if (!pm) {
        RAppend(r, "no server player manager\n");
        return;
    }
    RAppend(r, "roster before %d\n", RosterCount(pm));
    g_pxKilled = 0;
    if (!RunOnGameThread(r, ProxyKickJob, 8000)) return;
    RAppend(r, "dropped %d, roster now %d\n", g_pxKilled,
            RosterCount(ServerPlayerMgr()));
    /* the round is running now, so fill it and hold, which is
       the point at which the first deploy would empty it */
    if (g_botsOff) {
        RAppend(r, "bots disabled by -NOBOTS, roster left alone\n");
        return;
    }
    /* an Arena plans the bots itself. any forced past its plan
       are given no task and stand in spawn */
    if (g_srvArenaOn) {
        RAppend(r, "the match's Arena fills the bots, none forced\n");
        return;
    }
    int want = BotFillCount(0);
    uint64_t obj = AiSpawnSettings();
    if (!obj || !CanRead((void *)obj, 0x40)) {
        RAppend(r, "no DiceAISpawnSettings, bots not armed\n");
        return;
    }
    g_botWant = want;
    *(int32_t *)(obj + AISPAWN_TEAM1) = want;
    *(int32_t *)(obj + AISPAWN_TEAM2) = want;
    RAppend(r, "filling with %d per team and holding\n", want);
    PLog("proxykick armed bot fill at %d per team", want);
}

/* proxystat [n|all|human]: who is on the server right now.
   the roster runs to 127 with bots, so the default stays
   short and a filter finds the people among them */
static void CmdProxyStat(Resp *r, const char *line) {
    char arg[16] = {0};
    sscanf(line, "%*s %15s", arg);
    int limit = 12, humans = 0;
    if (strcmp(arg, "all") == 0) limit = 256;
    else if (strcmp(arg, "human") == 0) humans = 1;
    else if (arg[0]) limit = (int)strtol(arg, NULL, 10);
    uint64_t pm = ServerPlayerMgr();
    if (!pm || !CanRead((void *)pm, 0x780)) {
        RAppend(r, "no server player manager\n");
        return;
    }
    uint64_t slots = *(uint64_t *)(pm + PM_SLOTS);
    int max = *(int32_t *)(pm + PM_MAXPLAYERS);
    if (!slots || max <= 0 || max > 256) {
        RAppend(r, "no slot array\n");
        return;
    }
    int proxies = 0, real = 0;
    for (int i = 0; i < max; i++) {
        uint64_t p = *(uint64_t *)(slots + (uint64_t)i * 8);
        if (!p || !CanRead((void *)p, 0x200)) continue;
        const char *nm = (const char *)(p + PLAYER_NAME);
        int isProxy = memcmp(nm, "Proxy-", 6) == 0;
        int isBot = strstr(nm, "[AI") != NULL;
        if (isProxy) proxies++; else real++;
        if (humans ? (!isProxy && !isBot) : (real + proxies <= limit))
            RAppend(r, "  [%3d] %p team=%d %.24s\n", i, (void *)p,
                    *(int32_t *)(p + 0x68), nm);
    }
    RAppend(r, "roster %d, %d proxy, %d real\n", RosterCount(pm),
            proxies, real);
}

/* ---- bot count, held across the first deploy ---- */

#define RVA_AISPAWN_SETTINGS 0x5dc80b0
#define AISPAWN_TEAM1        0x20
#define AISPAWN_TEAM2        0x24

/* per side caps are a property of the mode, not of the roster.
   asking Breakthrough for 64 a side crashed the game, since it
   allows 30. the table below is what each mode actually takes on
   its own. a match's Arena can make the teams larger, and the
   backend, which knows the Arena, then names the cap itself */
#define BOT_FALLBACK_PER_TEAM 16
#define BOT_HUMAN_SLOTS       6

struct ModeCap { const char *name; int per_team; };

static const struct ModeCap MODE_CAPS[] = {
    { "ConquestLarge",   62 },
    { "ConquestSmall",   30 },
    { "Conquest",        30 },
    { "BreakthroughLarge", 62 },
    { "BreakthroughSmall", 30 },
    { "Breakthrough",    30 },
    { "Rush",            30 },
    { "Frontlines",      30 },
    { "Onslaught",       30 },
    { "Sentinel",        30 },
    { "HazardZone",      30 },
};

static volatile int g_botWant = -1;
static volatile int g_botRestores;
static volatile int g_botsOff;

static uint64_t AiSpawnSettings(void) {
    return FindSettings(ImgAddr(RVA_AISPAWN_SETTINGS));
}

static int HasArgI(const char *hay, const char *needle) {
    if (!hay || !needle) return 0;
    for (const char *p = hay; *p; p++) {
        const char *a = p, *b = needle;
        while (*a && *b) {
            char ca = *a, cb = *b;
            if (ca >= 'A' && ca <= 'Z') ca += 32;
            if (cb >= 'A' && cb <= 'Z') cb += 32;
            if (ca != cb) break;
            a++; b++;
        }
        if (!*b) return 1;
    }
    return 0;
}

/* what the running mode allows per side, from GameSettings'
   layer inclusion, which carries GameMode=<name> */
static int ModeCapPerTeam(void) {
    uint64_t gs = FindSettings(ImgAddr(RVA_GAMESETTINGS));
    if (!gs || !CanRead((void *)gs, GS_LAYERINCL + 8))
        return BOT_FALLBACK_PER_TEAM;
    const char *incl = *(const char **)(gs + GS_LAYERINCL);
    if (!incl || !CanRead(incl, 8)) return BOT_FALLBACK_PER_TEAM;
    for (size_t i = 0; i < sizeof(MODE_CAPS) / sizeof(MODE_CAPS[0]); i++)
        if (HasArgI(incl, MODE_CAPS[i].name))
            return MODE_CAPS[i].per_team;
    return BOT_FALLBACK_PER_TEAM;
}

/* how many per team fills this server: the cap it is given, or the
   mode's own, held under whatever the player manager has room for */
static int BotFillCount(int most) {
    int per = most > 0 && most <= 64 ? most : ModeCapPerTeam();
    uint64_t pm = ServerPlayerMgr();
    if (pm && CanRead((void *)pm, 0x20)) {
        int max = *(int32_t *)(pm + PM_MAXPLAYERS);
        int room = (max - BOT_HUMAN_SLOTS) / 2;
        if (room < per) per = room;
    }
    if (per < 1) per = 1;
    return per;
}

/* the first deploy of a round puts these back to -1, which makes
   the fill pass reap every bot. the fill pass runs on a 0.25s
   throttle, so the target is rewritten far faster than that */
#define BOT_HOLD_MS 100

static DWORD WINAPI BotHoldThread(LPVOID param) {
    (void)param;
    if (HasArgI(GetCommandLineA(), "-NOBOTS")) {
        g_botsOff = 1;
        PLog("bothold disabled by -NOBOTS");
    }
    for (;;) {
        Sleep(BOT_HOLD_MS);
        if (g_botsOff || g_botWant < 0) continue;
        uint64_t obj = AiSpawnSettings();
        if (!obj || !CanRead((void *)obj, 0x40)) continue;
        int32_t *t1 = (int32_t *)(obj + AISPAWN_TEAM1);
        int32_t *t2 = (int32_t *)(obj + AISPAWN_TEAM2);
        int drifted = (*t1 != g_botWant || *t2 != g_botWant);
        /* written unconditionally, never only on a mismatch */
        *t1 = g_botWant;
        *t2 = g_botWant;
        if (drifted) {
            g_botRestores++;
            PLog("bothold rewrote %d/%d (restore #%d)", g_botWant,
                 g_botWant, g_botRestores);
        }
    }
    return 0;
}

/* drop a count forced in an earlier match, which the hold would
   otherwise keep writing into this one. -1 is the engine's own */
static void BotsRelease(void) {
    if (g_botWant < 0) return;
    g_botWant = -1;
    uint64_t obj = AiSpawnSettings();
    if (obj && CanRead((void *)obj, 0x40)) {
        *(int32_t *)(obj + AISPAWN_TEAM1) = -1;
        *(int32_t *)(obj + AISPAWN_TEAM2) = -1;
    }
    PLog("bots: forced count released, the Arena decides");
}

/* bots [n|fill [most]|off]: set the per team bot target and hold it */
static void CmdBots(Resp *r, const char *line) {
    char arg[16] = {0};
    sscanf(line, "%*s %15s", arg);
    uint64_t obj = AiSpawnSettings();
    if (!obj || !CanRead((void *)obj, 0x40)) {
        RAppend(r, "no DiceAISpawnSettings, is a level loaded\n");
        return;
    }
    int32_t *t1 = (int32_t *)(obj + AISPAWN_TEAM1);
    int32_t *t2 = (int32_t *)(obj + AISPAWN_TEAM2);
    if (!arg[0]) {
        RAppend(r, "settings %p team1=%d team2=%d hold=%d restores=%d "
                "disabled=%d fill=%d\n", (void *)obj, *t1, *t2,
                g_botWant, g_botRestores, g_botsOff, BotFillCount(0));
        return;
    }
    if (strcmp(arg, "off") == 0) {
        g_botWant = -1;
        RAppend(r, "hold released, current %d/%d\n", *t1, *t2);
        return;
    }
    if (strcmp(arg, "fill") == 0) {
        int most = 0;
        sscanf(line, "%*s %*s %d", &most);
        int want = BotFillCount(most);
        g_botWant = want;
        *t1 = want;
        *t2 = want;
        RAppend(r, "filling with %d per team and holding\n", want);
        return;
    }
    int n = atoi(arg);
    if (n < 0 || n > 64) {
        RAppend(r, "want 0..64 per team\n");
        return;
    }
    g_botWant = n;
    *t1 = n;
    *t2 = n;
    RAppend(r, "settings %p set to %d per team, holding\n", (void *)obj, n);
    PLog("bots target %d per team at %p", n, (void *)obj);
}
