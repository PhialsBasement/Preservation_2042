/* Server administration on the host itself.
 *
 * A separate authenticated port with its own command set, acting
 * on the engine: players are dropped through the engine's own
 * player drop, settings are written on the live settings object
 * the engine hands back, and the round is driven by the server.
 * Nothing here goes through the console.
 */
#define RVA_SETTINGS_GET  0x1391620
#define RVA_SETTINGS_MGR  0x5d65140
#define RVA_BFSERVER_REC  0x5be6af0
#define BFS_ROUND_MIN     0x118
#define BFS_ROUND_MAX     0x0dc
#define BFS_LOCKDOWN      0x168
#define BFS_WARMUP        0x0a4
#define ADMIN_LINE_MAX    512

typedef uint64_t (*SettingsGetFn)(uint64_t mgr, uint64_t record);

static char g_adminPass[64];
static char g_adminArg[ADMIN_LINE_MAX];
static int g_adminCount;

/* the live BFServerSettings object, asked of the engine */
static uint64_t ServerSettingsObj(void) {
    uint64_t mgr = *(uint64_t *)ImgAddr(RVA_SETTINGS_MGR);
    if (!mgr) return 0;
    uint64_t obj = ((SettingsGetFn)ImgAddr(RVA_SETTINGS_GET))(
        mgr, (uint64_t)ImgAddr(RVA_BFSERVER_REC));
    return CanRead((void *)obj, 0x190) ? obj : 0;
}

static int NameMatches(const char *have, const char *want) {
    for (int i = 0;; i++) {
        char a = have[i], b = want[i];
        if (a >= 'A' && a <= 'Z') a = (char)(a + 32);
        if (b >= 'A' && b <= 'Z') b = (char)(b + 32);
        if (!b) return !a;
        if (a != b) return 0;
    }
}

/* runs on the game thread: drop whoever the name picks out */
static void AdminKickJob(void) {
    g_adminCount = 0;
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
        if (!NameMatches(nm, g_adminArg)) continue;
        ((PlayerDropFn)ImgAddr(RVA_PLAYER_DROP))(pm, p);
        g_adminCount++;
    }
    PLog("admin kick %s dropped %d", g_adminArg, g_adminCount);
}

static void AdminKick(Resp *r, const char *arg) {
    if (!*arg) { RAppend(r, "usage: kick <player>\n"); return; }
    uint64_t pm = ServerPlayerMgr();
    if (!pm) { RAppend(r, "no server running\n"); return; }
    snprintf(g_adminArg, sizeof g_adminArg, "%s", arg);
    if (!RunOnGameThread(r, AdminKickJob, 8000)) return;
    if (!g_adminCount) RAppend(r, "no player named %s\n", arg);
    else RAppend(r, "dropped %d as %s, roster now %d\n", g_adminCount,
                 arg, RosterCount(ServerPlayerMgr()));
}

/* a body with no connection slot is the engine's own AI: every
   bot on the roster reads 0xff here and 0x1e at +0x34, while a
   player who dialled in holds its slot. measured against a live
   roster of one player and sixteen AI per side */
#define PLAYER_CONN  0x40
#define PLAYER_KIND  0x34
#define PLAYER_TEAM  0x68
#define CONN_NONE    0xff
#define KIND_AI      0x1e

typedef struct {
    int total, humans, bots;
    int team_humans[8], team_bots[8];
} Roster;

/* walk the roster once, counting who is on which team */
static int ReadRoster(Roster *out, Resp *r, int listThem) {
    memset(out, 0, sizeof *out);
    uint64_t pm = ServerPlayerMgr();
    if (!pm || !CanRead((void *)pm, 0x780)) return 0;
    uint64_t slots = *(uint64_t *)(pm + PM_SLOTS);
    int max = *(int32_t *)(pm + PM_MAXPLAYERS);
    if (!slots || max <= 0 || max > 256) return 0;
    if (!CanRead((void *)slots, (size_t)max * 8)) return 0;
    for (int i = 0; i < max; i++) {
        uint64_t p = *(uint64_t *)(slots + (uint64_t)i * 8);
        if (!p || !CanRead((void *)p, 0x200)) continue;
        const char *nm = (const char *)(p + PLAYER_NAME);
        if (!nm[0]) continue;
        int ai = *(uint8_t *)(p + PLAYER_CONN) == CONN_NONE ||
                 *(uint8_t *)(p + PLAYER_KIND) == KIND_AI;
        int team = *(int32_t *)(p + PLAYER_TEAM);
        out->total++;
        if (ai) out->bots++;
        else out->humans++;
        if (team >= 0 && team < 8) {
            if (ai) out->team_bots[team]++;
            else out->team_humans[team]++;
        }
        if (listThem)
            RAppend(r, "%3d %-24s team %d %s\n", i, nm, team,
                    ai ? "bot" : "human");
    }
    return 1;
}

static void AdminPlayers(Resp *r) {
    Roster roster;
    if (!ReadRoster(&roster, r, 1)) {
        RAppend(r, "no server running\n");
        return;
    }
    RAppend(r, "%d on the roster: %d human, %d bot\n",
            roster.total, roster.humans, roster.bots);
}

/* the engine's own change of team, which every new bot goes
   through: the number, the body, everybody listening, and the copy
   the clients are sent. writing the number alone leaves a player's
   own game on the old side with nowhere left to deploy. it runs in
   the server's context, switched to the way proxy players do it */
