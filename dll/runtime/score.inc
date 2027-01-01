/* score: the tickets each team has left, and the time.

   the server keeps one record a team for its own reports, in a map
   by team number. nothing fixed points at that map, so it is found
   by its shape, once a match, by reading through memory on a slow
   thread. a number is only given when a second place agrees: every
   team's tickets are also one of the counters the mode's rules send
   to the clients. nothing is ever written */

/* the counters, an int and a float in the same kind of object */
#define RVA_COUNTER_INT    0x4a3c988
#define RVA_COUNTER_FLOAT  0x4a3be48
#define COUNTER_DATA       0x30
#define COUNTER_VALUE      0x48
/* the number the map files give the counter with the time left */
#define COUNTER_DATA_ID    0x18
#define ROUND_CLOCK_ID     0x11f03d47

#define SCORE_TEAMS        8
#define SCORE_COUNTERS     8192
#define SCORE_ANCHORS      64
#define SCORE_MOST         20000
/* the map and its counter are written a moment apart */
#define SCORE_APART        3
/* below this a counter agrees by chance */
#define SCORE_TELLING      12
#define SCORE_MISSES       3
/* both were seen below here, so this much is read first */
#define SCORE_NEAR_END     0x40000000ull
#define SCORE_MEMORY_END   0x7fffffff0000ull

typedef struct {
    uint64_t right, left, parent;
    uint64_t color;
} ScoreLinks;

/* the map itself: links to the last, first and top node, a count */
typedef struct { ScoreLinks links; uint64_t count; } ScoreMap;

typedef struct {
    ScoreLinks links;
    int32_t team, start, tickets, rest[13];
} ScoreNode;

typedef struct { int count; ScoreNode team[SCORE_TEAMS]; } ScoreTeams;

/* copies memory that may be gone by now. the handler steps over the
   copy when it faults, and what was left to do comes back */
size_t ScoreCopyRaw(void *to, const void *from, size_t size);
extern const char ScoreCopyAt[];
__asm__(".text\n\t.p2align 4\n"
        ".globl ScoreCopyRaw\n"
        "ScoreCopyRaw:\n\t"
        "pushq %rdi\n\tpushq %rsi\n\t"
        "movq %rcx, %rdi\n\tmovq %rdx, %rsi\n\tmovq %r8, %rcx\n"
        ".globl ScoreCopyAt\n"
        "ScoreCopyAt:\n\t"
        "rep movsb\n\t"
        "movq %rcx, %rax\n\tpopq %rsi\n\tpopq %rdi\n\tret\n");

static LONG CALLBACK ScoreFault(EXCEPTION_POINTERS *e) {
    if (e->ContextRecord->Rip != (uint64_t)ScoreCopyAt)
        return EXCEPTION_CONTINUE_SEARCH;
    e->ContextRecord->Rip += 2;
    return EXCEPTION_CONTINUE_EXECUTION;
}

static int ScoreCopy(void *to, uint64_t from, size_t size) {
    static volatile LONG ready;
    if (!ready) {
        if (InterlockedCompareExchange(&ready, 1, 0) == 0 &&
            !AddVectoredExceptionHandler(1, ScoreFault)) ready = -1;
    }
    if (ready < 0 || from < 0x10000 || from >= SCORE_MEMORY_END) return 0;
    return ScoreCopyRaw(to, (const void *)from, size) == 0;
}

/* the whole map, or nothing when any link or number is off */
static int ScoreRead(uint64_t at, ScoreTeams *out) {
    ScoreMap map;
    out->count = 0;
    if (!ScoreCopy(&map, at, sizeof map) || map.count < 2 ||
        map.count > SCORE_TEAMS || (map.links.color & 0xff)) return 0;
    uint64_t todo[SCORE_TEAMS * 2 + 1], from[SCORE_TEAMS * 2 + 1];
    int left = 0, playing = 0;
    unsigned seen = 0;
    todo[left] = map.links.parent;
    from[left++] = at;
    while (left) {
        uint64_t node = todo[--left], parent = from[left];
        if (!node) continue;
        if (out->count >= (int)map.count) return 0;
        ScoreNode *n = &out->team[out->count++];
        if (!ScoreCopy(n, node, sizeof *n) || n->links.parent != parent ||
            (n->links.color & 0xff) > 1 || n->team < 0 ||
            n->team >= SCORE_TEAMS || (seen & 1u << n->team) ||
            n->start < 0 || n->start > SCORE_MOST ||
            n->tickets < 0 || n->tickets > SCORE_MOST) return 0;
        /* team 0 is nobody's. it has no tickets, but it does hold the
           flags that no team has taken yet */
        if (!n->team && (n->start || n->tickets)) return 0;
        seen |= 1u << n->team;
        if (n->start >= 20) playing++;
        todo[left] = n->links.right;
        from[left++] = node;
        todo[left] = n->links.left;
        from[left++] = node;
    }
    return playing && out->count == (int)map.count && (seen & 6) == 6;
}

