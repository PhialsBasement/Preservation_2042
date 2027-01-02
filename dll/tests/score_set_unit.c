/* The admin port's score <team> <left> against made up rules, which
   count as the recorded matches did.

   Given a folder of pages read from a live game, named by their
   address in hex, the game's own setter runs instead of ours. */
#include "../bf2042_repl.c"
#include <assert.h>

#define IMAGE_SIZE 0x6100000
#define PROPERTY_BODY 0x3011b50

static uint8_t *g_game, *g_heap;
static uint64_t g_world[0x100], g_pm[0x100], g_used;
static volatile int g_stop;

/* an output of a rule as the game lays it out, and who reads it */
typedef struct Output {
    uint64_t vt;
    int32_t *cell;
    uint64_t type, owner;
    uint32_t name, flags;
    int32_t value;
    void (*reads[3])(int team, int32_t value);
    int team;
} Output;

static void Put(uint64_t rva, const void *what, size_t size) {
    memcpy(g_game + rva, what, size);
}

static void Jump(uint64_t rva, void *to) {
    Put(rva, "\x48\xb8", 2);
    Put(rva + 2, &to, 8);
    Put(rva + 10, "\xff\xe0", 2);
}

static void __attribute__((ms_abi))
PropertyBody(Output *out, const int32_t *value, char now) {
    assert(now == 1);
    *out->cell = *value;
    for (int i = 0; i < 3 && out->reads[i]; i++)
        out->reads[i](out->team, *out->cell);
}

static void Hand(Output *out, int32_t value) {
    uint64_t at = (uint64_t)out;
    ((PropertySetFn)ImgAddr(RVA_PROPERTY_SET))((uint64_t)&at, &value, 1);
}

/* what the setter does, for a run without the real one */
static void __attribute__((ms_abi)) SetBody(uint64_t entity, int32_t value) {
    uint64_t out = *(uint64_t *)(entity + 0xa8);
    if (out && *((Output *)out)->cell != value)
        ((PropertySetFn)ImgAddr(RVA_PROPERTY_SET))(entity + 0xa8, &value, 1);
    *(int32_t *)(entity + SYNCED_VALUE) = value;
}

static uint64_t Take(size_t size) {
    uint64_t at = (uint64_t)g_heap + g_used;
    g_used += (size + 15) & ~15ull;
    return at;
}

static uint64_t Bus(uint64_t parent) {
    uint64_t bus = Take(0x80);
    *(uint64_t *)(bus + BUS_PARENT) = parent;
    return bus;
}

static Output *MakeOutput(int team, void *one, void *two) {
    Output *out = (Output *)Take(sizeof *out);
    out->cell = &out->value;
    out->flags = 0x69;
    out->team = team;
    out->reads[0] = one;
    out->reads[1] = two;
    return out;
}

/* where the next counters come up instead, as a new level does that
   is given the memory of the last one */
static uint64_t g_again[8];

static uint64_t Count(uint32_t id, uint64_t bus, int32_t value, Output *in,
                      Output *out) {
    uint64_t at = 0, data = Take(0x20);
    for (int i = 0; i < 8 && !at; i++) {
        at = g_again[i];
        g_again[i] = 0;
    }
    if (!at) at = Take(0xb0);
    memset((void *)at, 0, 0xb0);
    *(uint32_t *)(data + SYNCED_DATA_ID) = id;
    *(uint64_t *)at = ImgAddr(RVA_SYNCED_INT_VT);
    *(uint64_t *)(at + SYNCED_BUS) = bus;
    *(uint64_t *)(at + SYNCED_DATA) = data;
    *(int32_t *)(at + SYNCED_VALUE) = value;
    *(uint8_t *)(at + 0x44) = 1;
    *(uint64_t *)(at + SYNCED_IN) = (uint64_t)in;
    *(uint64_t *)(at + 0xa8) = (uint64_t)out;
    if (in) *in->cell = value;
    if (out) *out->cell = value;
    ScoreMade(at);
    return at;
}

/* the rules: start less flags less deaths, read by the screen's
   counter and by whoever ends the round */