#define RVA_SET_TEAM     0x25d1db0
#define RVA_CONTEXT_SET  0x22aea20
#define ENGINE_CONTEXT   0x8
#define PLAYER_BODY      0xd0
#define PLAYER_TEAM_SENT 0x18c

typedef void (*SetTeamFn)(uint64_t player, int team);
typedef uint64_t (*ContextFn)(uint64_t context);

static int g_adminTeam, g_adminTeamWas, g_adminTeamNow, g_adminTeamUp;

/* another build has something else at these addresses, and calling
   that would take the server down */
static int SetTeamKnown(void) {
    static const uint8_t set[] = {
        0x48, 0x89, 0x5c, 0x24, 0x18, 0x48, 0x89, 0x74, 0x24, 0x20,
        0x41, 0x56, 0x48, 0x83, 0xec, 0x60, 0x44, 0x8b, 0x71, 0x68};
    static const uint8_t context[] = {
        0x48, 0x89, 0x5c, 0x24, 0x08, 0x57, 0x48, 0x83, 0xec, 0x30};
    const uint8_t *at = (const uint8_t *)ImgAddr(RVA_SET_TEAM);
    const uint8_t *ctx = (const uint8_t *)ImgAddr(RVA_CONTEXT_SET);
    if (!CanRead(at, 5) || at[0] != 0xe9) return 0;
    int32_t away;
    memcpy(&away, at + 1, sizeof away);
    at += 5 + (int64_t)away;
    return CanRead(at, sizeof set) && !memcmp(at, set, sizeof set) &&
           CanRead(ctx, sizeof context) &&
           !memcmp(ctx, context, sizeof context);
}

/* runs on the game thread: move whoever the name picks out */
static void AdminTeamJob(void) {
    g_adminCount = 0;
    uint64_t engine = *(uint64_t *)ImgAddr(RVA_SERVER_ENGINE);
    uint64_t pm = ServerPlayerMgr();
    if (!pm || !CanRead((void *)pm, 0x780)) return;
    uint64_t slots = *(uint64_t *)(pm + PM_SLOTS);
    int max = *(int32_t *)(pm + PM_MAXPLAYERS);
    if (!slots || max <= 0 || max > 256) return;
    if (!CanRead((void *)slots, (size_t)max * 8)) return;
    for (int i = 0; i < max; i++) {
        uint64_t p = *(uint64_t *)(slots + (uint64_t)i * 8);
        if (!p || !CanRead((void *)p, 0x200)) continue;
        if (!NameMatches((const char *)(p + PLAYER_NAME), g_adminArg))
            continue;
        uint64_t body = *(uint64_t *)(p + PLAYER_BODY);
        g_adminTeamUp = body && CanRead((void *)body, 8) &&
                        *(uint64_t *)body;
        g_adminTeamWas = *(int32_t *)(p + PLAYER_TEAM);
        uint64_t before = ((ContextFn)ImgAddr(RVA_CONTEXT_SET))(
            engine + ENGINE_CONTEXT);
        ((SetTeamFn)ImgAddr(RVA_SET_TEAM))(p, g_adminTeam);
        ((ContextFn)ImgAddr(RVA_CONTEXT_SET))(before);
        g_adminTeamNow = *(int32_t *)(p + PLAYER_TEAM);
        g_adminCount = 1;
        PLog("admin team %s %d -> %d, sent %d, %s", g_adminArg,
             g_adminTeamWas, g_adminTeamNow,
             *(int32_t *)(p + PLAYER_TEAM_SENT),
             g_adminTeamUp ? "alive" : "not deployed");
        return;
    }
}

/* team <player> <1|2>: the name may hold spaces, the team is last */
static void AdminTeam(Resp *r, const char *arg) {
    char who[sizeof g_adminArg];
    lstrcpynA(who, arg, sizeof who);
    size_t end = strlen(who);
    while (end && who[end - 1] == ' ') who[--end] = 0;
    int team = end > 2 && who[end - 2] == ' ' ? who[end - 1] - '0' : 0;
    if (team != 1 && team != 2) {
        RAppend(r, "usage: team <player> <1|2>\n");
        return;
    }
    end -= 1;
    while (end && who[end - 1] == ' ') end--;
    who[end] = 0;
    if (!ServerPlayerMgr()) { RAppend(r, "no server running\n"); return; }
    if (!SetTeamKnown()) {
        RAppend(r, "this build of the game changes teams some other way\n");
        return;
    }
    lstrcpynA(g_adminArg, who, sizeof g_adminArg);
    g_adminTeam = team;
    if (!RunOnGameThread(r, AdminTeamJob, 8000)) return;
    if (!g_adminCount) RAppend(r, "no player named %s\n", who);
    else RAppend(r, "%s was on team %d, now on team %d, %s\n", who,
                 g_adminTeamWas, g_adminTeamNow,
                 g_adminTeamUp ? "alive" : "not deployed");
}

