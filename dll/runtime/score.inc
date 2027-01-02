/* score: the tickets each team has left, and the time.

   the rules of a mode keep their numbers in SyncedInt and SyncedFloat
   entities. the game makes each type in one place, so a small hook
   there remembers where they are. which number one holds is told by
   its id, which comes from the map files. nothing is ever written to
   an entity */

#define RVA_SYNCED_INT_VT     0x4a3c988
#define RVA_SYNCED_FLOAT_VT   0x4a3be48
/* right after the constructor loads the final vtable. rdi is the
   entity: mov rdx, rdi ; mov rcx, rsi ; mov [rdi], rax */
#define RVA_SYNCED_INT_MADE   0x23295bb
#define RVA_SYNCED_FLOAT_MADE 0x23293ab
#define SCORE_STOLEN          9

#define SYNCED_BUS     0x28
#define SYNCED_DATA    0x30
#define SYNCED_VALUE   0x48
#define SYNCED_DATA_ID 0x18
#define BUS_PARENT     0x10

/* a level makes a few hundred. these outlast two of them */
#define SCORE_ALL      2048
#define SCORE_KEPT     16

enum {
    /* Conquest. its bundles carry two ticket systems made of the same
       parts, each with a counter for either team. the older one is
       what the screen shows, and it alone has SCORE_LOST, the tickets
       a team lost to flags */
    SCORE_TICKETS, SCORE_LOST, SCORE_START1, SCORE_START2,
    /* the same for team 1; SCORE_LOST is team 2's */
    SCORE_LOST1,
    /* Breakthrough, where only the attackers have any */
    SCORE_ATTACK, SCORE_ATTACK_START,
    /* the seconds left, in both */
    SCORE_CLOCK,
    SCORE_IDS
};
static const uint32_t SCORE_ID[SCORE_IDS] = {
    0x11132d8e, 0x1140c941, 0x11d4b667, 0x1071966a, 0x11d524fa,
    0x10a1def0, 0x102abb9a, 0x11f03d47,
};

typedef struct {
    uint64_t at, bus;
    uint32_t id;
    int whole;
    union { int32_t count; float time; } value;
} ScoreEntity;

/* the newest ones, and the newest of each id above */
static volatile uint64_t g_scoreAll[SCORE_ALL];
static volatile uint64_t g_scoreKept[SCORE_IDS][SCORE_KEPT];
static volatile LONG g_scoreMade, g_scoreMadeOf[SCORE_IDS];
static volatile LONG g_scoreHooks;

static void ScoreForget(uint64_t entity);

/* on the game's thread, for every entity of the two types */
static void __attribute__((ms_abi, noinline)) ScoreMade(uint64_t entity) {
    ScoreForget(entity);
    uint32_t n = (uint32_t)InterlockedIncrement(&g_scoreMade) - 1;
    g_scoreAll[n % SCORE_ALL] = entity;
    uint64_t data = *(uint64_t *)(entity + SYNCED_DATA);
    if (!data) return;
    uint32_t id = *(uint32_t *)(data + SYNCED_DATA_ID);
    for (int i = 0; i < SCORE_IDS; i++)
        if (id == SCORE_ID[i]) {
            n = (uint32_t)InterlockedIncrement(&g_scoreMadeOf[i]) - 1;
            g_scoreKept[i][n % SCORE_KEPT] = entity;
        }
}

/* the site jumps to its stub, which runs the stolen bytes, tells
   ScoreMade and goes back. what a call may change is put back too */