static uint64_t g_lost[3], g_left[3];
static Output *g_flags[3], *g_tickets[3];
static int g_dead[3], g_sum[3], g_over[3], g_most[3];

static void Give(uint64_t entity, int32_t value) {
    ((SyncedSetFn)ImgAddr(RVA_SYNCED_INT_SET))(entity, value, 0);
}
static void ToLost(int team, int32_t value) { Give(g_lost[team], value); }
static void ToLeft(int team, int32_t value) { Give(g_left[team], value); }
static void ToEnd(int team, int32_t value) {
    g_over[team] = value <= 0;
    if (value > g_most[team]) g_most[team] = value;
}
static void ToSum(int team, int32_t value) {
    g_sum[team] = value;
    Hand(g_tickets[team], 700 - value - g_dead[team]);
}

static void Conquest(int counted) {
    uint64_t mode = Bus(0), old = Bus(mode);
    static const int flags[3] = {0, 30, 98}, dead[3] = {0, 19, 21};
    memset((void *)g_scoreKept, 0, sizeof g_scoreKept);
    memset((void *)g_scoreMadeOf, 0, sizeof g_scoreMadeOf);
    Count(SCORE_ID[SCORE_START1], mode, 700, NULL, NULL);
    Count(SCORE_ID[SCORE_START2], mode, 700, NULL, NULL);
    for (int team = 1; team < 3; team++) {
        g_dead[team] = dead[team];
        g_sum[team] = flags[team];
        g_flags[team] = MakeOutput(team, ToLost, NULL);
        g_tickets[team] = MakeOutput(team, ToLeft, ToEnd);
        g_lost[team] = Count(
            SCORE_ID[team == 1 ? SCORE_LOST1 : SCORE_LOST], old, flags[team],
            g_flags[team], MakeOutput(team, counted ? ToSum : NULL, NULL));
        g_left[team] = Count(SCORE_ID[SCORE_TICKETS], Bus(old),
                             700 - flags[team] - dead[team], g_tickets[team],
                             MakeOutput(team, NULL, NULL));
        g_over[team] = 0;
    }
}

static void Breakthrough(void) {
    uint64_t mode = Bus(0);
    memset((void *)g_scoreKept, 0, sizeof g_scoreKept);
    memset((void *)g_scoreMadeOf, 0, sizeof g_scoreMadeOf);
    Count(SCORE_ID[SCORE_ATTACK_START], mode, 300, NULL, NULL);
    /* whoever ends the round hears of it first here */
    g_tickets[1] = MakeOutput(1, ToEnd, ToLeft);
    g_left[1] = Count(SCORE_ID[SCORE_ATTACK], Bus(mode), 299, g_tickets[1],
                      MakeOutput(1, NULL, NULL));
    g_over[1] = 0;
}

/* a counter of the last level, at whose address the next level makes
   one: of some other rule, and then the same one again */
static void NextLevel(uint64_t was, uint32_t id, int32_t first) {
    static const uint32_t other = 0x12345678;
    Output *in = MakeOutput(1, NULL, NULL), *out = MakeOutput(1, NULL, NULL);
    for (int i = 0; i < 2; i++) {
        g_again[0] = was;
        uint64_t at = Count(i ? id : other, Bus(0), first, in, out);
        assert(at == was);
        /* in small steps both ways, so none looks like a new round */
        for (int step = -3; step <= 3; step++) {
            Give(at, first + step);
            assert(*(int32_t *)(at + SYNCED_VALUE) == first + step);
            assert(out->value == first + step);
        }
    }
}

static int LoadReal(const char *folder) {
    static const uint32_t page[] = {0x2331000, 0x300f000};
    for (int i = 0; i < 2; i++) {
        char path[MAX_PATH];
        snprintf(path, sizeof path, "%s\\%llx", folder,
                 0x140000000ull + page[i]);
        FILE *f = fopen(path, "rb");
        if (!f || fread(g_game + page[i], 1, 0x1000, f) != 0x1000) return 0;
        fclose(f);
    }
    Put(0x2a0dbf0, "\xc3", 1);          /* tells the network */
    return 1;
}