/* how much a map looks like the one: the record has a second map
   right behind it, as large and out of the same allocator. after
   that the larger numbers win. a map with no such neighbour and
   numbers as small as a team is counts players, for all we know */
#define SCORE_TEAM_MOST    64
static int ScoreLooks(uint64_t at, const ScoreTeams *teams) {
    struct { ScoreMap map; uint64_t allocator; } pair[2];
    int looks = 0;
    for (int i = 0; i < teams->count; i++)
        if (teams->team[i].start > looks) looks = teams->team[i].start;
    if (ScoreCopy(pair, at, sizeof pair) &&
        pair[0].allocator && pair[0].allocator == pair[1].allocator &&
        pair[0].map.count == pair[1].map.count) return looks + 2 * SCORE_MOST;
    return looks > SCORE_TEAM_MOST ? looks : 0;
}

static SRWLOCK g_scoreLock = SRWLOCK_INIT;
static uint64_t g_scoreMap, g_scoreClock;
static uint64_t g_scoreCounter[SCORE_COUNTERS];
static int g_scoreCounters, g_scoreMisses;
static volatile LONG g_scoreBusy;
static ULONGLONG g_scoreNext, g_scoreSince;
static uint64_t g_scoreMark;
static int g_scoreTries;
/* what the last look came to, for `score raw` */
static char g_scoreLast[200] = "not looked yet";

/* the numbers are not there before the round is under way, which can
   be minutes after the map is up. until then a look is short and
   often, and later rare, as the mode may have no tickets at all */
#define SCORE_YOUNG        240000

static int ScoreYoung(void) {
    return GetTickCount64() - g_scoreSince < SCORE_YOUNG;
}

/* does every team's number have a counter that says the same */
static int ScoreAgrees(const ScoreTeams *teams, int fresh) {
    int telling = 0;
    unsigned open = 0, found = 0;
    for (int i = 0; i < teams->count; i++)
        if (teams->team[i].start) {
            open |= 1u << i;
            if (teams->team[i].tickets > SCORE_TELLING) telling = 1;
        }
    if (!open || (fresh && !telling)) return 0;
    uint64_t want = (uint64_t)ImgAddr(RVA_COUNTER_INT);
    for (int c = 0; c < g_scoreCounters && found != open; c++) {
        uint8_t object[COUNTER_VALUE + 4];
        if (!ScoreCopy(object, g_scoreCounter[c], sizeof object) ||
            *(uint64_t *)object != want) continue;
        int32_t value = *(int32_t *)(object + COUNTER_VALUE);
        for (int i = 0; i < teams->count; i++)
            if ((open & ~found & 1u << i) &&
                abs(teams->team[i].tickets - value) <= SCORE_APART) {
                found |= 1u << i;
                break;
            }
    }
    return found == open;
}

static int ScoreIsClock(uint64_t at) {
    uint64_t data = 0;
    uint32_t id = 0;
    return ScoreCopy(&data, at + COUNTER_DATA, 8) &&
           ScoreCopy(&id, data + COUNTER_DATA_ID, 4) &&
           id == ROUND_CLOCK_ID;
}

typedef struct {
    uint64_t anchor[SCORE_ANCHORS], clock;
    int anchors;
    uint64_t bytes;
} ScoreSeen;

static void ScoreScan(ScoreSeen *s, uint64_t from, uint64_t to) {
    static uint64_t chunk[0x10000 / 8 + 8];
    const int words = 0x10000 / 8;
    uint64_t whole = (uint64_t)ImgAddr(RVA_COUNTER_INT);
    uint64_t part = (uint64_t)ImgAddr(RVA_COUNTER_FLOAT);
    MEMORY_BASIC_INFORMATION mbi;
    while (from < to && VirtualQuery((void *)from, &mbi, sizeof mbi)) {
        uint64_t base = (uint64_t)mbi.BaseAddress;
        uint64_t end = base + mbi.RegionSize;
        if (end <= from) break;
        int usable = mbi.State == MEM_COMMIT && mbi.Type == MEM_PRIVATE &&
                     (mbi.Protect == PAGE_READWRITE ||
                      mbi.Protect == PAGE_EXECUTE_READWRITE);
        if (base < from) base = from;
        for (uint64_t at = base; usable && at < end; at += 0x10000) {
            /* a little of the next piece, for what lies across */
            size_t size = end - at < sizeof chunk ? end - at : sizeof chunk;
            memset((uint8_t *)chunk + size, 0, sizeof chunk - size);
            if (!ScoreCopy(chunk, at, size)) break;
            for (int i = 0; i < words; i++) {
                if (chunk[i] == whole) {
                    if (g_scoreCounters < SCORE_COUNTERS)
                        g_scoreCounter[g_scoreCounters++] = at + i * 8;
                } else if (chunk[i] == part) {
                    if (!s->clock && ScoreIsClock(at + i * 8))
                        s->clock = at + i * 8;
                } else if (chunk[i + 4] - 2 <= SCORE_TEAMS - 2 &&
                           !(chunk[i + 3] & 0xff) && chunk[i + 2]) {
                    ScoreTeams teams;
                    if (s->anchors < SCORE_ANCHORS &&
                        ScoreRead(at + i * 8, &teams))
                        s->anchor[s->anchors++] = at + i * 8;
                }
            }
            s->bytes += size;
            /* the match matters more than this does */
            if (!((at - base) & 0x1ffffff)) Sleep(1);
        }
        from = end;
    }
}