static void AdminMinPlayers(Resp *r, const char *arg) {
    uint64_t obj = ServerSettingsObj();
    if (!obj) { RAppend(r, "no server settings yet\n"); return; }
    int32_t *field = (int32_t *)(obj + BFS_ROUND_MIN);
    if (*arg) {
        int want = atoi(arg);
        if (want < 1 || want > 128) {
            RAppend(r, "usage: minplayers <1..128>\n");
            return;
        }
        *field = want;
        PLog("admin RoundMinPlayerCount = %d", want);
    }
    RAppend(r, "RoundMinPlayerCount %d (max %d, lockdown %d, warmup %d)\n",
            *field, *(int32_t *)(obj + BFS_ROUND_MAX),
            *(int32_t *)(obj + BFS_LOCKDOWN),
            *(int32_t *)(obj + BFS_WARMUP));
}

/* the engine's own level change: it builds a
   ServerLoadLevelMessage from a level setup and posts it to the
   server's queue. this is what the host does when a control
   message tells it to load, and it takes the running server
   with it rather than restarting anything */
#define RVA_BROADCAST_LOAD 0x2573740
#define LEVELSETUP_PATH    0x10
/* the engine's own inclusion parser: it splits on ';' then '=' and
   puts each pair into the level setup. the server constructor
   calls it with the game settings' layer inclusion */
#define RVA_APPLY_INCLUSION 0x25faad0

typedef void (*BroadcastLoadFn)(uint64_t setup, char announce,
                               uint8_t flag);
typedef void (*InclusionFn)(uint64_t setup, const char *inclusion);

static char g_adminLevelPath[256], g_adminIncl[192];
static int g_adminLevelDone;

/* the running server, without a Resp to report into */
static uint64_t AdminServerObj(void) {
    uint64_t creator = ServerCreator();
    if (!creator) return 0;
    uint64_t server = *(uint64_t *)(creator + 0x100);
    return CanRead((void *)server, 0x100) ? server : 0;
}

/* runs on the game thread: point the setup at the level and let
   the engine broadcast the load */
/* the engine's own: a connection by its number, 0 once it is gone */
#define RVA_CONNECTION_OF   0x25ca4c0
#define WORLD_CONNECTIONS   0xb0
#define PLAYER_CONNECTION   0x218
typedef uint64_t (*ConnectionOfFn)(uint64_t connections, uint8_t number);

/* players only hear of a match's Arena as they join, and a level
   change keeps them in. so they are told before the load begins */
static void AdminSendArena(void) {
    uint64_t pm = ServerPlayerMgr();
    uint64_t world = *(uint64_t *)ImgAddr(RVA_SERVER_ENGINE);
    if (!pm || !CanRead((void *)pm, 0x780)) return;
    uint64_t slots = *(uint64_t *)(pm + PM_SLOTS);
    int max = *(int32_t *)(pm + PM_MAXPLAYERS);
    if (max > 256 || !CanRead((void *)slots, (size_t)max * 8)) return;
    for (int i = 0; i < max; i++) {
        uint64_t p = *(uint64_t *)(slots + (uint64_t)i * 8);
        if (!p || !ArenaMapped(p, PLAYER_CONNECTION + 1) ||
            *(uint8_t *)(p + PLAYER_KIND) == KIND_AI) continue;
        uint64_t conn = ((ConnectionOfFn)ImgAddr(RVA_CONNECTION_OF))(
            *(uint64_t *)(world + WORLD_CONNECTIONS),
            *(uint8_t *)(p + PLAYER_CONNECTION));
        if (conn) ArenaSendAgain(conn);
    }
}

static void AdminLevelJob(void) {
    g_adminLevelDone = 0;
    uint64_t server = AdminServerObj();
    if (!server) return;
    uint64_t setup = server + SERVER_LEVELSETUP;
    *(char **)(setup + LEVELSETUP_PATH) = _strdup(g_adminLevelPath);
    /* the mode lives in the setup as parsed pairs, which is why
       writing the settings string changes nothing once a server
       exists: those are read when the server is constructed */
    if (g_adminIncl[0])
        ((InclusionFn)ImgAddr(RVA_APPLY_INCLUSION))(setup, g_adminIncl);
    PLog("admin level -> %s %s (setup %p)", g_adminLevelPath,
         g_adminIncl, (void *)setup);
    AdminSendArena();
    /* same thread as the frames that follow it, so none is missed */
    SwapBegin(g_adminLevelPath);
    ((BroadcastLoadFn)ImgAddr(RVA_BROADCAST_LOAD))(setup, 1, 0);
    g_adminLevelDone = 1;
}

static const char *SetupValue(uint64_t setup, const char *key);

/* the mode's name out of GameMode=Conquest0;Overall... */
static void AdminModeName(const char *incl, char *out, size_t max) {
    const char *at = strncmp(incl, "GameMode=", 9) ? incl : incl + 9;
    lstrcpynA(out, at, (int)max);
    out[strcspn(out, ";")] = 0;
}

/* the registered path for a map, which carries the season or
   pack prefix the loader needs. an unknown name gets nothing */
