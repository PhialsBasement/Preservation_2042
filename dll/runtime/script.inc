/* The script of the match's experience, which came with its Arena, runs
   in LuaJIT on the server's own frame. Events the game raises are kept
   until the next frame, as the game's own rules do it. */
#include <lua.h>
#include <lauxlib.h>
#include <lualib.h>
#include "script_prelude.h"

#define SCRIPT_BUDGET_MS   250   /* for one frame */
#define SCRIPT_WATCH_MS    20
#define SCRIPT_EVENTS      1024  /* kept between two frames */
#define SCRIPT_ANY         "game value"

typedef struct { uint32_t index, count; MbAny args[MB_MAX_ARGS]; } ScriptEvent;
enum { SCRIPT_LOAD = 1, SCRIPT_TICK, SCRIPT_DROP };

static lua_State *g_lua;
static uint64_t g_luaEngine;       /* the match g_lua belongs to */
static int g_luaOrphan;            /* that match is gone already */
static volatile LONG64 g_luaDue;   /* when to step in, 0 when idle */
static volatile LONG g_luaStopped; /* the watcher has stepped in */
#define SCRIPT_LATE (-1)           /* in g_luaDue: it is stepping in */

static SRWLOCK g_eventLock = SRWLOCK_INIT;
static ScriptEvent g_events[SCRIPT_EVENTS];
static uint32_t g_eventCount, g_eventLost;
/* what the scripts are being told about this frame */
static ScriptEvent g_told[SCRIPT_EVENTS];
static uint32_t g_toldCount, g_toldNext;
static MbEventFn g_eventNext;

/* ---- values, on their way to Lua and back ---- */

static void ScriptPush(lua_State *L, const MbAny *any);

static void ScriptPushArray(lua_State *L, const MbAny *any) {
    MbAny *items;
    uint32_t n = MbArray(any, &items);
    luaL_checkstack(L, 4, "too many nested lists");
    lua_createtable(L, (int)n, 0);
    for (uint32_t i = 0; i < n; i++) {
        ScriptPush(L, &items[i]);
        lua_rawseti(L, -2, (int)i + 1);
    }
}

static void ScriptPush(lua_State *L, const MbAny *any) {
    if (!any->type || !any->data) lua_pushnil(L);
    else if (any->type == ImgAddr(RVA_TYPE_NUMBER))
        lua_pushnumber(L, *(const float *)any->data);
    else if (any->type == ImgAddr(RVA_TYPE_BOOLEAN))
        lua_pushboolean(L, *(const uint8_t *)any->data);
    else if (any->type == ImgAddr(RVA_TYPE_STRING)) {
        const char *text = (const char *)MbRead(any->data);
        lua_pushstring(L, text ? text : "");
    } else if (any->type == ImgAddr(RVA_TYPE_ARRAY)) ScriptPushArray(L, any);
    else {
        MbAny *kept = lua_newuserdata(L, sizeof *kept);
        MbCopy(kept, any);
        luaL_getmetatable(L, SCRIPT_ANY);
        lua_setmetatable(L, -2);
    }
}

static int ScriptArg(lua_State *L, int at, MbAny *out) {
    int type = lua_type(L, at);
    if (type == LUA_TNUMBER) {
        float number = (float)lua_tonumber(L, at);
        MbNew(out, RVA_TYPE_NUMBER, &number);
        return 1;
    }
    if (type == LUA_TBOOLEAN) {
        uint8_t yes = (uint8_t)lua_toboolean(L, at);
        MbNew(out, RVA_TYPE_BOOLEAN, &yes);
        return 1;
    }
    if (type == LUA_TSTRING) {
        const char *text = lua_tostring(L, at);
        MbNew(out, RVA_TYPE_STRING, &text);
        return 1;
    }
    if (type != LUA_TUSERDATA) return 0;
    MbCopy(out, (MbAny *)lua_touserdata(L, at));
    return 1;
}

static int ScriptAnyFree(lua_State *L) {
    /* once its match is gone, what a value points at may be too */
    if (!g_luaOrphan) MbFree((MbAny *)lua_touserdata(L, 1));
    return 0;
}