static int ScoreHook(uint64_t site, uint8_t *stub) {
    static const uint8_t stolen[SCORE_STOLEN] = {
        0x48, 0x8b, 0xd7, 0x48, 0x8b, 0xce, 0x48, 0x89, 0x07};
    static const uint8_t before[] = {
        0x50, 0x51, 0x52, 0x41, 0x50, 0x41, 0x51, 0x41, 0x52, 0x41, 0x53,
        0x48, 0x83, 0xec, 0x28,         /* room, and rsp on 16 again */
        0x48, 0x8b, 0xcf,               /* mov rcx, rdi */
        0x48, 0xb8};                    /* mov rax, ScoreMade */
    static const uint8_t after[] = {
        0xff, 0xd0, 0x48, 0x83, 0xc4, 0x28,
        0x41, 0x5b, 0x41, 0x5a, 0x41, 0x59, 0x41, 0x58, 0x5a, 0x59, 0x58,
        0xff, 0x25, 0, 0, 0, 0};        /* jmp to what follows */
    uint64_t made = (uint64_t)(void *)&ScoreMade, back = site + SCORE_STOLEN;
    uint8_t jump[SCORE_STOLEN] = {0xe9, 0, 0, 0, 0, 0x90, 0x90, 0x90, 0x90};
    DWORD old;
    if (!CanRead((void *)site, SCORE_STOLEN) ||
        memcmp((void *)site, stolen, SCORE_STOLEN)) return 0;
    uint8_t *p = stub;
    memcpy(p, stolen, sizeof stolen); p += sizeof stolen;
    memcpy(p, before, sizeof before); p += sizeof before;
    memcpy(p, &made, 8); p += 8;
    memcpy(p, after, sizeof after); p += sizeof after;
    memcpy(p, &back, 8);
    FlushInstructionCache(GetCurrentProcess(), stub, 0x80);
    int64_t away = (int64_t)stub - (int64_t)(site + 5);
    if (away > INT32_MAX || away < INT32_MIN) return 0;
    int32_t rel = (int32_t)away;
    memcpy(jump + 1, &rel, 4);
    if (!VirtualProtect((void *)site, SCORE_STOLEN, PAGE_EXECUTE_READWRITE,
                        &old)) return 0;
    memcpy((void *)site, jump, SCORE_STOLEN);
    VirtualProtect((void *)site, SCORE_STOLEN, old, &old);
    FlushInstructionCache(GetCurrentProcess(), (void *)site, SCORE_STOLEN);
    return 1;
}

/* the game's code can show up after we do, and the first level comes
   well after that, so nobody is at the two places yet */
static DWORD WINAPI ScoreArmThread(LPVOID param) {
    (void)param;
    int whole = 0, part = 0;
    uint8_t *stubs = AllocNear(ImgAddr(RVA_SYNCED_INT_MADE));
    if (!stubs) { PLog("score: no room for the stubs"); return 1; }
    memset(stubs, 0xcc, 0x1000);
    for (int i = 0; i < 300 && !(whole && part); i++) {
        if (i) Sleep(200);
        RefreshRanges();
        if (!whole) whole = ScoreHook(ImgAddr(RVA_SYNCED_INT_MADE), stubs);
        if (!part) part = ScoreHook(ImgAddr(RVA_SYNCED_FLOAT_MADE),
                                    stubs + 0x80);
        g_scoreHooks = whole + part;
    }
    PLog("score: counters %s, times %s",
         whole ? "on" : "off, the code there differs",
         part ? "on" : "off, the code there differs");
    return 0;
}

/* an entity as it is now. one that is gone has lost its vtable, or
   its memory, which ReadProcessMemory puts up with */
static int ScoreRead(uint64_t at, ScoreEntity *out) {
    uint8_t raw[SYNCED_VALUE + 4];
    uint64_t vt, data;
    if (!DsReadNative(at, raw, sizeof raw)) return 0;
    memcpy(&vt, raw, 8);
    memcpy(&data, raw + SYNCED_DATA, 8);
    out->whole = vt == (uint64_t)ImgAddr(RVA_SYNCED_INT_VT);
    if (!out->whole && vt != (uint64_t)ImgAddr(RVA_SYNCED_FLOAT_VT)) return 0;
    if (!DsReadNative(data + SYNCED_DATA_ID, &out->id, 4)) return 0;
    out->at = at;
    memcpy(&out->bus, raw + SYNCED_BUS, 8);
    memcpy(&out->value, raw + SYNCED_VALUE, 4);
    return 1;
}

/* the ones of an id that are still there, in the order they were
   made. memory is used again, so an address counts only once */