static void MakeGame(void) {
    g_game = VirtualAlloc(NULL, IMAGE_SIZE, MEM_COMMIT | MEM_RESERVE,
                          PAGE_EXECUTE_READWRITE);
    g_heap = VirtualAlloc(NULL, 1 << 20, MEM_COMMIT | MEM_RESERVE,
                          PAGE_READWRITE);
    assert(g_game && g_heap);
    g_imageBase = g_game;
    Put(RVA_CLIENT_DISPATCH, "\x40\x53\x48\x83\xec\x20"
                             "\x48\x83\xc4\x20\x5b\xc3", 12);
    Put(RVA_SYNCED_INT_SET, "\x48\x89\x5c\x24\x08\x48\x89\x74\x24\x18"
                            "\x89\x54\x24\x10\x57\x48\x83\xec\x20"
                            "\x48\xb8", 21);
    void *body = (void *)&SetBody;
    Put(RVA_SYNCED_INT_SET + 21, &body, 8);
    Put(RVA_SYNCED_INT_SET + 29, "\xff\xd0\x48\x8b\x74\x24\x40"
                                 "\x48\x8b\x5c\x24\x30"
                                 "\x48\x83\xc4\x20\x5f\xc3", 18);
    int32_t away = PROPERTY_BODY - (RVA_PROPERTY_SET + 8);
    Put(RVA_PROPERTY_SET, "\x48\x8b\x09\xe9", 4);
    Put(RVA_PROPERTY_SET + 4, &away, 4);
    Jump(PROPERTY_BODY, (void *)&PropertyBody);
    uint64_t at = (uint64_t)(g_game + 0x100);
    Put(RVA_SCORE_CONTEXT, "\x48\x89\x5c\x24\x08\x57\x48\x83\xec\x30"
                           "\x48\xba", 12);
    Put(RVA_SCORE_CONTEXT + 12, &at, 8);
    Put(RVA_SCORE_CONTEXT + 20, "\x48\x8b\x02\x48\x89\x0a\xff\x42\x08"
                                "\x48\x83\xc4\x30\x5f\xc3", 15);
    *(uint64_t *)(g_game + 0x100) = 0x1234;
    *(uint64_t *)ImgAddr(RVA_NATIVE_INIT_SLOT) =
        ImgAddr(RVA_CLIENT_INIT_SLOT);
    *(uint64_t *)((uint8_t *)g_world + WORLD_PLAYERMGR2) = (uint64_t)g_pm;
}

static DWORD WINAPI Frames(LPVOID unused) {
    volatile char deep[0x400];
    deep[0] = unused != NULL;
    while (!g_stop && !deep[0]) {
        ((void (*)(void))ImgAddr(RVA_CLIENT_DISPATCH))();
        Sleep(1);
    }
    return 0;
}

static char g_said[4096];

static int Says(const char *line, const char *want) {
    Resp r;
    RInit(&r);
    AdminDispatch(line, &r);
    lstrcpynA(g_said, r.buf ? r.buf : "", sizeof g_said);
    RFree(&r);
    if (strstr(g_said, want)) return 1;
    printf("> %s\n%swanted: %s\n", line, g_said, want);
    return 0;
}

/* ---- a player's numbers of a match ---- */

enum { PLACE = 2, PLAYER = 0x7000, PLAYER_NUMBERS = 0x8000 };

static uint64_t StatsOf(uint64_t stats, uint32_t player) {
    return stats && player == PLACE ? PLAYER_NUMBERS : 0;
}

static void PlayerOnServer(void) {
    static uint64_t slots[3] = {0x6000, 0, PLAYER};
    *(uint64_t **)((uint8_t *)g_pm + PM_SLOTS) = slots;
    *(int32_t *)((uint8_t *)g_pm + PM_MAXPLAYERS) = 3;
    uint64_t stats = Take(8), board = Take(0x100), owner = Take(0x40);
    uint64_t of = (uint64_t)&StatsOf;
    *(uint64_t *)stats = ImgAddr(RVA_STATS_VT);
    *(uint64_t *)(board + STATS_BOARD_STATS) = stats;
    *(uint64_t *)(owner + STATS_OWNER_BOARD) = board;
    Put(RVA_STATS_VT + STATS_OF_PLAYER * 8, &of, 8);
    Put(RVA_STATS_OWNER, &owner, 8);
}

