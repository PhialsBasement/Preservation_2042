/* Finding the teams' tickets, in memory laid out as two real matches
   had it: Conquest with 700 a team, and Breakthrough, where only the
   attackers have any. */
#include "../bf2042_repl.c"
#include <assert.h>

#define IMAGE_SIZE 0x6100000

static uint8_t *g_heap;

typedef struct { ScoreMap map; uint64_t allocator; } Anchor;

static uint8_t *At(size_t offset) { return g_heap + offset; }

static ScoreNode *Node(size_t offset, int team, int start, int tickets) {
    ScoreNode *n = (ScoreNode *)At(offset);
    memset(n, 0, sizeof *n);
    n->team = team;
    n->start = start;
    n->tickets = tickets;
    if (team) n->rest[4] = 11995;
    return n;
}

/* a map of three: team 1 on top, nobody left of it, team 2 right */
static Anchor *Map(size_t offset, int s1, int t1, int s2, int t2) {
    Anchor *a = (Anchor *)At(offset);
    ScoreNode *top = Node(offset + 0x1000, 1, s1, t1);
    ScoreNode *none = Node(offset + 0x1060, 0, 0, 0);
    ScoreNode *other = Node(offset + 0x10c0, 2, s2, t2);
    memset(a, 0, sizeof *a * 2);
    for (int i = 0; i < 2; i++) {
        a[i].map.count = 3;
        a[i].allocator = 0x26a83940;
    }
    a->map.links.right = (uint64_t)other;
    a->map.links.left = (uint64_t)none;
    a->map.links.parent = (uint64_t)top;
    top->links.right = (uint64_t)other;
    top->links.left = (uint64_t)none;
    top->links.parent = (uint64_t)a;
    top->links.color = 1;
    none->links.parent = other->links.parent = (uint64_t)top;
    return a;
}

static uint8_t *Counter(size_t offset, uint64_t table, uint32_t id) {
    uint8_t *c = At(offset), *data = At(offset + 0x200);
    memset(c, 0, 0xb0);
    *(uint64_t *)c = (uint64_t)ImgAddr(table);
    *(uint64_t *)(c + COUNTER_DATA) = (uint64_t)data;
    *(uint32_t *)(data + COUNTER_DATA_ID) = id;
    return c;
}

static void Set(uint8_t *counter, int value) {
    *(int32_t *)(counter + COUNTER_VALUE) = value;
}

/* ask, and again after a look through everything, a few times over */
static const char *Ask(Resp *r) {
    for (int i = 0; i < 4; i++) {
        while (g_scoreBusy) Sleep(5);
        g_scoreNext = 0;
        g_scoreTries = 0;
        r->len = 0;
        r->buf[0] = 0;
        AdminDispatch("score", r);
        if (!strstr(r->buf, "looking")) break;
    }
    while (g_scoreBusy) Sleep(5);
    return r->buf;
}

static void Want(Resp *r, const char *what, const char *wanted) {
    const char *said = Ask(r);
    if (strcmp(said, wanted)) {
        printf("FAIL %s:\n%s\nwanted:\n%s\n", what, said, wanted);
        exit(1);
    }
    printf("ok   %s\n", what);
}

#define NOTHING "no score yet, looking for it\n"

/* a server with one player on its roster, who is real or a bot */
static uint8_t g_server[0x200], g_player[0x340], g_pm[0x800];
static uint64_t g_world[0x40], g_slot[2];

static void Seat(int human) {
    strcpy((char *)g_player + PLAYER_NAME, "Alice");
    g_player[PLAYER_CONN] = human ? 0 : CONN_NONE;
    *(int32_t *)(g_player + PLAYER_TEAM) = 1;
    g_slot[0] = (uint64_t)g_player;
    *(uint64_t *)(g_pm + PM_SLOTS) = (uint64_t)g_slot;
    *(int32_t *)(g_pm + PM_MAXPLAYERS) = 1;
    *(uint64_t *)((uint8_t *)g_world + WORLD_PLAYERMGR2) = (uint64_t)g_pm;
    *(uint64_t *)ImgAddr(RVA_SERVER_ENGINE) = (uint64_t)g_world;
}

static void Level(const char *path) {
    *(const char **)(g_server + SERVER_LEVELSETUP + LEVELSETUP_PATH) = path;
}