static int ScoreFind(int which, ScoreEntity *out) {
    uint64_t kept[SCORE_KEPT];
    uint32_t made = (uint32_t)g_scoreMadeOf[which];
    int n = made < SCORE_KEPT ? (int)made : SCORE_KEPT, found = 0;
    for (int i = 0; i < n; i++)
        kept[i] = g_scoreKept[which][(made - n + i) % SCORE_KEPT];
    for (int i = 0; i < n; i++) {
        int again = 0;
        for (int k = i + 1; k < n; k++) again |= kept[k] == kept[i];
        if (!again && ScoreRead(kept[i], &out[found]) &&
            out[found].id == SCORE_ID[which]) found++;
    }
    return found;
}

/* the newest of an id */
static int ScoreLast(int which, ScoreEntity *out) {
    ScoreEntity all[SCORE_KEPT];
    int n = ScoreFind(which, all);
    if (n) *out = all[n - 1];
    return n > 0;
}

/* what a team began with. it is there before its tickets are */
static int ScoreStart(int which) {
    ScoreEntity of;
    return ScoreLast(which, &of) && of.value.count > 0 ? of.value.count : 0;
}

static void ScoreLine(Resp *r, int team, int32_t left, int start) {
    RAppend(r, "team %d: %d of %d\n", team, left > 0 ? left : 0, start);
}

static int ScoreConquest(Resp *r) {
    ScoreEntity lost, all[SCORE_KEPT];
    int32_t left[2];
    int n = ScoreFind(SCORE_TICKETS, all), team = 0;
    int one = ScoreStart(SCORE_START1), two = ScoreStart(SCORE_START2);
    if (!one || !two || !ScoreLast(SCORE_LOST, &lost)) return 0;
    for (int i = 0; i < n; i++) {
        uint64_t system = 0;
        if (!DsReadNative(all[i].bus + BUS_PARENT, &system, 8) ||
            system != lost.bus) continue;
        if (team < 2) left[team] = all[i].value.count;
        team++;
    }
    if (team != 2) return 0;
    ScoreLine(r, 1, left[0], one);
    ScoreLine(r, 2, left[1], two);
    return 1;
}

static int ScoreBreakthrough(Resp *r) {
    ScoreEntity attack;
    int start = ScoreStart(SCORE_ATTACK_START);
    if (!start || !ScoreLast(SCORE_ATTACK, &attack)) return 0;
    ScoreLine(r, 1, attack.value.count, start);
    return 1;
}

/* every one there is, to find the ids of another mode: play it, and
   look for the number on the screen */
static void ScoreList(Resp *r) {
    uint32_t made = (uint32_t)g_scoreMade;
    int n = made < SCORE_ALL ? (int)made : SCORE_ALL;
    for (int i = 0; i < n; i++) {
        uint64_t at = g_scoreAll[(made - n + i) % SCORE_ALL], parent = 0;
        int again = 0;
        for (int k = i + 1; k < n && !again; k++)
            again = g_scoreAll[(made - n + k) % SCORE_ALL] == at;
        ScoreEntity e;
        if (again || !ScoreRead(at, &e)) continue;
        DsReadNative(e.bus + BUS_PARENT, &parent, 8);
        RAppend(r, "%08x ", e.id);
        if (e.whole) RAppend(r, "%d", e.value.count);
        else RAppend(r, "%.2f", e.value.time);
        RAppend(r, " on %llx under %llx\n", (unsigned long long)e.bus,
                (unsigned long long)parent);
    }
}

static void AdminScoreSet(Resp *r, const char *arg);

/* score [raw], or score <team> <left> */
static void AdminScore(Resp *r, const char *arg) {
    ScoreEntity clock;
    if (!g_scoreHooks) {
        RAppend(r, "no score, this build of the game makes its counters "
                   "elsewhere\n");
        return;
    }
    if (*arg >= '0' && *arg <= '9') { AdminScoreSet(r, arg); return; }
    if (!ScoreConquest(r) && !ScoreBreakthrough(r))
        RAppend(r, "no score in this match\n");
    else if (ScoreLast(SCORE_CLOCK, &clock) && clock.value.time > 0 &&
             clock.value.time < 360000)
        RAppend(r, "left %.0f\n", clock.value.time);
    if (!strncmp(arg, "raw", 3)) ScoreList(r);
}