static int ScriptAnyEqual(lua_State *L) {
    MbFunction equals = {0, 0, 1};
    MbAny args[2], out;
    if (!MbFindIn(g_luaEngine, "Equals", &equals) ||
        !ScriptArg(L, 1, &args[0])) return 0;
    if (!ScriptArg(L, 2, &args[1])) {
        MbFree(&args[0]);
        return 0;
    }
    MbCall(g_luaEngine, &equals, args, 2, &out);
    ScriptPush(L, &out);
    for (int i = 0; i < 2; i++) MbFree(&args[i]);
    MbFree(&out);
    return 1;
}

static int ScriptAnyName(lua_State *L) {
    const MbAny *any = lua_touserdata(L, 1);
    uint64_t types = MbList(g_luaEngine, MB_DATA_TYPES);
    uint32_t n = MbCount(types);
    for (uint32_t i = 0; i < n; i++) {
        uint64_t type = MbRead(types + i * 8ull);
        if (MbRead(type + MB_TYPE_INFO) != any->type) continue;
        lua_pushstring(L, MbName(type));
        return 1;
    }
    lua_pushliteral(L, SCRIPT_ANY);
    return 1;
}

/* ---- what scripts call ---- */

/* any action or value of the game. which one is in the upvalues */
static int ScriptCall(lua_State *L) {
    MbFunction fn = *(const MbFunction *)lua_touserdata(L, lua_upvalueindex(1));
    const char *name = lua_tostring(L, lua_upvalueindex(2));
    int count = lua_gettop(L), ready = 0, fits = 0;
    MbAny args[MB_MAX_ARGS], out = {0};
    if (count > MB_MAX_ARGS)
        return luaL_error(L, "%s: too many arguments", name);
    while (ready < count && ScriptArg(L, ready + 1, &args[ready])) ready++;
    if (ready == count) fits = MbCall(g_luaEngine, &fn, args, count, &out);
    for (int i = 0; i < ready; i++) MbFree(&args[i]);
    if (ready < count)
        return luaL_error(L, "%s: argument %d cannot be a %s", name,
                          ready + 1, luaL_typename(L, ready + 1));
    if (!fits)
        return luaL_error(L, "%s: these arguments do not fit it", name);
    if (!fn.value) return 0;
    ScriptPush(L, &out);
    MbFree(&out);
    return 1;
}

/* ---- score, in modes that Portal knows nothing of ---- */

#define PLAYER_SCORE_MOST 1000000

typedef struct { int want, way; ULONGLONG check; } ScriptTickets;
static ScriptTickets g_teamTickets[2];

static int ScriptPlayerScore(lua_State *L, uint64_t player, int get) {
    const char *name = PlayerScoreName();
    if (!name) return ScriptCall(L);
    int place = PlayerPlace(player);
    uint64_t stats = place < 0 ? 0 : PlayerStats((uint32_t)place);
    if (!stats) return luaL_error(L, "this player has no score yet");
    if (get) {
        lua_pushinteger(L, ((StatGetFn)ImgAddr(RVA_STAT_GET))(stats, name));
        return 1;
    }
    lua_Number want = luaL_checknumber(L, 2);
    if (!(want >= 0 && want <= PLAYER_SCORE_MOST))
        return luaL_error(L, "a player can have a score of 0 to %d",
                          PLAYER_SCORE_MOST);
    PlayerSetStat((uint32_t)place, stats, name, (int32_t)want);
    return 0;
}

static int ScriptTeamScore(lua_State *L, int team, int get) {
    ScoreEntity left, lost;
    int full;
    if ((team != 1 && team != 2) || !ScoreOfTeam(team, &left, &lost, &full))
        return ScriptCall(L);
    if (get) {
        lua_pushinteger(L, left.value.count);
        return 1;
    }
    lua_Number asked = luaL_checknumber(L, 2);
    if (!(asked >= 0 && asked <= SCORE_MOST))
        return luaL_error(L, "a team can have 0 to %d tickets", SCORE_MOST);
    int want = (int)asked;
    const char *said = ScoreSetTo(team, want, 0);
    if (said) return luaL_error(L, "%s", said);
    g_teamTickets[team - 1] = (ScriptTickets){
        want, 0, GetTickCount64() + SCORE_SETTLES_MS};
    return 0;
}

