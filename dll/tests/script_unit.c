/* A script against a made up game, whose Portal engine is laid out in
   memory as the real one is. Each test hands over an Arena with a script
   in it, starts a match and looks at what the game was asked to do. */
#include "../bf2042_repl.c"
#include <assert.h>

#define IMAGE_SIZE 0x6100000
#define MATCH_HEAP 0x10000
#define VALUE_SIZE 32
/* what a runaway script may cost: its budget, and a slow machine */
#define STOPPED_WITHIN_MS (SCRIPT_BUDGET_MS * 8)

enum { PLAYER_TYPE = RVA_TYPE_ENUM + 0x1000, VECTOR_TYPE = PLAYER_TYPE + 8 };
enum { ACTION_KILL, ACTION_TELEPORT, ACTION_WAIT };
enum { VALUE_VECTOR, VALUE_EQUALS, VALUE_PLAYERS };
enum { EVENT_DEPLOYED, EVENT_DIED };

static uint8_t *g_game, *g_heap;
static uint64_t g_used, g_engine, g_deployed;
static volatile LONG g_valuesAlive;

/* what the game was asked to do last */
static struct { int kills, teleports, player; float x, y, z; } g_asked;

typedef struct { uint64_t table[2]; int count; MbAny args[MB_MAX_ARGS]; } Store;

static void Put(uint64_t rva, const void *what, size_t size) {
    memcpy(g_game + rva, what, size);
}

static void Jump(uint64_t rva, void *to) {
    Put(rva, "\x48\xb8", 2);
    Put(rva + 2, &to, 8);
    Put(rva + 10, "\xff\xe0", 2);
}

static uint64_t Take(size_t size) {
    uint64_t at = (uint64_t)g_heap + g_used;
    g_used += (size + 15) & ~15ull;
    assert(g_used <= MATCH_HEAP);
    return at;
}

/* an array as the engine keeps it, its length just before it */
static uint64_t Array(uint32_t n, size_t stride) {
    uint64_t at = Take(16 + n * stride) + 16;
    *(uint32_t *)(at - 4) = n;
    return at;
}

/* ---- the game's own functions ---- */

static MbAny *AnyNew(MbAny *out, uint64_t type, const void *value) {
    out->type = type;
    out->data = (uint64_t)calloc(1, VALUE_SIZE);
    size_t size = type == ImgAddr(RVA_TYPE_ENUM) ? sizeof(MbEnum) :
                  type == ImgAddr(RVA_TYPE_NUMBER) ? 4 :
                  type == ImgAddr(RVA_TYPE_BOOLEAN) ? 1 :
                  type == ImgAddr(VECTOR_TYPE) ? 12 : 8;
    memcpy((void *)out->data, value, size);
    InterlockedIncrement(&g_valuesAlive);
    return out;
}

static MbAny *AnyCopy(MbAny *out, const MbAny *from) {
    return AnyNew(out, from->type, (const void *)from->data);
}

static uint64_t AnyFree(uint64_t type, uint64_t data) {
    assert(type);
    free((void *)data);
    InterlockedDecrement(&g_valuesAlive);
    return 0;
}

static uint64_t ArenaAlloc(uint64_t size, uint64_t arena) {
    assert(size == MB_STORE_SIZE && arena);
    return (uint64_t)calloc(1, sizeof(Store));
}

static uint64_t StoreAdd(uint64_t at, MbAny *value) {
    Store *store = (Store *)(at - 8);
    AnyCopy(&store->args[store->count++], value);
    return 0;
}

static uint64_t StoreFree(uint64_t at, uint32_t release) {
    Store *store = (Store *)(at - 8);
    for (int i = 0; i < store->count; i++) MbFree(&store->args[i]);
    if (release) free(store);
    return 0;
}

static uint64_t g_storeTable[14];
static uint64_t StoreNew(uint64_t at, uint64_t arena, uint32_t n) {
    assert(arena && !n);
    ((Store *)at)->table[1] = (uint64_t)g_storeTable;
    return at;
}

static int Takes(const Store *store, int n, const uint64_t *types) {
    if (store->count != n) return 0;
    for (int i = 0; i < n; i++)
        if (store->args[i].type != ImgAddr(types[i])) return 0;
    return 1;
}