static int AdminFindLevel(const char *want, char *out, size_t max,
                          Resp *r, int listOnMiss) {
    uint64_t mgr = *(uint64_t *)ImgAddr(RVA_LEVEL_MGR);
    if (!mgr || !CanRead((void *)mgr, 0x700)) return 0;
    uint64_t *b = *(uint64_t **)(mgr + 0x10);
    uint64_t *e = *(uint64_t **)(mgr + 0x18);
    int shown = 0;
    for (; b && e && b < e && CanRead(b, 8); b++) {
        uint64_t ent = *b;
        if (!ent || !CanRead((void *)ent, 0x40)) continue;
        const char *path = SafeStr(*(uint64_t *)(ent + 0x28));
        if (!path || !path[0]) continue;
        const char *tail = path;
        for (const char *scan = path; *scan; scan++)
            if (*scan == '/') tail = scan + 1;
        if (!_stricmp(tail, want) || !_stricmp(path, want)) {
            lstrcpynA(out, path, (int)max);
            return 1;
        }
        if (listOnMiss && shown < 40 && _strnicmp(tail, "MP_", 3) == 0) {
            RAppend(r, "  %s\n", tail);
            shown++;
        }
    }
    return 0;
}

/* level <map> [mode] [arena], and restart with no map named */
static void AdminLevel(Resp *r, const char *arg) {
    char lvl[256] = {0}, mode[128] = {0}, arena[96] = {0};
    sscanf(arg, "%255s %127s %95s", lvl, mode, arena);
    if (g_swapState || g_dsState == DS_LOAD || g_dsState == DS_LOADING) {
        RAppend(r, "a level is already loading, wait for it\n");
        return;
    }
    uint64_t server = AdminServerObj();
    if (!server) {
        RAppend(r, "no server is running here\n");
        return;
    }
    const char *now = *(const char **)(server + SERVER_LEVELSETUP +
                                       LEVELSETUP_PATH);
    if (!now || !CanRead(now, 1)) now = "";
    if (!lvl[0]) {
        lstrcpynA(g_adminLevelPath, now, sizeof g_adminLevelPath);
    } else if (!AdminFindLevel(lvl, g_adminLevelPath,
                               sizeof g_adminLevelPath, r, 0)) {
        RAppend(r, "no level named %s is registered. these are:\n", lvl);
        AdminFindLevel("", g_adminLevelPath, sizeof g_adminLevelPath, r, 1);
        return;
    }
    if (!g_adminLevelPath[0]) {
        RAppend(r, "no level is running, so name one\n");
        return;
    }
    /* the loader wants a variant digit and the overall mode, the
       same shape the pool reset writes: Breakthrough0;Overall... */
    if (mode[0]) {
        char token[96];
        lstrcpynA(token, mode, sizeof token);
        const char *body = token;
        if (!_strnicmp(token, "GameMode=", 9)) body = token + 9;
        size_t len = strlen(body);
        int digit = len && body[len - 1] >= '0' && body[len - 1] <= '9';
        if (strstr(body, "OverallGameMode"))
            snprintf(g_adminIncl, sizeof g_adminIncl, "GameMode=%s", body);
        else
            snprintf(g_adminIncl, sizeof g_adminIncl,
                     "GameMode=%s%s;OverallGameMode=StandAlone",
                     body, digit ? "" : "0");
    } else {
        g_adminIncl[0] = 0;
    }
    char was[64], next[64], used[96];
    lstrcpynA(was, SetupValue(server + SERVER_LEVELSETUP, "GameMode"),
              sizeof was);
    AdminModeName(g_adminIncl[0] ? g_adminIncl : was, next, sizeof next);
    if (!ArenaChoose(next, !_stricmp(was, next), arena, used, sizeof used)) {
        RAppend(r, "%s, nothing changed\n", used);
        return;
    }
    RAppend(r, "arena: %s\n", used);
    /* A server sitting in the pool loads the way a match makes it
       load: the same state change and the same thread the reset
       path uses, with the recipe handed over directly rather than
       written to a file. broadcastLoadLevel is for a live round,
       and a parked server has no round to interrupt. */
    if (g_dsIsChild && g_dsState == DS_PARKED) {
        lstrcpynA(g_dsLevel, g_adminLevelPath, sizeof g_dsLevel);
        if (g_adminIncl[0]) lstrcpynA(g_dsIncl, g_adminIncl, sizeof g_dsIncl);
        g_dsState = DS_LOAD;
        CreateThread(NULL, 0, DsLoadThread, NULL, 0, NULL);
        RAppend(r, "parked in the pool, loading %s %s the way a match "
                   "does\n", g_dsLevel, g_dsIncl[0] ? g_dsIncl : "(mode kept)");
        return;
    }
    ArenaServerPrepare(g_adminLevelPath,
                       g_adminIncl[0] ? g_adminIncl : next);
    if (!RunOnGameThread(r, AdminLevelJob, 8000)) return;
    if (!g_adminLevelDone) {
        RAppend(r, "the load was not posted, no server object\n");
        return;
    }
    /* the level the server reports is the one it is leaving
       until the load lands, so both are named here */
    RAppend(r, "posted ServerLoadLevelMessage: %s %s (was %s)\n",
            g_adminLevelPath, g_adminIncl[0] ? g_adminIncl : "(mode kept)",
            now[0] ? now : "(none)");
}

/* shutdown [now]: the engine's own ServerManager::requestShutdown.
   graceful sets the flags the tick acts on; now takes the
   immediate path */
#define RVA_REQUEST_SHUTDOWN 0x25746a0

typedef char (*ShutdownFn)(uint64_t server, char immediate);

static int g_adminNow;
static int g_adminShutdownRc;