static int ScorePick(const ScoreSeen *s) {
    int best = 0;
    for (int i = 0; i < s->anchors; i++) {
        ScoreTeams teams;
        if (!ScoreRead(s->anchor[i], &teams)) continue;
        int looks = ScoreLooks(s->anchor[i], &teams);
        int agrees = ScoreAgrees(&teams, 1);
        if (i < 8)
            PLog("score: %p starts at %d%s, %s", (void *)s->anchor[i],
                 looks % (2 * SCORE_MOST),
                 looks > 2 * SCORE_MOST ? " as a pair" : "",
                 agrees ? "a counter agrees" : "no counter agrees");
        if (!agrees || looks <= best) continue;
        best = looks;
        g_scoreMap = s->anchor[i];
        g_scoreClock = s->clock;
    }
    return best > 0;
}

/* when nothing was found though a round is on: every place that holds
   a team, a start and one of the counters' numbers goes to the log,
   with what lies around it, to see what the search got wrong */
static void ScoreTrace(void) {
    static uint8_t known[SCORE_MOST / 8 + 1];
    static uint64_t chunk[0x10000 / 8 + 1];
    memset(known, 0, sizeof known);
    int numbers = 0, shown = 0;
    for (int c = 0; c < g_scoreCounters; c++) {
        int32_t value = 0;
        if (!ScoreCopy(&value, g_scoreCounter[c] + COUNTER_VALUE, 4) ||
            value <= SCORE_TEAM_MOST || value > SCORE_MOST) continue;
        known[value / 8] |= 1 << value % 8;
        if (numbers++ < 12) PLog("score: a counter says %d", value);
    }
    MEMORY_BASIC_INFORMATION mbi;
    for (uint64_t at = 0x10000; numbers && shown < 12 && at < SCORE_NEAR_END &&
         VirtualQuery((void *)at, &mbi, sizeof mbi);
         at = (uint64_t)mbi.BaseAddress + mbi.RegionSize) {
        if (mbi.State != MEM_COMMIT || mbi.Type != MEM_PRIVATE ||
            mbi.Protect != PAGE_READWRITE) continue;
        uint64_t end = (uint64_t)mbi.BaseAddress + mbi.RegionSize;
        for (uint64_t p = at; p < end && shown < 12; p += 0x10000) {
            size_t size = end - p < sizeof chunk ? end - p : sizeof chunk;
            memset(chunk, 0, sizeof chunk);
            if (!ScoreCopy(chunk, p, size)) break;
            for (int i = 0; i < 0x10000 / 8 && shown < 12; i++) {
                uint32_t team = (uint32_t)chunk[i], left;
                uint32_t start = (uint32_t)(chunk[i] >> 32);
                left = (uint32_t)chunk[i + 1];
                if (team - 1 > 1 || start < 20 || start > SCORE_MOST ||
                    left > start || !(known[left / 8] >> left % 8 & 1))
                    continue;
                uint64_t link[4] = {0};
                int32_t n[16] = {0};
                ScoreCopy(link, p + i * 8 - 32, sizeof link);
                ScoreCopy(n, p + i * 8, sizeof n);
                PLog("score: %p links %llx %llx %llx %llx is %d %d %d %d %d "
                     "%d %d %d %d %d %d %d %d %d %d %d",
                     (void *)(p + i * 8), (unsigned long long)link[0],
                     (unsigned long long)link[1], (unsigned long long)link[2],
                     (unsigned long long)link[3], n[0], n[1], n[2], n[3],
                     n[4], n[5], n[6], n[7], n[8], n[9], n[10], n[11], n[12],
                     n[13], n[14], n[15]);
                ScoreMap map;
                if (link[2] && ScoreCopy(&map, link[2], sizeof map))
                    PLog("score:   under %llx %llx %llx %llx %llx",
                         (unsigned long long)map.links.right,
                         (unsigned long long)map.links.left,
                         (unsigned long long)map.links.parent,
                         (unsigned long long)map.links.color,
                         (unsigned long long)map.count);
                shown++;
            }
        }
    }
    PLog("score: %d numbers, %d places with one", numbers, shown);
}