/* GetGamemodeScore and SetGamemodeScore. Portal's modes keep a score of
   their own for these, other modes have tickets and a scoreboard */
static int ScriptScore(lua_State *L) {
    const MbFunction *fn = lua_touserdata(L, lua_upvalueindex(1));
    const MbAny *of = lua_type(L, 1) == LUA_TUSERDATA ? lua_touserdata(L, 1)
                                                      : NULL;
    if (of && of->type == ImgAddr(RVA_TYPE_TEAM))
        return ScriptTeamScore(L, *(const int32_t *)of->data, fn->value);
    if (of && of->type == ImgAddr(RVA_TYPE_PLAYER))
        return ScriptPlayerScore(L, MbPlayer(of), fn->value);
    return ScriptCall(L);
}

/* the first way does nothing in some modes, and then it is the second */
static void ScriptSettleTickets(void) {
    for (int team = 1; team <= 2; team++) {
        ScriptTickets *set = &g_teamTickets[team - 1];
        ScoreEntity left, lost;
        int full;
        if (!set->check || GetTickCount64() < set->check) continue;
        set->check = 0;
        if (!ScoreOfTeam(team, &left, &lost, &full) || set->way == 1 ||
            ScoreIsNear(left.value.count, set->want)) continue;
        set->way = 1;
        set->check = GetTickCount64() + SCORE_SETTLES_MS;
        ScoreSetTo(team, set->want, 1);
    }
}

/* a table with every item of one of the game's enums */
static void ScriptPushEnum(lua_State *L, uint64_t list) {
    uint64_t parts = MbRead(list + MB_ENUM_PARTS);
    uint32_t n = MbCount(parts);
    lua_newtable(L);
    for (uint32_t part = 0; part < n; part++) {
        uint64_t items = MbItems(MbRead(parts + part * MB_ENUM_PART_SIZE));
        uint32_t many = MbCount(items);
        for (uint32_t i = 0; i < many; i++) {
            MbEnum value = {MbRead(items + i * 8ull), list, part, 0};
            MbAny any;
            if (!value.item) continue;
            MbNew(&any, RVA_TYPE_ENUM, &value);
            ScriptPush(L, &any);
            MbFree(&any);
            lua_setfield(L, -2, MbName(value.item));
        }
    }
}

static int ScriptFind(lua_State *L) {
    const char *name = luaL_checkstring(L, 1);
    MbFunction fn;
    if (MbFindFunction(g_luaEngine, name, &fn)) {
        *(MbFunction *)lua_newuserdata(L, sizeof fn) = fn;
        lua_pushstring(L, name);
        lua_pushcclosure(L, strstr(name, "GamemodeScore") ? ScriptScore
                                                          : ScriptCall, 2);
        return 1;
    }
    uint64_t list = MbFind(MbList(g_luaEngine, MB_DATA_ENUMS), name, NULL);
    if (!list) return 0;
    ScriptPushEnum(L, list);
    return 1;
}

static int ScriptLog(lua_State *L) {
    PLog("script: %s", luaL_checkstring(L, 1));
    return 0;
}

static int ScriptClock(lua_State *L) {
    lua_pushnumber(L, (lua_Number)GetTickCount64());
    return 1;
}

/* ---- events ---- */

static uint64_t ScriptEventRaised(uint64_t self, uint64_t event) {
    uint64_t args = MbRead(event);
    uint32_t n = MbCount(args);
    AcquireSRWLockExclusive(&g_eventLock);
    if (!g_lua || g_eventCount == SCRIPT_EVENTS) g_eventLost += g_lua != NULL;
    else {
        ScriptEvent *kept = &g_events[g_eventCount++];
        kept->index = *(uint32_t *)(event + 0x10);
        kept->count = n < MB_MAX_ARGS ? n : MB_MAX_ARGS;
        for (uint32_t i = 0; i < kept->count; i++)
            MbCopy(&kept->args[i], (const MbAny *)args + i);
    }
    ReleaseSRWLockExclusive(&g_eventLock);
    return g_eventNext(self, event);
}