static void AdminShutdownJob(void) {
    uint64_t server = AdminServerObj();
    g_adminShutdownRc = -1;
    if (!server) return;
    g_adminShutdownRc = ((ShutdownFn)ImgAddr(RVA_REQUEST_SHUTDOWN))(
        server, (char)g_adminNow);
    PLog("admin shutdown(%d) returned %d", g_adminNow, g_adminShutdownRc);
}

static void AdminShutdown(Resp *r, const char *arg) {
    g_adminNow = arg && !strncmp(arg, "now", 3);
    uint64_t server = AdminServerObj();
    if (!server) {
        RAppend(r, "no server is running here\n");
        return;
    }
    if (!RunOnGameThread(r, AdminShutdownJob, 8000)) return;
    if (g_adminShutdownRc < 0) {
        RAppend(r, "the server object went away\n");
        return;
    }
    RAppend(r, "requestShutdown(%s) -> %d, e0=%d e1=%d e2=%d\n",
            g_adminNow ? "immediate" : "end of round", g_adminShutdownRc,
            *(uint8_t *)(server + 0xe0), *(uint8_t *)(server + 0xe1),
            *(uint8_t *)(server + 0xe2));
}

/* the engine's own lookup over the level setup's key and value
   pairs, which is where the mode really lives */
#define RVA_SETUP_VALUE 0x25f93b0
#define LEVELSETUP_PAIRS 0x20

typedef const char *(*SetupValueFn)(uint64_t setup, const char *key);

static const char *SetupValue(uint64_t setup, const char *key) {
    const char *found = ((SetupValueFn)ImgAddr(RVA_SETUP_VALUE))(setup, key);
    return (found && CanRead(found, 1)) ? found : "";
}

/* every pair the setup carries, which is what the loader used */
static void ShowSetup(Resp *r, uint64_t setup) {
    uint64_t pairs = *(uint64_t *)(setup + LEVELSETUP_PAIRS);
    if (!pairs || !CanRead((void *)(pairs - 4), 4)) return;
    uint32_t count = *(uint32_t *)(pairs - 4) & 0x7fffffff;
    if (count > 64) count = 64;
    for (uint32_t i = 0; i < count; i++) {
        uint64_t key = *(uint64_t *)(pairs + (uint64_t)i * 16);
        uint64_t value = *(uint64_t *)(pairs + (uint64_t)i * 16 + 8);
        if (!key || !CanRead((void *)key, 1)) continue;
        RAppend(r, "  %s=%s\n", (const char *)key,
                (value && CanRead((void *)value, 1)) ? (const char *)value
                                                     : "");
    }
}

/* SyncedBFSettings: replicated to the clients, so these two
   reach the round rules rather than staying local. both are
   scales, read live as 100.0 and 1.0 */
#define RVA_SYNCED_REC  0x5c26fe0
#define SBF_ROUNDTIME   0x88
#define SBF_TICKETS     0x5c

static uint64_t SyncedSettingsObj(void) {
    uint64_t mgr = *(uint64_t *)ImgAddr(RVA_SETTINGS_MGR);
    if (!mgr) return 0;
    uint64_t obj = ((SettingsGetFn)ImgAddr(RVA_SETTINGS_GET))(
        mgr, (uint64_t)ImgAddr(RVA_SYNCED_REC));
    return CanRead((void *)obj, 0x100) ? obj : 0;
}

/* one float on the synced settings, read or written */
static void AdminScale(Resp *r, const char *arg, int offset,
                       const char *name, float low, float high) {
    uint64_t obj = SyncedSettingsObj();
    if (!obj) {
        RAppend(r, "no synced settings yet\n");
        return;
    }
    float *field = (float *)(obj + offset);
    if (*arg) {
        float want = (float)atof(arg);
        if (want < low || want > high) {
            RAppend(r, "usage: %s <%g..%g>\n", name, low, high);
            return;
        }
        *field = want;
        PLog("admin %s = %g", name, want);
    }
    RAppend(r, "%s %g\n", name, *field);
}

static void AdminInfo(Resp *r) {
    uint64_t s = AdminServerObj();
    if (!s) {
        RAppend(r, "no server is running here\n");
        return;
    }
    uint64_t setup = s + SERVER_LEVELSETUP;
    const char *path = *(const char **)(setup + LEVELSETUP_PATH);
    RAppend(r, "level %s\n",
            (path && CanRead(path, 1)) ? path : "(none)");
    RAppend(r, "mode %s overall %s\n", SetupValue(setup, "GameMode"),
            SetupValue(setup, "OverallGameMode"));
    RAppend(r, "setup:\n");
    ShowSetup(r, setup);
    uint64_t engine = *(uint64_t *)(s + 0xc0);
    RAppend(r, "loader state %u, live %d, shutting down %d\n",
            DsServerLoadState(), *(uint8_t *)(s + 0xe3),
            *(uint8_t *)(s + 0xe2));
    if (engine && CanRead((void *)engine, 0x3930))
        RAppend(r, "engine %p world %p\n", (void *)engine,
                *(void **)(s + 0x70));
    Roster roster;
    if (ReadRoster(&roster, r, 0)) {
        uint64_t pm = ServerPlayerMgr();
        RAppend(r, "players %d of %d: %d human, %d bot\n",
                roster.total, *(int32_t *)(pm + PM_MAXPLAYERS),
                roster.humans, roster.bots);
        for (int team = 0; team < 4; team++) {
            if (!roster.team_humans[team] && !roster.team_bots[team])
                continue;
            RAppend(r, "  team %d: %d human, %d bot\n", team,
                    roster.team_humans[team], roster.team_bots[team]);
        }
    }
    uint64_t obj = ServerSettingsObj();
    if (obj)
        RAppend(r, "round gate %d, warmup %d, lockdown %d\n",
                *(int32_t *)(obj + BFS_ROUND_MIN),
                *(int32_t *)(obj + BFS_WARMUP),
                *(int32_t *)(obj + BFS_LOCKDOWN));
}