static uint32_t Check(uint64_t engine, uint64_t at, uint32_t list,
                      uint32_t index) {
    static const uint64_t kill[] = {PLAYER_TYPE};
    static const uint64_t teleport[] = {PLAYER_TYPE, VECTOR_TYPE,
                                        RVA_TYPE_NUMBER};
    static const uint64_t vector[] = {RVA_TYPE_NUMBER, RVA_TYPE_NUMBER,
                                      RVA_TYPE_NUMBER};
    const Store *store = (const Store *)(at - 8);
    int fits;
    assert(engine == g_engine);
    if (list == MB_CHECK_ACTION)
        fits = index == ACTION_KILL ? Takes(store, 1, kill)
                                    : Takes(store, 3, teleport);
    else fits = index == VALUE_VECTOR ? Takes(store, 3, vector) :
                index == VALUE_EQUALS ? store->count == 2 : !store->count;
    return fits ? 0 : UINT32_MAX;
}

static uint64_t RunAction(uint64_t function, uint64_t *at, uint32_t index) {
    const Store *store = (const Store *)(*at - 8);
    assert(*(uint64_t *)function);
    g_asked.player = *(int *)store->args[0].data;
    if (index == ACTION_KILL) {
        g_asked.kills++;
        return 1;
    }
    memcpy(&g_asked.x, (void *)store->args[1].data, 12);
    g_asked.teleports++;
    return 1;
}

static uint64_t PlayerList(void) {
    static MbAny *items;
    static struct { uint64_t unused[3], items; } list;
    if (!items) {
        uint8_t *raw = calloc(1, 16 + 2 * sizeof *items);
        *(uint32_t *)(raw + 12) = 2;
        items = (MbAny *)(raw + 16);
        for (uint64_t id = 1; id <= 2; id++) {
            AnyNew(&items[id - 1], ImgAddr(PLAYER_TYPE), &id);
            InterlockedDecrement(&g_valuesAlive);   /* the game's own */
        }
    }
    list.items = (uint64_t)items;
    return (uint64_t)&list;
}

static uint64_t RunValue(uint64_t function, MbAny *out, uint64_t *at,
                         uint32_t index) {
    const Store *store = (const Store *)(*at - 8);
    assert(*(uint64_t *)function);
    if (index == VALUE_VECTOR) {
        float axis[3];
        for (int i = 0; i < 3; i++) axis[i] = *(float *)store->args[i].data;
        AnyNew(out, ImgAddr(VECTOR_TYPE), axis);
    } else if (index == VALUE_EQUALS) {
        uint8_t same = store->args[0].type == store->args[1].type &&
            !memcmp((void *)store->args[0].data, (void *)store->args[1].data,
                    8);
        AnyNew(out, ImgAddr(RVA_TYPE_BOOLEAN), &same);
    } else {
        uint64_t list = PlayerList();
        AnyNew(out, ImgAddr(RVA_TYPE_ARRAY), &list);
    }
    return (uint64_t)out;
}

static uint64_t Context(uint64_t context) { return context; }

/* where the game keeps a level's rules: its table, and what was set */
static char g_rules[64];
static uint64_t SetRules(uint64_t rules, const void *text) {
    const struct { const char *text; uint32_t len; } *full = text;
    int is_short = !(((const uint8_t *)text)[15] & 0x80);
    assert(rules);
    snprintf(g_rules, sizeof g_rules, "%.*s",
             is_short ? 0 : (int)full->len, is_short ? "" : full->text);
    return rules;
}

static int g_passedOn;
static uint64_t GameEvent(uint64_t self, uint64_t event) {
    assert(self && event);
    g_passedOn++;
    return 0;
}

/* ---- a match ---- */

static uint64_t Item(const char *name, uint64_t class, uint64_t function) {
    uint64_t item = Take(0x60);
    *(uint64_t *)item = class;
    *(const char **)(item + MB_ITEM_NAME) = name;
    *(uint64_t *)(item + MB_ITEM_FUNCTION) = function;
    return item;
}

