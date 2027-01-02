/* ---- score <team> <left>: other tickets in the middle of a match ---- */

/* a rule hands a SyncedInt its number through one function. it keeps
   the number, marks it for the clients, and hands it on to whoever
   reads the entity */
#define RVA_SYNCED_INT_SET 0x2331ee0
/* the same for one output of a rule, and everybody who reads it */
#define RVA_PROPERTY_SET   0x300f2f0
#define RVA_SCORE_CONTEXT  0x22aea20
#define SCORE_CONTEXT      0x8
#define SYNCED_IN          0x98

typedef void (*SyncedSetFn)(uint64_t entity, int32_t value, int unused);
typedef void (*PropertySetFn)(uint64_t property, const int32_t *value,
                              char now);
typedef uint64_t (*ScoreContextFn)(uint64_t context);

/* Conquest counts down from the start: less what the flags cost, less
   the deaths. the first of these is a SyncedInt on its way into that
   sum, so what is added there reaches everything that follows, the end
   of the round too. where there is no such number, or it does nothing,
   the tickets themselves are put right as they arrive */
enum { HELD_LOST1, HELD_LOST2, HELD_LEFT1, HELD_LEFT2, HELD_ALL };
typedef struct {
    uint64_t entity;
    int32_t last, off;          /* what the game said, and what is added */
    int full, busy;
} ScoreHeld;
static ScoreHeld g_scoreHeld[HELD_ALL];
static int g_scoreSetOn;

/* a counter is known by its address, and the next level may make
   another one there. that one starts with nothing added */
static void ScoreForget(uint64_t entity) {
    for (int i = 0; i < HELD_ALL; i++)
        if (g_scoreHeld[i].entity == entity)
            memset(&g_scoreHeld[i], 0, sizeof g_scoreHeld[i]);
}

/* on the game's thread, for every number a SyncedInt is given */
static int32_t __attribute__((ms_abi, noinline))
ScoreGiven(uint64_t entity, int32_t value) {
    for (int i = 0; i < HELD_ALL; i++) {
        ScoreHeld *held = &g_scoreHeld[i];
        if (held->entity != entity) continue;
        if (held->busy) return value;
        int32_t last = held->last;
        held->last = value;
        /* a new round, or the tickets for a sector that was taken */
        if (i < HELD_LEFT1 ? value < last
                           : value > last && (value - last > 10 ||
                                              value >= held->full))
            held->off = 0;
        if (!held->off) return value;
        int32_t mine = value + held->off;
        if (i < HELD_LEFT1) return mine;
        if (mine < 0) mine = 0;
        held->busy = 1;
        ((PropertySetFn)ImgAddr(RVA_PROPERTY_SET))(entity + SYNCED_IN, &mine,
                                                   1);
        held->busy = 0;
        return mine;
    }
    return value;
}

/* asks ScoreGiven first, and goes on with its answer */
static int ScoreSetHook(void) {
    static const uint8_t opening[14] = {
        0x48, 0x89, 0x5c, 0x24, 0x08, 0x48, 0x89, 0x74, 0x24, 0x18,
        0x89, 0x54, 0x24, 0x10};
    static const uint8_t output[4] = {0x48, 0x8b, 0x09, 0xe9};
    static const uint8_t context[10] = {
        0x48, 0x89, 0x5c, 0x24, 0x08, 0x57, 0x48, 0x83, 0xec, 0x30};
    static const uint8_t before[] = {
        0x51, 0x41, 0x50, 0x41, 0x51,   /* push rcx, r8, r9 */
        0x48, 0x83, 0xec, 0x20, 0x48, 0xb8};
    static const uint8_t after[] = {
        0xff, 0xd0, 0x48, 0x83, 0xc4, 0x20,
        0x41, 0x59, 0x41, 0x58, 0x59, 0x89, 0xc2,   /* mov edx, eax */
        0x48, 0x89, 0x5c, 0x24, 0x08,               /* the first of its */
        0xff, 0x25, 0, 0, 0, 0};
    if (g_scoreSetOn) return 1;
    uint64_t site = ImgAddr(RVA_SYNCED_INT_SET), back = site + 5;
    if (!CanRead((void *)site, sizeof opening) ||
        memcmp((void *)site, opening, sizeof opening) ||
        memcmp((void *)ImgAddr(RVA_PROPERTY_SET), output, sizeof output) ||
        memcmp((void *)ImgAddr(RVA_SCORE_CONTEXT), context, sizeof context))
        return 0;
    uint8_t *stub = AllocNear(site), *p = stub;
    if (!stub) return 0;
    uint64_t given = (uint64_t)(void *)&ScoreGiven;
    memcpy(p, before, sizeof before); p += sizeof before;
    memcpy(p, &given, 8); p += 8;
    memcpy(p, after, sizeof after); p += sizeof after;
    memcpy(p, &back, 8);
    FlushInstructionCache(GetCurrentProcess(), stub, 0x80);
    int64_t away = (int64_t)stub - (int64_t)back;
    if (away > INT32_MAX || away < INT32_MIN || (site & 7)) return 0;
    /* eight bytes in one go, as the match is running */
    union { uint8_t byte[8]; LONG64 all; } code;
    int32_t rel = (int32_t)away;
    DWORD old;
    memcpy(code.byte, (void *)site, 8);
    code.byte[0] = 0xe9;
    memcpy(code.byte + 1, &rel, 4);
    if (!VirtualProtect((void *)site, 8, PAGE_EXECUTE_READWRITE, &old))
        return 0;
    InterlockedExchange64((volatile LONG64 *)site, code.all);
    VirtualProtect((void *)site, 8, old, &old);
    FlushInstructionCache(GetCurrentProcess(), (void *)site, 8);
    return g_scoreSetOn = 1;
}