static void AdminRegister(Resp *r);

static void AdminDispatch(const char *line, Resp *r) {
    const char *arg = line;
    while (*arg && *arg != ' ') arg++;
    size_t verb = (size_t)(arg - line);
    while (*arg == ' ') arg++;
    if (!strncmp(line, "kick", verb) && verb == 4) AdminKick(r, arg);
    else if (!strncmp(line, "players", verb) && verb == 7) AdminPlayers(r);
    else if (!strncmp(line, "team", verb) && verb == 4) AdminTeam(r, arg);
    else if (!strncmp(line, "minplayers", verb) && verb == 10)
        AdminMinPlayers(r, arg);
    else if (!strncmp(line, "info", verb) && verb == 4) AdminInfo(r);
    else if (!strncmp(line, "bots", verb) && verb == 4) CmdBots(r, line);
    else if (!strncmp(line, "score", verb) && verb == 5) AdminScore(r, arg);
    else if (!strncmp(line, "script", verb) && verb == 6) AdminScript(r, arg);
    else if (!strncmp(line, "roundtime", verb) && verb == 9)
        AdminScale(r, arg, SBF_ROUNDTIME, "roundtime", 1.0f, 1000.0f);
    else if (!strncmp(line, "tickets", verb) && verb == 7)
        AdminScale(r, arg, SBF_TICKETS, "tickets", 0.01f, 100.0f);
    else if (!strncmp(line, "level", verb) && verb == 5) AdminLevel(r, arg);
    else if (!strncmp(line, "restart", verb) && verb == 7) AdminLevel(r, "");
    else if (!strncmp(line, "shutdown", verb) && verb == 8)
        AdminShutdown(r, arg);
    else if (!strncmp(line, "register", verb) && verb == 8)
        AdminRegister(r);
    else if (!strncmp(line, "help", verb) && verb == 4)
        RAppend(r, "kick <player>\nteam <player> <1|2>\nplayers\n"
                   "minplayers [n]\n"
                   "bots [count|fill|off]\nlevel <map> [mode] [arena]\nrestart\n"
                   "shutdown [now]\ninfo\nscore [<1|2> <left>]\nscript [reload]\nproxyadd [n]\nproxykick\n"
                   "Class.Field [value]   any registered setting\n");
    else if (!strncmp(line, "proxyadd", verb) && verb == 8)
        CmdProxyAdd(r, line);
    else if (!strncmp(line, "proxykick", verb) && verb == 9)
        CmdProxyKick(r);
    /* a dotted verb is a settings name, and this is the obvious
       place to type one, so it goes to the engine's own console */
    else if (memchr(line, '.', verb)) {
        char forwarded[ADMIN_LINE_MAX + 8];
        snprintf(forwarded, sizeof forwarded, "console %s", line);
        CmdConsole(r, forwarded);
    }
    else RAppend(r, "unknown admin command\n");
}

static void AdminSession(SOCKET client) {
    int allowed = g_adminPass[0] == 0;
    const char *hello = allowed ? "bf2042 admin\n> " : "password:\n> ";
    if (!SendAll(client, hello, (int)strlen(hello))) return;
    char line[ADMIN_LINE_MAX], input[256];
    int used = 0;
    for (;;) {
        int got = recv(client, input, sizeof input, 0);
        if (got <= 0) return;
        for (int i = 0; i < got; i++) {
            char c = input[i];
            if (c != '\n' && c != '\r') {
                if (used < ADMIN_LINE_MAX - 1) line[used++] = c;
                continue;
            }
            line[used] = 0;
            used = 0;
            if (!line[0]) continue;
            if (!allowed) {
                allowed = !strcmp(line, g_adminPass);
                const char *say = allowed ? "ok\n> " : "wrong password\n";
                SendAll(client, say, (int)strlen(say));
                if (!allowed) return;
                continue;
            }
            if (!strcmp(line, "quit") || !strcmp(line, "exit")) return;
            Resp response;
            RInit(&response);
            if (!response.buf) return;
            AdminDispatch(line, &response);
            int ok = SendAll(client, response.buf, response.len);
            RFree(&response);
            if (!ok || !SendAll(client, "> ", 2)) return;
        }
    }
}

static DWORD WINAPI AdminServe(LPVOID param) {
    (void)param;
    SOCKET server = socket(AF_INET, SOCK_STREAM, 0);
    if (server == INVALID_SOCKET) return 1;
    struct sockaddr_in address = {0};
    address.sin_family = AF_INET;
    address.sin_addr.s_addr = g_adminPass[0] ? htonl(INADDR_ANY)
                                             : htonl(INADDR_LOOPBACK);
    address.sin_port = htons((unsigned short)g_adminPort);
    if (bind(server, (struct sockaddr *)&address, sizeof address) ||
        listen(server, 4)) {
        PLog("admin listen failed on %d: %d", g_adminPort,
             WSAGetLastError());
        closesocket(server);
        return 1;
    }
    PLog("admin listening on %s:%d", g_adminPass[0] ? "0.0.0.0" : "127.0.0.1",
         g_adminPort);
    for (;;) {
        SOCKET client = accept(server, NULL, NULL);
        if (client == INVALID_SOCKET) break;
        AdminSession(client);
        closesocket(client);
    }
    closesocket(server);
    return 0;
}