static uint64_t List(uint32_t n, const uint64_t *items) {
    uint64_t list = Take(0x50), all = Array(n, 8);
    memcpy((void *)all, items, n * 8);
    *(uint64_t *)(list + MB_LIST_ITEMS) = all;
    return list;
}

static uint64_t EnumList(void) {
    uint64_t item = Item("GetPosition", 1, 0);
    uint64_t list = Item("SoldierStateVector", 2, 0);
    uint64_t parts = Array(1, MB_ENUM_PART_SIZE);
    *(uint64_t *)parts = List(1, &item);
    *(uint64_t *)(list + MB_ENUM_PARTS) = parts;
    return List(1, &list);
}

static void StartMatch(void) {
    enum { BUILT_IN = 1, ACTION, VALUE, OTHER };
    static uint64_t function = 1;
    uint64_t run = (uint64_t)&function;
    g_used = 0;
    memset(g_heap, 0, MATCH_HEAP);
    uint64_t actions[] = {Item("Kill", ACTION, run),
                          Item("Teleport", ACTION, run),
                          Item("Wait", BUILT_IN, run)};
    uint64_t values[] = {Item("CreateVector", VALUE, run),
                         Item("Equals", VALUE, run),
                         Item("AllPlayers", VALUE, run)};
    uint64_t events[] = {Item("OnPlayerDeployed", OTHER, 0),
                         Item("OnPlayerDied", OTHER, 0)};
    uint64_t types[] = {Item("Player", OTHER, 0)};
    *(uint64_t *)(types[0] + MB_TYPE_INFO) = ImgAddr(PLAYER_TYPE);
    uint64_t data = Take(0x80);
    *(uint64_t *)(data + MB_DATA_ACTIONS) = List(3, actions);
    *(uint64_t *)(data + MB_DATA_VALUES) = List(3, values);
    *(uint64_t *)(data + MB_DATA_EVENTS) = List(2, events);
    *(uint64_t *)(data + MB_DATA_TYPES) = List(1, types);
    *(uint64_t *)(data + MB_DATA_ENUMS) = EnumList();
    g_engine = Take(0x40);
    *(uint64_t *)(g_engine + MB_ENGINE_DATA) = data;
    *(uint64_t *)(g_engine + MB_ENGINE_ARENA) = 1;
    uint64_t inner = g_engine + 8;
    Put(RVA_MB_ENGINE, &inner, 8);
    memset(&g_asked, 0, sizeof g_asked);
    ScriptTick();
}

static void EndMatch(void) {
    uint64_t none = 0;
    Put(RVA_MB_ENGINE, &none, 8);
    ScriptTick();
    assert(!g_lua);
}

static void Raise(uint32_t event, uint64_t player) {
    uint64_t raised[3] = {Array(1, sizeof(MbAny)), 0, event};
    MbAny *who = (MbAny *)raised[0];
    AnyNew(who, ImgAddr(PLAYER_TYPE), &player);
    ((MbEventFn)*(uint64_t *)ImgAddr(RVA_MB_EVENT_SLOT))(1, (uint64_t)raised);
    MbFree(who);
}

/* the script as the backend sends it: field 100, its length, itself */
static void Send(const char *lua) {
    uint8_t arena[2048] = {0xa2, 0x06};
    uint32_t size = (uint32_t)strlen(lua), at = 2;
    assert(size < sizeof arena - 8);
    arena[at++] = (uint8_t)(size | 0x80);
    arena[at++] = (uint8_t)(size >> 7);
    memcpy(arena + at, lua, size);
    assert(ArenaTakeScript(arena, at + size) == 0);
}

static void Play(const char *lua) {
    Send(lua);
    StartMatch();
}

/* ---- what is expected ---- */

static void TestDeployedPlayerIsTeleported(void) {
    Play("return { OnPlayerDeployed = function(player)\n"
         "  mod.Teleport(player, mod.CreateVector(1, 100.5, -3), 0)\n"
         "end }");
    Raise(EVENT_DEPLOYED, 7);
    assert(!g_asked.teleports);   /* not inside the game's own event */
    ScriptTick();
    assert(g_asked.teleports == 1 && g_asked.player == 7);
    assert(g_asked.x == 1 && g_asked.y == 100.5f && g_asked.z == -3);
    EndMatch();
}