#define SCORE_MOST 9999
static int g_setTeam, g_setLeft, g_setWay;
static const char *g_setSaid;

/* the counter with a team's tickets, and the one with what the flags
   cost it, if the mode has that */
static int ScoreOfTeam(int team, ScoreEntity *left, ScoreEntity *lost,
                       int *full) {
    ScoreEntity system, all[SCORE_KEPT];
    int n = ScoreFind(SCORE_TICKETS, all), seen = 0;
    lost->at = 0;
    if (ScoreLast(SCORE_LOST, &system)) {
        for (int i = 0; i < n; i++) {
            uint64_t parent = 0;
            if (!DsReadNative(all[i].bus + BUS_PARENT, &parent, 8) ||
                parent != system.bus) continue;
            if (++seen == team) *left = all[i];
        }
        *full = ScoreStart(team == 1 ? SCORE_START1 : SCORE_START2);
        if (seen != 2 || !*full) return 0;
        if (team == 2) *lost = system;
        else if (!ScoreLast(SCORE_LOST1, lost) || lost->bus != system.bus)
            lost->at = 0;
        return 1;
    }
    *full = ScoreStart(SCORE_ATTACK_START);
    return team == 1 && *full && ScoreLast(SCORE_ATTACK, left);
}

static void ScoreHold(ScoreHeld *held, uint64_t entity, int32_t now,
                      int32_t want, int full) {
    if (held->entity != entity) {
        memset(held, 0, sizeof *held);
        held->last = now;
        held->entity = entity;
    }
    held->full = full;
    held->off = want - held->last;
    ((SyncedSetFn)ImgAddr(RVA_SYNCED_INT_SET))(entity, held->last, 0);
}

/* on the game thread: one of two ways to give a team that many tickets.
   returns what is wrong, or NULL. whether it did anything shows once the
   game has counted again, which SCORE_SETTLES_MS is enough for */
#define SCORE_SETTLES_MS 400
static const char *ScoreSetTo(int team, int want, int way) {
    ScoreEntity left, lost;
    int full = 0;
    uint64_t engine = *(uint64_t *)ImgAddr(RVA_SERVER_ENGINE);
    if (!engine || !ScoreOfTeam(team, &left, &lost, &full))
        return "that team has no tickets in this match";
    if (!ScoreSetHook())
        return "this build of the game counts them some other way";
    ScoreHeld *sum = &g_scoreHeld[HELD_LOST1 + team - 1];
    ScoreHeld *end = &g_scoreHeld[HELD_LEFT1 + team - 1];
    uint64_t was = ((ScoreContextFn)ImgAddr(RVA_SCORE_CONTEXT))(
        engine + SCORE_CONTEXT);
    if (way == 0 && lost.at) {
        /* one at a time: first the tickets as the game counts them */
        if (end->entity == left.at && end->off)
            ScoreHold(end, left.at, left.value.count, end->last, full);
        ScoreRead(left.at, &left);
        ScoreHold(sum, lost.at, lost.value.count,
                  lost.value.count + left.value.count - want, full);
    } else {
        if (sum->entity && sum->entity == lost.at && sum->off)
            ScoreHold(sum, lost.at, lost.value.count, sum->last, full);
        ScoreRead(left.at, &left);
        ScoreHold(end, left.at, left.value.count, want, full);
    }
    ((ScoreContextFn)ImgAddr(RVA_SCORE_CONTEXT))(was);
    return NULL;
}

static void ScoreSetJob(void) {
    g_setSaid = ScoreSetTo(g_setTeam, g_setLeft, g_setWay);
}

/* somebody may die in the meantime */
static int ScoreIsNear(int got, int want) {
    return got <= want + 2 && got >= want - 25;
}

static void AdminScoreSet(Resp *r, const char *arg) {
    ScoreEntity left, lost;
    int team = 0, want = -1, full = 0, got = 0;
    char more = 0;
    if (sscanf(arg, "%d %d %c", &team, &want, &more) != 2 || team < 1 ||
        team > 2 || want < 0 || want > SCORE_MOST) {
        RAppend(r, "usage: score <1|2> <tickets left>\n");
        return;
    }
    if (!ServerPlayerMgr()) { RAppend(r, "no server running\n"); return; }
    g_setTeam = team;
    g_setLeft = want;
    for (g_setWay = 0; g_setWay < 2; g_setWay++) {
        if (!RunOnGameThread(r, ScoreSetJob, 8000)) return;
        if (g_setSaid) { RAppend(r, "failed: %s\n", g_setSaid); return; }
        Sleep(SCORE_SETTLES_MS);
        if (!ScoreOfTeam(team, &left, &lost, &full)) {
            RAppend(r, "team %d: the round is over\n", team);
            return;
        }
        got = left.value.count;
        PLog("score: team %d asked for %d, has %d, way %d", team, want, got,
             g_setWay + 1);
        if (ScoreIsNear(got, want)) break;
    }
    if (g_setWay < 2)
        RAppend(r, "team %d: %d of %d\n", team, got > 0 ? got : 0, full);
    else RAppend(r, "failed: the game put it back to %d\n", got);
}