static DWORD WINAPI ScoreFindThread(LPVOID param) {
    (void)param;
    SetThreadPriority(GetCurrentThread(), THREAD_PRIORITY_LOWEST);
    ULONGLONG began = GetTickCount64();
    static ScoreSeen seen;
    memset(&seen, 0, sizeof seen);
    AcquireSRWLockExclusive(&g_scoreLock);
    g_scoreCounters = g_scoreMisses = 0;
    ScoreScan(&seen, 0x10000, SCORE_NEAR_END);
    int found = ScorePick(&seen);
    if (!found && (!ScoreYoung() || g_scoreTries % 3 == 0)) {
        ScoreScan(&seen, SCORE_NEAR_END, SCORE_MEMORY_END);
        found = ScorePick(&seen);
    }
    g_scoreTries++;
    g_scoreNext = GetTickCount64() + (ScoreYoung() ? 5000 : 30000);
    snprintf(g_scoreLast, sizeof g_scoreLast,
             "look %d %s, %d alike, %d counters%s, %llu MB in %llu ms",
             g_scoreTries, found ? "found it" : "found nothing",
             seen.anchors, g_scoreCounters, seen.clock ? " and a clock" : "",
             (unsigned long long)(seen.bytes >> 20),
             (unsigned long long)(GetTickCount64() - began));
    PLog("score: %s", g_scoreLast);
    /* about one, two and a half and four minutes after the map */
    if (!found && g_scoreCounters > 20 &&
        (g_scoreTries == 12 || g_scoreTries == 30 || g_scoreTries == 46))
        ScoreTrace();
    ReleaseSRWLockExclusive(&g_scoreLock);
    InterlockedExchange(&g_scoreBusy, 0);
    return 0;
}

static void ScoreLook(void) {
    if (GetTickCount64() < g_scoreNext ||
        InterlockedCompareExchange(&g_scoreBusy, 1, 0)) return;
    HANDLE thread = CreateThread(NULL, 0, ScoreFindThread, NULL, 0, NULL);
    if (thread) CloseHandle(thread);
    else InterlockedExchange(&g_scoreBusy, 0);
}

static void ScoreForget(void) {
    g_scoreMap = g_scoreClock = 0;
    g_scoreNext = 0;
    g_scoreTries = 0;
    g_scoreSince = GetTickCount64();
}

/* score [raw]: what was found, or that it is being looked for. the
   mark is another number for every level, where all starts anew */
static void AdminScore(Resp *r, const char *arg, uint64_t mark) {
    int raw = !strncmp(arg, "raw", 3);
    if (!TryAcquireSRWLockExclusive(&g_scoreLock)) {
        RAppend(r, "no score yet, looking for it\n");
        return;
    }
    if (mark != g_scoreMark || !g_scoreSince) {
        g_scoreMark = mark;
        ScoreForget();
    }
    ScoreTeams teams;
    int good = g_scoreMap && ScoreRead(g_scoreMap, &teams);
    if (good) {
        g_scoreMisses = ScoreAgrees(&teams, 0) ? 0 : g_scoreMisses + 1;
        good = g_scoreMisses < SCORE_MISSES;
    }
    if (!good) {
        if (g_scoreMap) ScoreForget();
        RAppend(r, ScoreYoung() ? "no score yet, looking for it\n"
                                : "no score in this match\n");
        if (raw) RAppend(r, "%s\n", g_scoreLast);
        ReleaseSRWLockExclusive(&g_scoreLock);
        ScoreLook();
        return;
    }
    for (int team = 1; team < SCORE_TEAMS; team++)
        for (int i = 0; i < teams.count; i++) {
            ScoreNode *n = &teams.team[i];
            if (n->team != team) continue;
            if (n->start)
                RAppend(r, "team %d: %d of %d\n", team, n->tickets, n->start);
            if (!raw) continue;
            RAppend(r, "  rest");
            for (int k = 0; k < 13; k++) RAppend(r, " %d", n->rest[k]);
            RAppend(r, "\n");
        }
    float time = 0;
    if (g_scoreClock && ScoreIsClock(g_scoreClock) &&
        ScoreCopy(&time, g_scoreClock + COUNTER_VALUE, 4) &&
        time > 0 && time < 360000)
        RAppend(r, "left %.0f\n", time);
    if (raw)
        RAppend(r, "%s\nmap %p clock %p counters %d misses %d\n", g_scoreLast,
                (void *)g_scoreMap, (void *)g_scoreClock, g_scoreCounters,
                g_scoreMisses);
    ReleaseSRWLockExclusive(&g_scoreLock);
}
