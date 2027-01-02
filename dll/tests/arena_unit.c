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
static uint32_t g_appliedLen;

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
static int g_scans;
static void RefreshRanges(void) { g_scans++; }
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
    (void)data;
    g_appliedLen = len;
    if (sub != (uint64_t)g_obj + 8 || strcmp(name, "GameArenaStream"))
        exit(20);
    g_applies++;
    for (int i = 0; i < 25; i++) g_data[OURS + i] = 100 + i;
}
static uint64_t Alloc(uint64_t size, uint64_t arena) {
    return size == MUTATOR_MSG_SIZE && arena == g_heap ? (uint64_t)g_msg : 0;
}
/* a player's connection and the engine's file sender on it */
static uint64_t g_conn[0xa200 / 8], g_slot, g_streamSlot;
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
    case RVA_ARENA_VT_CB: return (uint64_t)&g_streamSlot;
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
static int g_backendAway;
static int ArenaFetch(const char *name, uint8_t *out, uint32_t max) {
    static const struct { const char *name; uint8_t first; int len; } HELD[] = {
        {"breakthroughpvevp", 9, 5}, {"breakthrough", 8, 3},
        {"conquest", 1, 2}, {"conquestsmall", 3, 2},
    };
    if (g_backendAway) return -1;
    for (int i = 0; i < 4; i++)
        if (!strcmp(name, HELD[i].name) && (uint32_t)HELD[i].len <= max) {
            memset(out, HELD[i].first, HELD[i].len);
            return HELD[i].len;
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
          !strcmp(used, "conquest") && g_srvArenaLen == 2 &&
          g_sendArenaLen == 2, "new mode: its own Arena, players too");
    ArenaServerPrepare("Lvl/B", "GameMode=Conquest0");
    Check(g_data[4000] == 7, "the last Arena's leftovers are cleared");

    Check(ArenaChoose("Breakthrough0", 0, "", used, sizeof used) &&
          !strcmp(used, "breakthroughpvevp"), "the PvEvP one comes first");
    Check(ArenaChoose("Conquest0", 0, "conquestsmall", used, sizeof used) &&
          g_srvArena[0] == 3, "a named Arena wins");
    Check(!ArenaChoose("Conquest0", 0, "nothere", used, sizeof used) &&
          g_srvArena[0] == 3, "a missing name changes nothing");
    g_backendAway = 1;
    Check(!ArenaChoose("Conquest0", 0, "", used, sizeof used) &&
          g_srvArena[0] == 3 && strstr(used, "did not answer"),
          "no backend: a new mode is refused, nothing changes");
    Check(ArenaChoose("Conquest0", 1, "", used, sizeof used),
          "no backend: the same mode still works");
    g_backendAway = 0;
    Check(ArenaChoose("Onslaught0", 0, "", used, sizeof used) &&
          !g_srvArenaLen && g_sendArenaLen == 3,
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

static float AsFloat(uint32_t raw) {
    float f;
    memcpy(&f, &raw, 4);
    return f;
}

/* settings that are not mutators, in a field behind the Arena */
static void MoreSettings(const char *hex) {
    enum { VERSION = 15000, INTRO = 15001, FOOT = 15002, OTHER = 15003 };
    static uint8_t data[ARENA_MAX];
    static uint64_t list2[ENTRIES], values2[ENTRIES][2];
    static uint32_t data2[ENTRIES];
    static char file[ARENA_MAX * 2 + 2];
    static const struct { int at; uint32_t id, type, value; } OWN[] = {
        {VERSION, 0x2e40789c, MUTATOR_INT, 2},
        {INTRO, 0x0451f675, MUTATOR_BOOL, 0xaabbcc01},
        {FOOT, 0x8d1ccae9, MUTATOR_FLOAT, 0x41100000},
        {OTHER, 0x7b92c8ea, MUTATOR_INT, 77},
    };
    for (int i = 0; i < 4; i++) {
        *(uint32_t *)(g_defs[OWN[i].at] + DEF_ID) = OWN[i].id;
        *(uint32_t *)(g_defs[OWN[i].at] + DEF_TYPE) = OWN[i].type;
        g_data[OWN[i].at] = OWN[i].value;
    }
    FILE *f = fopen("more.hex", "r");
    if (!f) exit(4);
    uint32_t len = ArenaReadHex(f, data, sizeof data);
    fclose(f);
    for (uint32_t i = 0; i < len; i++) sprintf(file + 2 * i, "%02x", data[i]);
    uint32_t cut = MoreCut(data, len);
    Check(cut > 20 && cut < len && data[cut] == MORE_TAG,
          "the game's part ends where the other settings begin");
    for (uint32_t n = 0; n < len; n++) {
        static MoreSetting out[MORE_MOST];
        if (MoreCut(data, n) > n || MoreParse(data, n, out) > MORE_MOST)
            exit(26);
    }
    Check(1, "cut short anywhere: no harm");

    int applied = g_applies, posts = g_posts;
    WriteServerFile("Lvl/A", file);
    ArenaServerPrepare("Lvl/A", "GameMode=Breakthrough0");
    Check(g_applies == applied + 1 && g_appliedLen == cut,
          "the game is given its own part only");
    Check(g_data[VERSION] == 1, "a whole number is set");
    Check(g_data[INTRO] == 0xaabbcc00, "a yes or no sets its one byte");
    Check(AsFloat(g_data[FOOT]) == 2.5f, "a fraction is set");
    Check(g_data[OTHER] == 77, "one of another type is left alone");
    Check(g_posts == posts, "nothing to announce before the load");
    ArenaServerGuard();
    Check(g_posts == posts, "guard: nothing to do");

    /* the level load builds the registry again, elsewhere */
    for (int i = 0; i < ENTRIES; i++) {
        list2[i] = g_defList[i];
        data2[i] = g_data[i];
        values2[i][1] = (uint64_t)&data2[i];
    }
    for (int i = 0; i < 4; i++) data2[OWN[i].at] = OWN[i].value;
    g_defObj[1] = (uint64_t)list2;
    g_defObj[2] = (uint64_t)(list2 + ENTRIES);
    g_valObj[1] = (uint64_t)values2;
    Sleep(MORE_SCAN_MS + 50);
    ArenaServerGuard();
    Check(data2[VERSION] == 1 && data2[INTRO] == 0xaabbcc00 &&
          g_posts == posts + 1, "a registry built again gets them too");
    g_unreadable = 1;
    ArenaServerGuard();
    g_unreadable = 0;
    ArenaServerVerify("loaded");
    Check(data2[VERSION] == 1, "unreadable: left alone");
    /* two of them will never be found, and the rest is held all the same */
    data2[VERSION] = 2;
    ArenaServerGuard();
    Check(data2[VERSION] == 1, "held at once, whatever else is missing");
    int scans = g_scans;
    for (int i = 0; i < 20; i++) { Sleep(50); ArenaServerGuard(); }
    Check(g_scans > scans && g_scans <= scans + 5,
          "the missing ones are looked for");
    g_moreMissed = MORE_SOON;
    scans = g_scans;
    for (int i = 0; i < 20; i++) { Sleep(50); ArenaServerGuard(); }
    Check(g_scans <= scans + 1, "but not all the time");

    WriteServerFile("Lvl/A", hex);
    ArenaServerPrepare("Lvl/A", "GameMode=Breakthrough0");
    Check(data2[VERSION] == 2 && data2[INTRO] == 0xaabbcc01 &&
          data2[FOOT] == 0x41100000, "the next match has the game's own");
    Check(!g_moreCount && g_appliedLen == cut, "a plain Arena is whole");
    WriteServerFile("Lvl/A", file);
    ArenaServerPrepare("Lvl/A", "GameMode=Breakthrough0");
    WriteServerFile("Lvl/A", "");
    ArenaServerPrepare("Lvl/A", "GameMode=Breakthrough0");
    Check(data2[VERSION] == 2 && !g_srvArenaOn, "no Arena: the same");

    /* the player's side, out of the stream */
    g_streamSlot = 5;
    MoreInstallPlayer();
    Check(g_streamSlot == 5 && !g_morePlayerCb,
          "an unexpected callback is left alone");
    g_streamSlot = (uint64_t)&Apply;
    MoreInstallPlayer();
    Check(g_streamSlot == (uint64_t)(void *)&MorePlayerCb, "installed");
    ((ArenaCbFn)g_streamSlot)((uint64_t)g_obj + 8, ARENA_STREAM, data, len);
    Check(g_appliedLen == cut && data2[VERSION] == 1,
          "player: both parts out of one stream");
    data2[VERSION] = 2;
    Sleep(400);
    Check(data2[VERSION] == 1, "player: held while the level loads");
    ((ArenaCbFn)g_streamSlot)((uint64_t)g_obj + 8, ARENA_STREAM, data, cut);
    Check(g_appliedLen == cut && data2[VERSION] == 2,
          "player: the next match without them is as it was");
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
    LevelCommand(hex);
    MoreSettings(hex);
    puts("PASS: server Arena");
    return 0;
}