int main(void) {
    Resp r;
    RInit(&r);
    g_imageBase = VirtualAlloc(NULL, IMAGE_SIZE, MEM_COMMIT | MEM_RESERVE,
                               PAGE_READWRITE);
    g_heap = VirtualAlloc(NULL, 0x4000000, MEM_COMMIT | MEM_RESERVE,
                          PAGE_READWRITE);
    assert(g_imageBase && g_heap);
    for (size_t i = 0; i < 0x4000000; i += 8)
        *(uint64_t *)At(i) = (i * 2654435761u) % 7;

    /* memory that is not there, and some that ends halfway */
    uint8_t buffer[64];
    uint8_t *edge = VirtualAlloc(NULL, 0x2000, MEM_RESERVE, PAGE_READWRITE);
    VirtualAlloc(edge, 0x1000, MEM_COMMIT, PAGE_READWRITE);
    assert(!ScoreCopy(buffer, 0, 8) && !ScoreCopy(buffer, 0x123450000, 8));
    assert(ScoreCopy(buffer, (uint64_t)edge + 0xfc0, 64));
    assert(!ScoreCopy(buffer, (uint64_t)edge + 0xfe0, 64));
    puts("ok   missing memory is stepped over");

    AdminDispatch("score", &r);
    assert(!strcmp(r.buf, "no server is running here\n"));
    /* a server, as the game's own object names it */
    static uint64_t game[0x40];
    g_nativeGame = (uint64_t)game;
    *(uint64_t *)((uint8_t *)game + 8 + 0x100) = (uint64_t)g_server;
    assert(AdminServerObj());
    Level("Levels/A");
    Seat(0);
    r.len = 0;
    AdminDispatch("score", &r);
    assert(!strcmp(r.buf, "no score yet, nobody is playing\n"));
    assert(!g_scoreTries && !g_scoreBusy);
    puts("ok   nothing is searched for with nobody in it");
    Seat(1);

    /* counts of players look alike, and have their counter too */
    Map(0x100000, 32, 30, 32, 29);
    Map(0x120000, 64, 0, 64, 0);
    Set(Counter(0x200000, RVA_COUNTER_INT, 1), 30);
    Set(Counter(0x201000, RVA_COUNTER_INT, 2), 29);
    Anchor *real = Map(0x2fffff8 & ~7ull, 700, 651, 700, 581);
    /* the second one says nothing without its counter */
    ((Anchor *)At(0x100000))[1].map.count = 7;
    ((Anchor *)At(0x120000))[1].map.count = 7;
    uint8_t *one = Counter(0x300000, RVA_COUNTER_INT, 0x11132d8e);
    uint8_t *two = Counter(0x3000b0, RVA_COUNTER_INT, 0x11132d8e);
    uint8_t *clock = Counter(0x310000, RVA_COUNTER_FLOAT, ROUND_CLOCK_ID);
    Counter(0x320000, RVA_COUNTER_FLOAT, 0x10a218b8);
    *(float *)(clock + COUNTER_VALUE) = 2474.0f;
    Set(one, 650);
    Set(two, 581);
    Want(&r, "Conquest", "team 1: 651 of 700\nteam 2: 581 of 700\n"
                         "left 2474\n");
    /* as a round begins, most flags are nobody's */
    ScoreNode *top = (ScoreNode *)real->map.links.parent;
    ScoreNode *nobody = (ScoreNode *)top->links.left;
    nobody->rest[9] = 5;
    nobody->rest[10] = 3;
    ScoreForget();
    Want(&r, "Conquest with flags nobody took", "team 1: 651 of 700\n"
         "team 2: 581 of 700\nleft 2474\n");
    /* and then that record may not be there at all */
    top->links.left = 0;
    real->map.count = 2;
    ScoreForget();
    Want(&r, "two records", "team 1: 651 of 700\nteam 2: 581 of 700\n"
                            "left 2474\n");
    top->links.left = (uint64_t)nobody;
    real->map.count = 3;
    ScoreForget();
    Want(&r, "and three", "team 1: 651 of 700\nteam 2: 581 of 700\n"
                          "left 2474\n");
    top->tickets = 600;
    Set(one, 600);
    r.len = 0;
    AdminDispatch("score", &r);
    assert(strstr(r.buf, "team 1: 600 of 700"));
    puts("ok   it follows the match");

    /* the match is over and its counters are gone */
    *(uint64_t *)one = *(uint64_t *)two = *(uint64_t *)clock = 0;
    top->links.parent = 0;
    *(uint64_t *)At(0x200000) = *(uint64_t *)At(0x201000) = 0;
    Want(&r, "nothing between matches", NOTHING);

    /* Breakthrough, with the map the last match left behind */
    top->links.parent = (uint64_t)real;
    top->tickets = 0;
    Map(0x2200010, 350, 284, 0, 0);
    Set(Counter(0x330000, RVA_COUNTER_INT, 0x10777777), 284);
    Set(Counter(0x331000, RVA_COUNTER_INT, 0x10777778), 0);
    Want(&r, "Breakthrough", "team 1: 284 of 350\n");

    /* a number nothing else confirms is not given */
    Set(At(0x330000), 120);
    for (int i = 0; i < SCORE_MISSES; i++) {
        r.len = 0;
        AdminDispatch("score", &r);
    }
    assert(strstr(r.buf, "no score yet"));
    while (g_scoreBusy) Sleep(10);
    Want(&r, "a number on its own is not shown", NOTHING);

    /* the next map is looked at right away, and a round that does
       not come to have any is left in peace after a while */
    Level("Levels/B");
    g_scoreNext = GetTickCount64() + 100000;
    r.len = 0;
    AdminDispatch("score", &r);
    while (g_scoreBusy) Sleep(10);
    assert(g_scoreTries == 1);
    g_scoreSince -= SCORE_YOUNG;
    r.len = 0;
    AdminDispatch("score raw", &r);
    assert(strstr(r.buf, "no score in this match\nlook 1 found nothing"));
    puts("ok   a new map starts the search anew");
    g_log = tmpfile();
    Set(one, 0);
    Set(Counter(0x340000, RVA_COUNTER_INT, 1), 300);
    g_scoreCounter[0] = (uint64_t)At(0x340000);
    g_scoreCounters = 1;
    Node(0x341000, 1, 700, 300);
    ScoreTrace();
    puts("ok   what is there can be written down");
    puts("PASS: score");
    return 0;
}
