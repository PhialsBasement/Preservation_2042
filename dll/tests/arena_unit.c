/* The server side Arena against a synthetic registry: no game. */
#include <windows.h>
#include <ctype.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct { char *buf; int len; } Resp;
typedef uint64_t (*MsgAlloc)(uint64_t size, uint64_t arena);
typedef void (*MsgPost)(uint64_t mgr, uint64_t msg, float delay);
#define RVA_MSG_ALLOC    1
#define RVA_MSG_POST     2
#define RVA_ARENA_CLIENT 3

static char g_last[512];
static int g_posts, g_applies, g_resets, g_unreadable;

static void PLog(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vsnprintf(g_last, sizeof g_last, fmt, ap);
    va_end(ap);
    printf("  %s\n", g_last);
}
static uint64_t ImgAddr(uint64_t rva);
static int CanRead(const void *p, size_t n) {
    (void)n;
    return !g_unreadable && (uintptr_t)p > 0x10000;
}
static int g_released;
static void BotsRelease(void) { g_released++; }
static void RefreshRanges(void) {}
static void RInit(Resp *r) { r->buf = ""; r->len = 0; }
static void RFree(Resp *r) { (void)r; }
static int RunOnGameThread(Resp *r, void (*job)(void), int ms) {
    (void)r; (void)ms;
    job();
    return 1;
}

#include "../runtime/arena.inc"

/* as many entries as the live registry holds */
#define ENTRIES 24100
#define OURS    20000
static uint8_t g_defs[ENTRIES][0x48];
static uint64_t g_defList[ENTRIES], g_values[ENTRIES][2];
static uint32_t g_data[ENTRIES];
static uint64_t g_holder[2], g_valObj[3], g_defObj[3], g_reg[3], g_regAt;
static uint64_t g_bus[8], g_busAt, g_heap, g_msg[8];
static uint64_t *g_obj;

static void Reset(uint64_t mutators) {
    (void)mutators;
    g_resets++;
    for (int i = 0; i < ENTRIES; i++) g_data[i] = 7;
}
/* mov rcx,[rcx] as the game's own starts, then on to Reset */
static uint8_t *g_resetCode;
static void MakeResetCode(void) {
    void *to = (void *)&Reset;
    g_resetCode = VirtualAlloc(NULL, 0x1000, MEM_COMMIT | MEM_RESERVE,
                               PAGE_EXECUTE_READWRITE);
    memcpy(g_resetCode, "\x48\x8b\x09\x48\xb8", 5);
    memcpy(g_resetCode + 5, &to, 8);
    memcpy(g_resetCode + 13, "\xff\xe0", 2);
}
static void GameReset(void) {
    ((MutatorResetFn)(void *)g_resetCode)((uint64_t)g_obj + ARENA_MUTATORS);
}
static void Apply(uint64_t sub, const char *name, const uint8_t *data,
                  uint32_t len) {
    (void)data; (void)len;
    if (sub != (uint64_t)g_obj + 8 || strcmp(name, "GameArenaStream"))
        exit(20);
    g_applies++;
    for (int i = 0; i < 25; i++) g_data[OURS + i] = 100 + i;
}
static uint64_t Alloc(uint64_t size, uint64_t arena) {
    return size == MUTATOR_MSG_SIZE && arena == g_heap ? (uint64_t)g_msg : 0;
}
/* a player's connection and the engine's file sender on it */
static uint64_t g_conn[0xa200 / 8], g_slot;
static uint8_t g_sent[ARENA_MAX];
static uint32_t g_sentLen;
static int g_announced, g_queued, g_started, g_closed;
static void Announce(void *self, uint64_t msg) {
    (void)self; (void)msg;
    if (g_queued) exit(22);
    g_announced++;
}
static void BufferNew(void *buf, const void *data, uint64_t size,
                      const char *name) {
    if ((uintptr_t)buf % 16 || strcmp(name, "MemoryInBuffer")) exit(23);
    ((uint64_t *)buf)[32] = (uint64_t)data;
    ((uint64_t *)buf)[33] = (uint64_t)data + size;
}
static void BufferEnd(void *buf) { (void)buf; g_closed++; }
static void FilesQueue(uint64_t files, void *buf, const void *name) {
    const uint64_t *b = buf;
    if (files != (uint64_t)g_conn + 0xa010 ||
        memcmp(name, "GameArenaStream\0\0\0\0\0\0\0\0", 24)) exit(24);
    g_sentLen = (uint32_t)(b[33] - b[32]);
    memcpy(g_sent, (void *)b[32], g_sentLen);
    g_queued++;
}
static void FilesStart(uint64_t files) {
    if (files != (uint64_t)g_conn + 0xa010 || !g_queued) exit(25);
    g_started++;
}
static uint64_t MsgCtor(uint64_t msg) { return msg; }
static void Post(uint64_t mgr, uint64_t msg, float delay) {
    if (mgr != (uint64_t)g_bus + 0x18 || msg != (uint64_t)g_msg || delay != 0)
        exit(21);
    g_posts++;
}
static uint64_t ImgAddr(uint64_t rva) {
    switch (rva) {
    case RVA_MUTATORS: return (uint64_t)&g_regAt;
    case RVA_MUTATOR_RESET: return (uint64_t)g_resetCode;
    case RVA_ARENA_CB: return (uint64_t)&Apply;
    case RVA_MSG_ALLOC: return (uint64_t)&Alloc;
    case RVA_MSG_POST: return (uint64_t)&Post;
    case RVA_MUTATOR_MSG_CTOR: return (uint64_t)&MsgCtor;
    case RVA_SERVER_BUS: return (uint64_t)&g_busAt;
    case RVA_ARENA_CLIENT: return (uint64_t)&g_heap;
    case RVA_ANNOUNCE_SLOT: return (uint64_t)&g_slot;
    case RVA_ANNOUNCE: return (uint64_t)&Announce;
    case RVA_BUFFER_NEW: return (uint64_t)&BufferNew;
    case RVA_BUFFER_END: return (uint64_t)&BufferEnd;
    case RVA_FILES_QUEUE: return (uint64_t)&FilesQueue;
    case RVA_FILES_START: return (uint64_t)&FilesStart;
    default: return 0x7700000000ull + rva;
    }
}