static void TestListsAndEqualPlayers(void) {
    Play("return { OnPlayerDied = function(dead)\n"
         "  for _, player in ipairs(mod.AllPlayers()) do\n"
         "    if player ~= dead then mod.Kill(player) end\n"
         "  end\n"
         "  assert(mod.CountOf(mod.AllPlayers()) == 2)\n"
         "  assert(tostring(dead) == 'Player')\n"
         "  assert(mod.SoldierStateVector.GetPosition)\n"
         "  mod.Kill(dead)\n"
         "end }");
    Raise(EVENT_DIED, 1);
    ScriptTick();
    assert(g_asked.kills == 2 && g_asked.player == 1);
    EndMatch();
}

static void TestTimerRunsWhenDue(void) {
    Play("return { OnPlayerDeployed = function(player)\n"
         "  setTimeout(function() mod.Kill(player) end, 100)\n"
         "  clearTimeout(setTimeout(function() mod.Kill(player) end, 0))\n"
         "end }");
    Raise(EVENT_DEPLOYED, 3);
    ScriptTick();
    assert(!g_asked.kills);
    Sleep(150);
    ScriptTick();
    ScriptTick();
    assert(g_asked.kills == 1 && g_asked.player == 3);
    EndMatch();
}

static void TestMistakesEndOnlyThatHandler(void) {
    Play("return { OnPlayerDeployed = function(player)\n"
         "  assert(not pcall(mod.Kill, 5))\n"
         "  assert(not pcall(mod.Kill))\n"
         "  assert(not pcall(mod.Kill, {}))\n"
         "  assert(not pcall(mod.Kill, 1,2,3,4,5,6,7,8,9))\n"
         "  assert(mod.Wait == nil and mod.NoSuchThing == nil)\n"
         "  error('on purpose')\n"
         "end, OnPlayerDied = mod.Kill }");
    Raise(EVENT_DEPLOYED, 4);
    Raise(EVENT_DIED, 4);
    ScriptTick();
    assert(g_asked.kills == 1);
    EndMatch();
}

static void TestScriptsCannotReachTheComputer(void) {
    Play("for _, name in ipairs({'io', 'os', 'ffi', 'package', 'require',\n"
         "    'load', 'loadstring', 'loadfile', 'dofile', 'jit'}) do\n"
         "  assert(_G[name] == nil, name)\n"
         "end\n"
         "assert(not debug.getregistry and not debug.getupvalue)\n"
         "return { OnPlayerDeployed = mod.Kill }");
    Raise(EVENT_DEPLOYED, 1);
    ScriptTick();
    assert(g_asked.kills == 1);
    EndMatch();
    Play("\x1bLJ compiled");
    assert(!g_lua);
    EndMatch();
}

/* each one never ends by itself, and is not run again */
static void TestEndlessScriptIsStopped(const char *endless) {
    char lua[256];
    snprintf(lua, sizeof lua, "return { OnPlayerDeployed = function()\n"
             "%s\nend, OnPlayerDied = mod.Kill }", endless);
    Play(lua);
    ULONGLONG start = GetTickCount64();
    Raise(EVENT_DEPLOYED, 1);
    ScriptTick();
    assert(GetTickCount64() - start < STOPPED_WITHIN_MS);
    start = GetTickCount64();
    Raise(EVENT_DEPLOYED, 1);
    Raise(EVENT_DIED, 6);
    ScriptTick();
    assert(GetTickCount64() - start < SCRIPT_BUDGET_MS);
    assert(!g_asked.kills);
    EndMatch();
}

static void TestServerIsToldTheTexts(void) {
    static const char texts[] = "{\"texts\": [\"Hello\"]}";
    uint8_t arena[64] = {ARENA_MOD << 3 | 2, sizeof texts + 1,
                         ARENA_MOD_TEXT << 3 | 2, sizeof texts - 1};
    memcpy(arena + 4, texts, sizeof texts - 1);
    ArenaKeepTexts(arena, sizeof texts + 3);
    ScriptTick();
    assert(!strcmp(g_rules, texts));
    ArenaKeepTexts(arena, 0);       /* the next match has no experience */
    ScriptTick();
    assert(!g_rules[0]);
}