static int ScriptHookEvents(void) {
    uint64_t *slot = (uint64_t *)ImgAddr(RVA_MB_EVENT_SLOT);
    DWORD old;
    if (g_eventNext) return 1;
    if (!MbKnown() || !VirtualProtect(slot, 8, PAGE_READWRITE, &old)) return 0;
    g_eventNext = (MbEventFn)*slot;
    InterlockedExchange64((volatile LONG64 *)slot,
                          (LONG64)(uintptr_t)ScriptEventRaised);
    VirtualProtect(slot, 8, old, &old);
    return 1;
}

static void ScriptForget(ScriptEvent *event) {
    for (uint32_t i = 0; i < event->count; i++) MbFree(&event->args[i]);
}

/* what came in since the last frame. a handler can raise more, and
   those wait for the next one */
static void ScriptCollectEvents(void) {
    AcquireSRWLockExclusive(&g_eventLock);
    uint32_t lost = g_eventLost;
    g_toldCount = g_eventCount;
    memcpy(g_told, g_events, g_eventCount * sizeof *g_told);
    g_eventCount = g_eventLost = 0;
    ReleaseSRWLockExclusive(&g_eventLock);
    g_toldNext = 0;
    if (lost) PLog("script: %u events were too many for one frame", lost);
}

static void ScriptDropEvents(int release) {
    for (; release && g_toldNext < g_toldCount; g_toldNext++)
        ScriptForget(&g_told[g_toldNext]);
    ScriptCollectEvents();
    for (; release && g_toldNext < g_toldCount; g_toldNext++)
        ScriptForget(&g_told[g_toldNext]);
    g_toldNext = g_toldCount = 0;
}

/* the next event, as its name and what it is about */
static int ScriptTake(lua_State *L) {
    if (g_toldNext == g_toldCount) return 0;
    ScriptEvent *event = &g_told[g_toldNext++];
    uint64_t events = MbList(g_luaEngine, MB_DATA_EVENTS);
    int known = event->index < MbCount(events);
    lua_pushstring(L, known ? MbName(MbRead(events + event->index * 8ull))
                            : "");
    for (uint32_t i = 0; i < event->count; i++) ScriptPush(L, &event->args[i]);
    ScriptForget(event);
    return 1 + (int)event->count;
}

/* ---- keeping a runaway script from freezing the server ---- */

static void ScriptStop(lua_State *L, lua_Debug *at) {
    (void)at;
    luaL_error(L, "took longer than %d ms", SCRIPT_BUDGET_MS);
}

static DWORD WINAPI ScriptWatch(void *unused) {
    (void)unused;
    for (;;) {
        Sleep(SCRIPT_WATCH_MS);
        LONG64 due = InterlockedCompareExchange64(&g_luaDue, 0, 0);
        if (due <= 0 || (LONG64)GetTickCount64() < due) continue;
        if (InterlockedCompareExchange64(&g_luaDue, SCRIPT_LATE, due) != due)
            continue;
        lua_sethook(g_lua, ScriptStop,
                    LUA_MASKCALL | LUA_MASKLINE | LUA_MASKCOUNT, 1);
        InterlockedExchange(&g_luaStopped, 1);
    }
    return 0;
}

/* calls one of the prelude's functions, whose arguments are pushed */
static void ScriptRun(int which, int args) {
    lua_State *L = g_lua;
    lua_pushvalue(L, which);
    lua_insert(L, -args - 1);
    InterlockedExchange64(&g_luaDue, GetTickCount64() + SCRIPT_BUDGET_MS);
    int failed = lua_pcall(L, args, 0, 0);
    if (InterlockedExchange64(&g_luaDue, 0) == SCRIPT_LATE) {
        while (!InterlockedExchange(&g_luaStopped, 0)) Sleep(0);
        lua_sethook(L, NULL, 0, 0);
        lua_settop(L, SCRIPT_DROP);
        lua_pushvalue(L, SCRIPT_DROP);
        failed = lua_pcall(L, 0, 0, 0);
    }
    if (failed) PLog("script: %s", lua_tostring(L, -1));
    lua_settop(L, SCRIPT_DROP);
}

/* ---- a match's script, from its start to its end ---- */