/* a score that is set is what the game adds the next points to */
static void TestGameCountsOnFromTheScore(void) {
    enum { SCORE = 5005, OTHER = 7, PLAYERS = 3 };
    static StatTotal totals[2] = {{.total = 15, .index = SCORE},
                                  {.total = 40, .index = OTHER}};
    static uint8_t rows[PLAYERS * TOTALS_ROW_SIZE];
    *(StatTotals *)(rows + PLACE * TOTALS_ROW_SIZE) =
        (StatTotals){totals, totals + 2};
    PlayerSetTotal(PLACE, SCORE, 1);            /* no match runs */
    assert(totals[0].total == 15);
    uint64_t module = Take(0x200);
    ((uint64_t *)(module + MODULE_TOTALS))[0] = (uint64_t)rows;
    ((uint64_t *)(module + MODULE_TOTALS))[1] = (uint64_t)(rows + sizeof rows);
    Put(RVA_STATS_MODULE, &module, 8);
    PlayerSetTotal(PLACE, SCORE, 5000);
    PlayerSetTotal(PLAYERS, SCORE, 9);          /* nobody is there */
    PlayerSetTotal(PLACE, STAT_NONE, 9);
    assert(totals[0].total == 5000 && totals[1].total == 40);
}

/* as the game hands players to scripts: a value, a handle, the player */
static void TestPlayerOfAScript(void) {
    uint64_t handle = PLAYER + MB_HANDLE_OFFSET, value = (uint64_t)&handle;
    MbAny player = {.data = (uint64_t)&value};
    assert(MbPlayer(&player) == PLAYER);
    handle = 0;                                 /* they left */
    assert(MbPlayer(&player) == 0);
}

static void TestPlayerScoreIsFound(void) {
    assert(PlayerStats(PLACE) == 0);            /* no match runs */
    PlayerOnServer();
    assert(PlayerPlace(PLAYER) == PLACE);
    assert(PlayerPlace(0x9000) == -1 && PlayerPlace(0) == -1);
    assert(PlayerStats(PLACE) == PLAYER_NUMBERS);
    assert(PlayerStats(PLACE + 1) == 0);
    Conquest(1);
    assert(!strcmp(PlayerScoreName(), "inround_scoreb_value_cq"));
    Breakthrough();
    assert(!strcmp(PlayerScoreName(), "inround_scoreb_value_bt"));
}

static int Left(int team) {
    return *(int32_t *)(g_left[team] + SYNCED_VALUE);
}