/* The registry builder tests flags bit 13 before it registers a
   settings command, so the build ships with most names absent.
   Forcing that test registers them, which is what makes names
   like DisablePreRound reachable. Dev007's patch, and Kyber
   carries the same one.
   143010f45  shr cx,0xd
   143010f49  f6 c1 01   test cl,1     ->  f6 c0 ff  test al,0xff
   143010f4c  je  past the registration */
#define RVA_CMD_GATE 0x30111ca

static int UnlockServerCommands(void) {
    uint8_t *at = (uint8_t *)ImgAddr(RVA_CMD_GATE);
    static const uint8_t orig[2] = {0xc1, 0x01};
    static const uint8_t want[2] = {0xc0, 0xff};
    if (!memcmp(at, want, 2)) return 1;
    if (memcmp(at, orig, 2)) {
        PLog("server commands: unexpected bytes %02x %02x at %p",
             at[0], at[1], (void *)at);
        return 0;
    }
    DWORD old;
    VirtualProtect(at, 2, PAGE_EXECUTE_READWRITE, &old);
    memcpy(at, want, 2);
    VirtualProtect(at, 2, old, &old);
    FlushInstructionCache(GetCurrentProcess(), at, 2);
    PLog("server commands unlocked at %p", (void *)at);
    return 1;
}

/* The settings classes reach the console only when something
   calls the registrar for them, and nothing does for the server
   ones. FUN_143005940(unused, name, handle) builds the registry
   entry and walks the object's fields, taking the object from
   handle+8 and bumping a count at handle+0x10. ShaderSystem
   registers itself the same way at 0x142e03f40.
   This runs on the game thread: calling it from any other one
   takes locks the game thread holds and kills the process. */
#define RVA_SETTINGS_REGISTER 0x3005bc0

typedef void *(*SettingsRegisterFn)(uint64_t unused, const char *name,
                                    uint64_t handle);

/* The third argument is the live settings instance itself: the
   registrar keeps it at entry+0x58 and the console handler asks
   for it through the entry's vtable slot 0x10, which is a single
   load of that field (FUN_1403cd3f0). The walk target is the
   instance's own type record at +8, so an object whose +8 fails
   to name its record is left alone rather than registered. */

static const struct {
    unsigned int record;
    const char *group;
} HIDDEN_CLASSES[] = {
    {0x5be6af0, "BFServer"},      /* BreakPreRound, the round fields */
    {0x5ed3ff0, "LicenseeGame"},  /* DisablePreRound */
    {0x5edf5c0, "ServerGame"},
    {0x5c26fe0, "SyncedBF"},      /* RoundTimeLimit, TicketCountScale */
    {0x579fdf0, "AutoPlayer"},
    /* the walk recurses into nested structs with a prefix, so
       the mode's own sizing (SquadSize, SquadAutoFillLimit) can
       only come out through the settings that own it */
    {0x5c39800, "GameMode"},
    {0x5c398a0, "BFGameplay"},
    /* simulation a machine with no screen has no use for. each
       is measured before it is turned off, since some of it
       feeds gameplay and some of it only feeds the eyes */
    {0x5e7b060, "EmitterSystem"},   /* particles */
    {0x5d59ab0, "ClothSystem"},
    {0x5f64cd0, "StrandHairSim"},   /* hair, on a server */
    {0x5fde270, "Physics"},
    {0x5db93d0, "Destruction"},
    {0x5dd2de0, "DiceAudio"},
    {0x6104d80, "WaterInteract"},
    {0x60c4970, "SoldierAnimCulling"},
    {0x60ec420, "TerrainStreaming"},
    {0x5db61d0, "Decal"},
    /* MaxSimFps and the dedicated sleep live here, and an idle
       server burns a core with nothing pacing its loop */
    {0x5dadb90, "SimulationTime"},
    {0x5dae070, "Thread"},
};

#define HIDDEN_COUNT (sizeof HIDDEN_CLASSES / sizeof HIDDEN_CLASSES[0])

static uint64_t g_hiddenRegistered[HIDDEN_COUNT];
static int g_hiddenDone;
static char g_hiddenNames[256];

static uint64_t SettingsObjFor(unsigned int record) {
    uint64_t mgr = *(uint64_t *)ImgAddr(RVA_SETTINGS_MGR);
    if (!mgr) return 0;
    uint64_t obj = ((SettingsGetFn)ImgAddr(RVA_SETTINGS_GET))(
        mgr, (uint64_t)ImgAddr(record));
    return CanRead((void *)obj, 0x40) ? obj : 0;
}