/* only what cannot reach files, other programs or the DLL itself */
static void ScriptLibraries(lua_State *L) {
    static const luaL_Reg open[] = {
        {"", luaopen_base}, {LUA_TABLIBNAME, luaopen_table},
        {LUA_STRLIBNAME, luaopen_string}, {LUA_MATHLIBNAME, luaopen_math},
        {LUA_BITLIBNAME, luaopen_bit}, {LUA_JITLIBNAME, luaopen_jit},
        {LUA_DBLIBNAME, luaopen_debug}};
    for (size_t i = 0; i < sizeof open / sizeof *open; i++) {
        lua_pushcfunction(L, open[i].func);
        lua_pushstring(L, open[i].name);
        lua_call(L, 1, 0);
    }
}

static int ScriptOpen(lua_State *L) {
    static const luaL_Reg any[] = {{"__gc", ScriptAnyFree},
                                   {"__eq", ScriptAnyEqual},
                                   {"__tostring", ScriptAnyName},
                                   {NULL, NULL}};
    luaL_newmetatable(L, SCRIPT_ANY);
    luaL_register(L, NULL, any);
    lua_pushliteral(L, "locked");
    lua_setfield(L, -2, "__metatable");
    lua_settop(L, 0);
    ScriptLibraries(L);
    if (luaL_loadbuffer(L, SCRIPT_PRELUDE, sizeof SCRIPT_PRELUDE - 1,
                        "=prelude")) return lua_error(L);
    lua_pushcfunction(L, ScriptFind);
    lua_pushcfunction(L, ScriptLog);
    lua_pushcfunction(L, ScriptClock);
    lua_pushcfunction(L, ScriptTake);
    lua_call(L, 4, SCRIPT_DROP);
    return SCRIPT_DROP;
}

static void ScriptClose(void) {
    lua_State *L = g_lua;
    if (!L) return;
    g_luaOrphan = MbEngine() != g_luaEngine;
    g_lua = NULL;
    memset(g_teamTickets, 0, sizeof g_teamTickets);
    ScriptDropEvents(!g_luaOrphan);
    lua_close(L);
    g_luaOrphan = 0;
}

static void ScriptStart(void) {
    static int watching;
    /* compiled Lua starts with an escape, and can crash the game */
    lua_State *L = g_scriptLen && g_script[0] != 27 ? luaL_newstate() : NULL;
    if (!L) return;
    lua_pushcfunction(L, ScriptOpen);
    if (lua_pcall(L, 0, SCRIPT_DROP, 0)) {
        PLog("script: %s", lua_tostring(L, -1));
        lua_close(L);
        return;
    }
    g_lua = L;
    if (!watching) watching = CreateThread(NULL, 0, ScriptWatch, NULL, 0,
                                           NULL) != NULL;
    lua_pushlstring(L, g_script, g_scriptLen);
    ScriptRun(SCRIPT_LOAD, 1);
}

/* every server frame, on the game thread */
static void ScriptTick(void) {
    if (!ScriptHookEvents()) return;
    AcquireSRWLockExclusive(&g_textsLock);
    if (g_textsNew && MbSetRules(g_texts, g_textsLen)) g_textsNew = 0;
    ReleaseSRWLockExclusive(&g_textsLock);
    uint64_t engine = MbEngine();
    if (engine != g_luaEngine) {
        ScriptClose();
        g_luaEngine = engine;
        if (engine) ScriptStart();
    }
    if (!g_lua) return;
    ScriptSettleTickets();
    if (g_toldNext == g_toldCount) ScriptCollectEvents();
    ScriptRun(SCRIPT_TICK, 0);
}

static void ScriptReloadJob(void) {
    ScriptClose();
    g_luaEngine = 0;
    ScriptTick();
}

static void AdminScript(Resp *r, const char *arg) {
    if (*arg && strcmp(arg, "reload")) {
        RAppend(r, "usage: script [reload]\n");
        return;
    }
    if (*arg && !ArenaReloadExperience()) {
        RAppend(r, "the backend has no script for this match\n");
        return;
    }
    if (*arg && !RunOnGameThread(r, ScriptReloadJob, 8000)) return;
    if (!g_luaEngine) RAppend(r, "this mode has no script engine\n");
    else if (!g_lua) RAppend(r, "no script is running\n");
    else RAppend(r, "a script of %u bytes is running\n", g_scriptLen);
}
