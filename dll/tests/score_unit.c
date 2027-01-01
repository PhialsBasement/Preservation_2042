/* The admin port's score command against a made up game image, with
   the game's own nine bytes at both places the hook goes. */
#include "../bf2042_repl.c"
#include <assert.h>

#define IMAGE_SIZE 0x5f30000

static uint8_t *g_game, *g_heap;
static uint64_t g_world[0x100];

typedef uint64_t (*MakeFn)(uint64_t entity, uint64_t context, uint64_t vt,
                           uint64_t *kept);

/* what the constructor does around the place: the vtable is in rax,
   and every other register a call may change has a value to keep */
static MakeFn Maker(uint32_t site) {
    static const uint8_t head[] = {
        0x57, 0x56, 0x53,                   /* push rdi, rsi, rbx */
        0x48, 0x83, 0xec, 0x20,
        0x48, 0x89, 0xcf, 0x48, 0x89, 0xd6, /* rdi = rcx, rsi = rdx */
        0x4c, 0x89, 0xc0, 0x4c, 0x89, 0xcb, /* rax = r8, rbx = r9 */
        0x41, 0xb8, 8, 0, 0, 0, 0x41, 0xb9, 9, 0, 0, 0,
        0x41, 0xba, 10, 0, 0, 0, 0x41, 0xbb, 11, 0, 0, 0};
    static const uint8_t place[] = {
        0x48, 0x8b, 0xd7, 0x48, 0x8b, 0xce, 0x48, 0x89, 0x07};
    static const uint8_t tail[] = {
        0x48, 0x89, 0x03, 0x48, 0x89, 0x4b, 0x08, 0x48, 0x89, 0x53, 0x10,
        0x4c, 0x89, 0x43, 0x18, 0x4c, 0x89, 0x4b, 0x20,
        0x4c, 0x89, 0x53, 0x28, 0x4c, 0x89, 0x5b, 0x30,
        0x48, 0x89, 0x63, 0x38,             /* all of them to [rbx] */
        0x48, 0x83, 0xc4, 0x20, 0x5b, 0x5e, 0x5f, 0xc3};
    uint8_t *at = g_game + site - sizeof head;
    memcpy(at, head, sizeof head);
    memcpy(g_game + site, place, sizeof place);
    memcpy(g_game + site + sizeof place, tail, sizeof tail);
    return (MakeFn)(void *)at;
}

static MakeFn g_makeInt, g_makeFloat;
static uint64_t g_used;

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

static uint64_t MakeAt(uint64_t at, uint32_t id, uint64_t bus, int whole) {
    uint64_t kept[8], data = Take(0x20);
    uint64_t vt = ImgAddr(whole ? RVA_SYNCED_INT_VT : RVA_SYNCED_FLOAT_VT);
    *(uint32_t *)(data + SYNCED_DATA_ID) = id;
    memset((void *)at, 0, 0xb0);
    *(uint64_t *)(at + SYNCED_BUS) = bus;
    *(uint64_t *)(at + SYNCED_DATA) = data;
    (whole ? g_makeInt : g_makeFloat)(at, 0x1234, vt, kept);
    assert(*(uint64_t *)at == vt);
    assert(kept[0] == vt && kept[1] == 0x1234 && kept[2] == at);
    for (int i = 0; i < 4; i++) assert(kept[3 + i] == 8u + i);
    return at;
}

static uint64_t Count(uint32_t id, uint64_t bus, int32_t value) {
    uint64_t at = MakeAt(Take(0xb0), id, bus, 1);
    *(int32_t *)(at + SYNCED_VALUE) = value;
    return at;
}

static uint64_t Time(uint32_t id, uint64_t bus, float value) {
    uint64_t at = MakeAt(Take(0xb0), id, bus, 0);
    *(float *)(at + SYNCED_VALUE) = value;
    return at;
}

/* the destructor puts the vtable of the base back */
static void Gone(uint64_t at) { *(uint64_t *)at = ImgAddr(0x4a3cd30); }

static const char *Ask(const char *line) {
    static char said[1 << 17];
    Resp r;
    RInit(&r);
    AdminDispatch(line, &r);
    snprintf(said, sizeof said, "%.*s", r.len, r.buf);
    RFree(&r);
    return said;
}

#define SAYS(line, want) do { \
    const char *got = Ask(line); \
    if (strcmp(got, want)) { \
        printf("line %d: %s said:\n%s", __LINE__, line, got); \
        exit(1); \
    } } while (0)

typedef struct { uint64_t all[12]; int n; } Level;

static void End(Level *level) {
    while (level->n) Gone(level->all[--level->n]);
}

/* in the order of a recorded match, the system that does not count
   last, and its numbers go up */
static Level Conquest(int one, int two) {
    uint64_t mode = Bus(0), old = Bus(mode), other = Bus(mode);
    Level l = {{
        Count(SCORE_ID[SCORE_START1], mode, 700),
        Count(SCORE_ID[SCORE_START2], mode, 700),
        Count(0x11d524fa, old, 30), Count(SCORE_ID[SCORE_LOST], old, 98),
        Count(SCORE_ID[SCORE_TICKETS], Bus(old), one),
        Count(SCORE_ID[SCORE_TICKETS], Bus(old), two),
        Count(0x116492f1, other, 128), Count(0x1066812a, other, 60),
        Count(SCORE_ID[SCORE_TICKETS], Bus(other), 122),
        Count(SCORE_ID[SCORE_TICKETS], Bus(other), 53),
        Time(SCORE_ID[SCORE_CLOCK], mode, 2474.25f)}, 11};
    return l;
}