/* runs on the game thread: name each hidden class to the console */
static void RegisterHiddenJob(void) {
    SettingsRegisterFn reg =
        (SettingsRegisterFn)ImgAddr(RVA_SETTINGS_REGISTER);
    g_hiddenDone = 0;
    g_hiddenNames[0] = 0;
    for (size_t i = 0; i < HIDDEN_COUNT; i++) {
        uint64_t obj = SettingsObjFor(HIDDEN_CLASSES[i].record);
        uint64_t record = (uint64_t)ImgAddr(HIDDEN_CLASSES[i].record);
        if (!obj || g_hiddenRegistered[i]) continue;
        /* the instance has to name its own record at +8, since
           that is what the walk enumerates and what proves this
           is the object the handler should read from */
        if (!CanRead((void *)obj, 0x10) ||
            *(uint64_t *)(obj + 8) != record) {
            PLog("settings: %s object %p does not name its record, "
                 "left alone", HIDDEN_CLASSES[i].group, (void *)obj);
            continue;
        }
        g_hiddenRegistered[i] = obj;
        reg(0, HIDDEN_CLASSES[i].group, obj);
        if (g_hiddenNames[0]) strncat(g_hiddenNames, " ", 2);
        strncat(g_hiddenNames, HIDDEN_CLASSES[i].group,
                sizeof g_hiddenNames - strlen(g_hiddenNames) - 1);
        g_hiddenDone++;
        PLog("settings: registered %s", HIDDEN_CLASSES[i].group);
    }
}

static void AdminRegister(Resp *r) {
    if (!RunOnGameThread(r, RegisterHiddenJob, 8000)) return;
    if (!g_hiddenDone) {
        RAppend(r, "nothing registered, the settings are absent\n");
        return;
    }
    RAppend(r, "registered %d class(es): %s\n", g_hiddenDone, g_hiddenNames);
}

/* Publishing grows the registry's shared command vector and frees
   the old block, and both the dispatcher and the console UI walk
   that vector, so a class registered while the game is live can
   leave another thread on freed memory. This is off unless the
   config asks, and `register` on the admin port does it by hand
   at a moment of the admin's choosing. */
static DWORD WINAPI RegisterHiddenThread(LPVOID param) {
    (void)param;
    for (int tries = 0; tries < 300; tries++) {
        Sleep(1000);
        if (!SettingsObjFor(HIDDEN_CLASSES[0].record)) continue;
        Resp quiet;
        RInit(&quiet);
        if (quiet.buf) {
            AdminRegister(&quiet);
            RFree(&quiet);
        }
        if (g_hiddenDone) return 0;
    }
    PLog("settings: the hidden classes never appeared");
    return 1;
}

/* start the admin port when the config names one */
static void AdminStart(void) {
    char port[16];
    /* only the dedicated server serves admins, so a player's
       client and the copy it spawns leave the port alone */
    if (!g_dsIsChild && !ServerOnly()) return;
    if (CfgGet("BF2042_ADMIN_PORT", port, sizeof port) <= 0) return;
    long value = strtol(port, NULL, 10);
    if (value < 1 || value > 65535) {
        PLog("invalid BF2042_ADMIN_PORT");
        return;
    }
    g_adminPort = (int)value;
    CfgGet("BF2042_ADMIN_PASS", g_adminPass, sizeof g_adminPass);
    CreateThread(NULL, 0, ScoreArmThread, NULL, 0, NULL);
    CreateThread(NULL, 0, AdminServe, NULL, 0, NULL);
    (void)0;
}

/* the settings object exists once the engine builds it, which is
   after we load, so this waits for it and then applies the config */
static DWORD WINAPI AdminConfigThread(LPVOID param) {
    int n = (int)(intptr_t)param;
    for (int tries = 0; tries < 300; tries++) {
        uint64_t obj = ServerSettingsObj();
        if (obj) {
            *(int32_t *)(obj + BFS_ROUND_MIN) = n;
            PLog("config set RoundMinPlayerCount = %d", n);
            return 0;
        }
        Sleep(1000);
    }
    PLog("no server settings appeared, RoundMinPlayerCount left alone");
    return 1;
}

/* A server nobody watches spends about half its time drawing:
   measured 471% of a core with this on and 221% with it off from
   boot. The object is built before we load, so this waits for it
   the same way the round gate does. */
#define RVA_GAMERENDER_REC 0x5fed6c0
#define RENDER_ENABLE      0x16c

static DWORD WINAPI NoRenderThread(LPVOID param) {
    (void)param;
    for (int tries = 0; tries < 300; tries++) {
        Sleep(1000);
        uint64_t obj = SettingsObjFor(RVA_GAMERENDER_REC);
        if (!obj || !CanRead((void *)obj, RENDER_ENABLE + 4)) continue;
        uint8_t *flag = (uint8_t *)(obj + RENDER_ENABLE);
        if (!*flag) return 0;
        *flag = 0;
        PLog("render off: GameRenderSettings.Enable cleared at %p",
             (void *)flag);
        return 0;
    }
    PLog("render off: the render settings never appeared");
    return 1;
}

static void AdminApplyConfig(void) {
    char want[16];
    if (!g_dsIsChild && !ServerOnly()) return;
    if (CfgOn("BF2042_NORENDER"))
        CreateThread(NULL, 0, NoRenderThread, NULL, 0, NULL);
    if (CfgGet("BF2042_MIN_PLAYERS", want, sizeof want) <= 0) return;
    int n = atoi(want);
    if (n < 1 || n > 128) return;
    CreateThread(NULL, 0, AdminConfigThread, (LPVOID)(intptr_t)n, 0, NULL);
}