static void Check(int ok, const char *what) {
    printf("%s %s\n", ok ? "ok  " : "FAIL", what);
    if (!ok) exit(1);
}

static void WriteServerFile(const char *level, const char *hex) {
    FILE *f = fopen("bf2042_arena_server.txt", "w");
    fprintf(f, "%s\nGameMode=Breakthrough0\n%s\n", level, hex);
    fclose(f);
}

/* the backend, holding four Arenas, or away */
static int g_backendAway, g_spare;
/* the smallest Arena with a setting in it: one list, holding one
   setting, holding only its id, which is the last byte */
#define HELD_SIZE 6
#define HELD_ID   5
/* what the backend says the match's experience is now */
static uint8_t g_experience[8];
static int g_experienceLen;
static int ArenaFetch(const char *name, int spare, uint8_t *out,
                      uint32_t max) {
    if (!name) {
        memcpy(out, g_experience, g_experienceLen);
        return g_experienceLen;
    }
    g_spare = spare;
    static const struct { const char *name; uint8_t id; } HELD[] = {
        {"breakthroughpvevp", 9}, {"breakthrough", 8},
        {"conquest", 1}, {"conquestsmall", 3},
    };
    if (g_backendAway) return -1;
    for (int i = 0; i < 4; i++)
        if (!strcmp(name, HELD[i].name) && HELD_SIZE <= max) {
            memcpy(out, "\x0a\x04\x0a\x02\x08", HELD_ID);
            out[HELD_ID] = HELD[i].id;
            return HELD_SIZE;
        }
    return 0;
}

/* an admin's level change, with no match behind it */
static void LevelCommand(const char *hex) {
    char used[96];
    WriteServerFile("Lvl/A", hex);
    ArenaServerPrepare("Lvl/A", "GameMode=Breakthrough0");
    uint32_t before = g_srvArenaLen;

    Check(ArenaChoose("Breakthrough0", 1, "", used, sizeof used) &&
          g_srvArenaLen == before && !strcmp(used, "kept from this match"),
          "same mode: the Arena is kept");
    int applied = g_applies;
    ArenaServerPrepare("Lvl/B", "GameMode=Breakthrough0");
    Check(g_applies == applied + 1 && !g_arenaChosen,
          "kept Arena goes on, though the file names another level");

    g_data[OURS + 3] = 555;
    g_data[4000] = 555;
    Check(ArenaChoose("Conquest0", 0, "", used, sizeof used) &&
          !strcmp(used, "conquest") && g_srvArenaLen == HELD_SIZE &&
          g_sendArenaLen == HELD_SIZE && !g_spare, "new mode: its own Arena, players too");
    ArenaServerPrepare("Lvl/B", "GameMode=Conquest0");
    Check(g_data[4000] == 7, "the last Arena's leftovers are cleared");

    Check(ArenaChoose("Breakthrough0", 0, "", used, sizeof used) &&
          !strcmp(used, "breakthroughpvevp"), "the PvEvP one comes first");
    Check(ArenaChoose("Conquest0", 0, "conquestsmall", used, sizeof used) &&
          g_srvArena[HELD_ID] == 3, "a named Arena wins");
    Check(!ArenaChoose("Conquest0", 0, "nothere", used, sizeof used) &&
          g_srvArena[HELD_ID] == 3, "a missing name changes nothing");
    g_backendAway = 1;
    Check(!ArenaChoose("Conquest0", 0, "", used, sizeof used) &&
          g_srvArena[HELD_ID] == 3 && strstr(used, "did not answer"),
          "no backend: a new mode is refused, nothing changes");
    Check(ArenaChoose("Conquest0", 1, "", used, sizeof used),
          "no backend: the same mode still works");
    g_backendAway = 0;
    Check(ArenaChoose("Onslaught0", 0, "", used, sizeof used) &&
          !g_srvArenaLen && g_sendArena[HELD_ID] == 8 && g_spare,
          "no Arena for the mode: server defaults, players still get one");
    ArenaServerPrepare("Lvl/B", "GameMode=Onslaught0");
    Check(!g_srvArenaOn, "and the server is back to defaults");

    SwapBegin("Lvl/B");
    SwapStep(0, "Lvl/B");
    Check(g_swapState == SWAP_POSTED, "the old map's done is no arrival");
    SwapStep(1, "Lvl/B");
    Check(g_swapState == SWAP_LOADING, "the load is seen starting");
    SwapStep(1, "Lvl/B");
    SwapStep(0, "Lvl/A");
    Check(g_swapState == SWAP_LOADING, "another map is no arrival either");
    SwapStep(0, "Lvl/B");
    Check(g_swapState == SWAP_NONE && strstr(g_last, "loaded in"),
          "loaded once the new map is up");
}