static Level Breakthrough(int left) {
    uint64_t mode = Bus(0);
    Level l = {{
        Count(SCORE_ID[SCORE_ATTACK], Bus(mode), left),
        Count(SCORE_ID[SCORE_ATTACK_START], mode, 300),
        Time(SCORE_ID[SCORE_CLOCK], mode, 4961.0f)}, 3};
    return l;
}

static DWORD WINAPI Crowd(LPVOID param) {
    for (int i = 0; i < 20000; i++) ScoreMade((uint64_t)param);
    return 0;
}

int main(void) {
    g_game = VirtualAlloc(NULL, IMAGE_SIZE, MEM_COMMIT | MEM_RESERVE,
                          PAGE_EXECUTE_READWRITE);
    g_heap = VirtualAlloc(NULL, 1 << 24, MEM_COMMIT | MEM_RESERVE,
                          PAGE_READWRITE);
    assert(g_game && g_heap);
    g_imageBase = g_game;
    g_log = fopen("score.log", "w");
    *(uint64_t *)ImgAddr(RVA_SERVER_ENGINE) = (uint64_t)g_world;

    /* other code at one of the places is left as it is */
    g_makeInt = Maker(RVA_SYNCED_INT_MADE);
    g_makeFloat = Maker(RVA_SYNCED_FLOAT_MADE);
    uint8_t *site = g_game + RVA_SYNCED_INT_MADE, was[SCORE_STOLEN];
    site[2] ^= 1;
    memcpy(was, site, sizeof was);
    uint8_t *stubs = AllocNear((uint64_t)site);
    assert(stubs);
    RefreshRanges();
    assert(!ScoreHook((uint64_t)site, stubs));
    assert(!memcmp(was, site, sizeof was));
    SAYS("score", "no score, this build of the game makes its counters "
                  "elsewhere\n");
    site[2] ^= 1;

    assert(ScoreArmThread(NULL) == 0 && g_scoreHooks == 2);
    assert(site[0] == 0xe9 && g_game[RVA_SYNCED_FLOAT_MADE] == 0xe9);
    SAYS("score", "no score in this match\n");

    Level now = Conquest(651, 581);
    SAYS("score", "team 1: 651 of 700\nteam 2: 581 of 700\nleft 2474\n");
    *(int32_t *)(now.all[4] + SYNCED_VALUE) = -2;
    SAYS("score", "team 1: 0 of 700\nteam 2: 581 of 700\nleft 2474\n");
    const char *raw = Ask("score raw");
    assert(strstr(raw, "left 2474\n11d4b667 700 on "));
    assert(strstr(raw, "\n11f03d47 2474.25 on "));

    /* the next level, with the last one's entities gone */
    End(&now);
    SAYS("score", "no score in this match\n");
    now = Breakthrough(296);
    SAYS("score", "team 1: 296 of 300\nleft 4961\n");

    /* and one that is made while the last one is still there, in
       memory that was used before */
    Level next = Conquest(700, 699);
    End(&now);
    SAYS("score", "team 1: 700 of 700\nteam 2: 699 of 700\nleft 2474\n");
    Level again = Conquest(500, 400);
    End(&next);
    SAYS("score", "team 1: 500 of 700\nteam 2: 400 of 700\nleft 2474\n");
    MakeAt(next.all[4], SCORE_ID[SCORE_CLOCK], Bus(0), 0);
    MakeAt(next.all[10], SCORE_ID[SCORE_CLOCK], Bus(0), 0);
    *(float *)(next.all[10] + SYNCED_VALUE) = 99.0f;
    SAYS("score", "team 1: 500 of 700\nteam 2: 400 of 700\nleft 99\n");
    Gone(next.all[4]);
    Gone(next.all[10]);

    /* a mode with no id of ours, and its numbers in the list */
    End(&again);
    uint64_t rush = Count(0x12345678, Bus(0), 75);
    SAYS("score", "no score in this match\n");
    raw = Ask("score raw");
    assert(strstr(raw, "no score in this match\n12345678 75 on "));
    Gone(rush);

    /* memory that is not there any more */
    void *page = VirtualAlloc(NULL, 0x1000, MEM_COMMIT | MEM_RESERVE,
                              PAGE_READWRITE);
    assert(page);
    now = Breakthrough(250);
    MakeAt((uint64_t)page, SCORE_ID[SCORE_ATTACK], Bus(0), 1);
    assert(VirtualFree(page, 0, MEM_RELEASE));
    SAYS("score", "team 1: 250 of 300\nleft 4961\n");

    /* a match long enough to make thousands of others */
    for (int i = 0; i < 3 * SCORE_ALL; i++) {
        uint64_t used = g_used;
        Gone(Count(0x111903b1, 0, i));
        g_used = used;
    }
    SAYS("score", "team 1: 250 of 300\nleft 4961\n");
    /* two threads at once lose none */
    LONG before = g_scoreMade;
    HANDLE two[2];
    for (int i = 0; i < 2; i++)
        two[i] = CreateThread(NULL, 0, Crowd, (LPVOID)now.all[1], 0, NULL);
    WaitForMultipleObjects(2, two, TRUE, INFINITE);
    assert(g_scoreMade == before + 40000);
    SAYS("score", "team 1: 250 of 300\nleft 4961\n");
    assert(strstr(Ask("help"), "\nscore\n"));
    puts("PASS: score finds the counters, and forgets the ones that are gone");
    return 0;
}