static void TestReloadRunsTheNewScript(void) {
    Play("return {}");
    Send("return { OnPlayerDeployed = mod.Kill }");
    ScriptReloadJob();
    Raise(EVENT_DEPLOYED, 1);
    ScriptTick();
    assert(g_asked.kills == 1);
    EndMatch();
}

static void TestNothingLeaks(void) {
    /* values of a match that ended are left alone, so count from here */
    LONG aliveBefore = g_valuesAlive;
    Play("return { OnPlayerDeployed = function(player)\n"
         "  mod.Teleport(player, mod.CreateVector(1, 2, 3), 0)\n"
         "  mod.AllPlayers()\n"
         "end }");
    LONG atStart = g_valuesAlive;
    for (int i = 0; i < 2000; i++) {
        Raise(EVENT_DEPLOYED, 1);
        ScriptTick();
        g_used = g_used > MATCH_HEAP / 2 ? g_deployed : g_used;
    }
    assert(g_asked.teleports == 2000);
    lua_gc(g_lua, LUA_GCCOLLECT, 0);
    assert(g_valuesAlive <= atStart);
    ScriptClose();      /* as a reload does, with the match still on */
    assert(g_valuesAlive == aliveBefore);
    g_luaEngine = 0;
    EndMatch();
}

static void MakeGame(void) {
    g_game = VirtualAlloc(NULL, IMAGE_SIZE, MEM_COMMIT | MEM_RESERVE,
                          PAGE_EXECUTE_READWRITE);
    g_heap = VirtualAlloc(NULL, MATCH_HEAP, MEM_COMMIT | MEM_RESERVE,
                          PAGE_READWRITE);
    assert(g_game && g_heap);
    g_imageBase = (void *)g_game;
    uint64_t event = ImgAddr(RVA_MB_EVENT), server = (uint64_t)g_heap;
    Put(RVA_MB_EVENT_SLOT, &event, 8);
    static uint64_t rulesTable[3], rules = (uint64_t)rulesTable;
    uint64_t place = (uint64_t)&rules;
    rulesTable[2] = (uint64_t)SetRules;
    Put(RVA_MB_RULES, &place, 8);
    Put(RVA_SERVER_ENGINE, &server, 8);
    Jump(RVA_MB_EVENT, GameEvent);
    Jump(RVA_MB_STORE_NEW, StoreNew);
    Jump(RVA_MB_CHECK, Check);
    Jump(RVA_MB_RUN_ACTION, RunAction);
    Jump(RVA_MB_RUN_VALUE, RunValue);
    Jump(RVA_ARENA_ALLOC, ArenaAlloc);
    Jump(RVA_ANY_NEW, AnyNew);
    Jump(RVA_ANY_COPY, AnyCopy);
    Jump(RVA_ANY_FREE, AnyFree);
    Jump(RVA_SCORE_CONTEXT, Context);
    g_storeTable[0] = (uint64_t)StoreFree;
    g_storeTable[5] = (uint64_t)StoreAdd;
}

int main(void) {
    g_log = stdout;
    MakeGame();
    StartMatch();       /* an Arena without a script: nothing runs */
    assert(!g_lua);
    g_deployed = g_used;
    EndMatch();
    TestDeployedPlayerIsTeleported();
    TestListsAndEqualPlayers();
    TestTimerRunsWhenDue();
    TestMistakesEndOnlyThatHandler();
    TestScriptsCannotReachTheComputer();
    TestEndlessScriptIsStopped("while true do end");
    TestEndlessScriptIsStopped("local n = 0 while true do n = n + 1 end");
    TestEndlessScriptIsStopped("while true do pcall(function()\n"
                               "  while true do end end) end");
    TestServerIsToldTheTexts();
    TestReloadRunsTheNewScript();
    TestNothingLeaks();
    assert(g_passedOn);  /* the game still gets its own events */
    puts("script: events, calls, timers, limits and reload verified");
    return 0;
}