int main(int argc, char **argv) {
    MakeGame();
    if (argc > 1) assert(LoadReal(argv[1]));
    InitializeCriticalSection(&g_capCs);
    g_cap = VirtualAlloc(NULL, CAP_MAX, MEM_COMMIT | MEM_RESERVE,
                         PAGE_READWRITE);
    g_captureObserver = RuntimeCapture;
    g_scoreHooks = 2;
    RefreshRanges();
    assert(Says("score 1 5", "no server running"));
    *(uint64_t *)ImgAddr(RVA_SERVER_ENGINE) = (uint64_t)g_world;
    HANDLE game = CreateThread(NULL, 0, Frames, NULL, 0, NULL);
    uint64_t *context = (uint64_t *)(g_game + 0x100);

    const char *bad[] = {"score 1", "score 3 5", "score 0 5", "score 1 -1",
                         "score 1 10000", "score 1 5 x", "score 15"};
    Conquest(1);
    for (size_t i = 0; i < sizeof bad / sizeof *bad; i++)
        assert(Says(bad[i], "usage: score"));

    /* other code there is left alone */
    g_game[RVA_SYNCED_INT_SET + 12] ^= 1;
    assert(Says("score 1 5", "failed: this build of the game"));
    g_game[RVA_SYNCED_INT_SET + 12] ^= 1;
    assert(Left(1) == 651 && !g_scoreSetOn);

    assert(Says("score 1 5", "team 1: 5 of 700\n"));
    assert(Left(1) == 5 && Left(2) == 581 && !g_over[1]);
    assert(context[0] == 0x1234);
    /* a flag ticks and somebody dies: it goes on from 5, and nobody
       hears of the old number in between */
    g_most[1] = 0;
    Hand(g_flags[1], 31);
    assert(Left(1) == 4);
    g_dead[1]++;
    ToSum(1, g_sum[1]);
    assert(Left(1) == 3 && g_most[1] == 4);
    assert(Says("score", "team 1: 3 of 700\nteam 2: 581 of 700\n"));
    Hand(g_flags[1], 34);
    assert(Left(1) == 0 && g_over[1]);
    /* as often as you like, and above the start */
    assert(Says("score 1 300", "team 1: 300 of 700\n"));
    assert(Says("score 1 900", "team 1: 900 of 700\n"));
    assert(Says("score 2 0", "team 2: 0 of 700\n") && g_over[2]);
    assert(Left(1) == 900);
    /* the next round on the same map starts as it should */
    g_dead[1] = 0;
    Hand(g_flags[1], 0);
    assert(Left(1) == 700);
    Hand(g_flags[1], 1);
    assert(Left(1) == 699);

    /* rules that do not read the flags' counter: the other way */
    Conquest(0);
    assert(Says("score 2 7", "team 2: 7 of 700\n"));
    assert(Left(2) == 7 && Left(1) == 651 && *(int32_t *)(
        g_lost[2] + SYNCED_VALUE) == 98);
    g_most[2] = 0;
    Hand(g_tickets[2], 580);
    assert(Left(2) == 6 && g_most[2] == 6);
    assert(Says("score 2 50", "team 2: 50 of 700\n"));
    Hand(g_tickets[2], 579);
    assert(Left(2) == 49);

    Breakthrough();
    assert(Says("score 2 5", "failed: that team has no tickets"));
    assert(Says("score 1 5", "team 1: 5 of 300\n"));
    Hand(g_tickets[1], 298);
    assert(Left(1) == 4 && !g_over[1]);
    Hand(g_tickets[1], 294);
    assert(Left(1) == 0 && g_over[1]);
    /* a sector fills them up */
    assert(Says("score 1 20", "team 1: 20 of 300\n"));
    Hand(g_tickets[1], 300);
    assert(Left(1) == 300 && !g_over[1]);
    Hand(g_tickets[1], 299);
    assert(Left(1) == 299);

    /* what was given to a counter goes with its level. the first time
       it is the tickets lost to flags, the second the tickets */
    Conquest(1);
    assert(Says("score 1 5", "team 1: 5 of 700\n"));
    assert(Says("score 2 9", "team 2: 9 of 700\n"));
    uint64_t lost[3] = {0, g_lost[1], g_lost[2]};
    NextLevel(lost[1], SCORE_ID[SCORE_LOST1], 30);
    NextLevel(lost[2], SCORE_ID[SCORE_LOST], 98);
    Conquest(0);
    assert(Says("score 1 5", "team 1: 5 of 700\n"));
    NextLevel(g_left[1], SCORE_ID[SCORE_TICKETS], 651);
    Breakthrough();
    assert(Says("score 1 5", "team 1: 5 of 300\n"));
    NextLevel(g_left[1], SCORE_ID[SCORE_ATTACK], 299);
    /* and the command works in the level after that */
    Breakthrough();
    assert(Left(1) == 299 && Says("score 1 7", "team 1: 7 of 300\n"));
    Hand(g_tickets[1], 298);
    assert(Left(1) == 6);

    TestPlayerScoreIsFound();
    TestPlayerOfAScript();
    TestGameCountsOnFromTheScore();

    g_stop = 1;
    WaitForSingleObject(game, 2000);
    puts("PASS: a team goes on from the tickets it is given");
    return 0;
}