int main(int argc, char **argv) {
    static char hex[ARENA_MAX * 2 + 2];
    if (argc != 2) return 2;
    FILE *f = fopen(argv[1], "r");
    if (!f || !fgets(hex, sizeof hex, f)) return 3;
    rewind(f);
    static uint8_t raw[ARENA_MAX];
    uint32_t len = ArenaReadHex(f, raw, sizeof raw);
    fclose(f);
    uint32_t ids[ARENA_IDS_MOST];
    Check(len == 392, "EA's Arena is 392 bytes");
    Check(ArenaIds(raw, len, ids, ARENA_IDS_MOST) == 25, "25 ids in it");
    Check(ids[0] == 0x9a3683c0 && ids[21] == 0x6e8ddbd0 &&
          ids[24] == 0xf570984d, "ids are the known ones");
    Check(ArenaIds(raw, 40, ids, ARENA_IDS_MOST) == 0, "cut short: none");
    ArenaIds(raw, len, ids, ARENA_IDS_MOST);

    for (int i = 0; i < ENTRIES; i++) {
        g_defList[i] = (uint64_t)g_defs[i];
        *(uint32_t *)(g_defs[i] + DEF_INDEX) = i;
        *(uint32_t *)(g_defs[i] + DEF_TYPE) = MUTATOR_INT;
        *(uint32_t *)(g_defs[i] + DEF_ID) = i + 1;
        g_values[i][1] = (uint64_t)&g_data[i];
        g_data[i] = 7;
    }
    for (int i = 0; i < 25; i++)
        *(uint32_t *)(g_defs[OURS + i] + DEF_ID) = ids[i];
    g_defObj[1] = (uint64_t)g_defList;
    g_defObj[2] = (uint64_t)(g_defList + ENTRIES);
    g_valObj[1] = (uint64_t)g_values;
    g_holder[1] = (uint64_t)g_valObj;
    g_reg[0] = (uint64_t)g_holder;
    g_reg[2] = (uint64_t)g_defObj;
    g_regAt = (uint64_t)g_reg;
    g_busAt = (uint64_t)g_bus;
    g_heap = 0x1234;
    g_obj = calloc(1, ARENA_OBJ_SIZE);
    g_obj[0] = ImgAddr(RVA_ARENA_VT);
    g_obj[1] = ImgAddr(RVA_ARENA_VT_CB);
    g_obj[2] = ImgAddr(RVA_ARENA_VT_MSG);
    g_obj[ARENA_MUTATORS / 8] = (uint64_t)g_defObj;

    MakeResetCode();
    GameReset();
    Check(g_resets == 1, "the game's reset runs with no Arena");
    g_resets = 0;

    const char *incl = "GameMode=Breakthrough0";
    WriteServerFile("Lvl/A", "");
    ArenaServerPrepare("Lvl/A", incl);
    Check(!g_applies && !g_resets, "no Arena: server untouched");
    WriteServerFile("Lvl/B", hex);
    ArenaServerPrepare("Lvl/A", incl);
    Check(!g_applies, "a file for another level is ignored");
    Check(!g_released, "no Arena: forced bots are left as they are");
    WriteServerFile("Lvl/A", hex);
    ArenaServerPrepare("Lvl/A", incl);
    Check(g_applies == 1 && strstr(g_last, "25 readable") != NULL,
          "applied and read back past 4096 entries");
    Check(g_released == 1, "an Arena releases forced bots");
    g_data[5] = 99;
    ArenaServerVerify("loaded");
    Check(g_applies == 1 && !g_posts, "other settings moving is no wipe");
    GameReset();
    Check(!g_resets && g_data[OURS] == 100, "the game's reset is held off");
    ArenaServerGuard();
    Check(g_applies == 1, "guard: nothing to do");
    Reset(0);
    ArenaServerGuard();
    Check(g_applies == 2 && g_posts == 1 && g_data[OURS] == 100,
          "guard: a wipe during the load is undone at once");
    g_unreadable = 1;
    ArenaServerGuard();
    ArenaServerVerify("loaded");
    g_unreadable = 0;
    Check(g_applies == 2, "unreadable: left alone");
    ArenaServerGuard();
    Reset(0);
    ArenaServerVerify("loaded");
    Check(g_applies == 3 && g_posts == 2, "a late wipe is redone too");
    LARGE_INTEGER f0, t0, t1;
    QueryPerformanceFrequency(&f0);
    QueryPerformanceCounter(&t0);
    for (int i = 0; i < 100; i++) ArenaServerGuard();
    QueryPerformanceCounter(&t1);
    printf("guard: %.2f ms a frame\n",
           (double)(t1.QuadPart - t0.QuadPart) * 10.0 / f0.QuadPart);
    g_resets = 0;
    WriteServerFile("Lvl/A", "");
    ArenaServerPrepare("Lvl/A", incl);
    Check(g_resets == 1 && !g_srvArenaOn, "next mode has none: defaults");
    ArenaServerVerify("loaded");
    ArenaServerGuard();
    Check(g_applies == 3, "and nothing is put back");

    g_slot = 5;
    ArenaInstallSender();
    Check(g_slot == 5, "an unexpected handler is left alone");
    g_slot = (uint64_t)&Announce;
    ArenaInstallSender();
    Check(g_slot == (uint64_t)&ArenaAnnounce, "handler installed");
    f = fopen("bf2042_arena.txt", "w");
    fputs(hex, f);
    fclose(f);
    ArenaServerPrepare("Lvl/A", incl);
    uint64_t msg[8] = {0};
    AnnounceFn joining = (AnnounceFn)g_slot;
    msg[6] = (uint64_t)g_conn;
    joining(NULL, (uint64_t)msg);
    Check(g_announced == 1 && !g_queued, "other messages pass through");
    ((uint32_t *)msg)[3] = MSG_PLAYER_JOINING;
    joining(NULL, (uint64_t)msg);
    Check(g_announced == 2 && !g_queued, "no file sender: nothing sent");
    g_conn[0xa010 / 8] = ImgAddr(RVA_FILES_VT);
    joining(NULL, (uint64_t)msg);
    Check(g_announced == 3 && g_queued == 1 && g_started == 1 &&
          g_closed == 1, "announced, queued, started, in that order");
    Check(g_sentLen == len && !memcmp(g_sent, raw, len),
          "the player is sent the same bytes EA sent");
    g_queued = 0;
    ArenaSendAgain((uint64_t)g_conn);
    Check(g_announced == 4 && g_queued == 1 && g_sentLen == len,
          "a player who is in already is sent it like one who joins");

    /* a script of two bytes in field 100 */
    static const uint8_t script[] = {0xa2, 0x06, 2, 'h', 'i'};
    static uint8_t both[ARENA_MAX];
    memcpy(both, raw, len);
    memcpy(both + len, script, sizeof script);
    Check(ArenaTakeScript(both, len + sizeof script) == len &&
          g_scriptLen == 2 && !strcmp(g_script, "hi"),
          "the script comes off, and the settings stay whole");
    Check(ArenaTakeScript(raw, len) == len && !g_script,
          "an Arena without one ends the last match's script");
    Check(!ArenaReloadExperience(), "a match without an experience");
    memcpy(g_experience, script, g_experienceLen = sizeof script);
    Check(ArenaReloadExperience() && !strcmp(g_script, "hi"),
          "a reload brings its script");
    /* field 3, as an experience with only texts sends it */
    static const uint8_t texts[] = {0x1a, 3, 0x1a, 1, 'x'};
    ArenaKeepTexts(texts, sizeof texts);
    Check(g_textsLen == 1 && !strcmp(g_texts, "x") && g_textsNew,
          "the server keeps the texts too");
    /* EA closes an Arena with a mod that only has a size of -1 */
    ArenaKeepTexts(raw, len);
    Check(!g_texts && !g_textsLen, "EA's own Arena has none");
    Check(ArenaForServer(raw, len) == len &&
          !ArenaForServer(texts, sizeof texts),
          "texts alone are for the players, not for the server");
    LevelCommand(hex);
    puts("PASS: server Arena");
    return 0;
}
