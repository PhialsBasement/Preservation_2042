/* ---- settings an Arena cannot carry ----

   An Arena holds mutators, 407 of the game's 24100 settings. The
   backend puts any other one in a field of its own after them, which
   the game skips. They are written straight into the registry, where
   the level's entities read them as they come up. */

#define MORE_TAG  0x7a   /* field 15, a list shaped like the Arena's */
#define MORE_MOST 16
#define MORE_SCAN_MS 250
#define MORE_SOON 40          /* looks for a missing one that often */
#define MORE_LATER_MS 5000    /* and then this rarely */

typedef struct {
    uint32_t id, type, want, old;
    uint32_t index;
    uint64_t def;       /* 0 until found */
    int kept;           /* `old` holds what was there before */
    int told;
} MoreSetting;

static MoreSetting g_more[MORE_MOST];
static int g_moreCount;
static uint64_t g_moreSeen[3];
static ULONGLONG g_moreTried;
static int g_moreMissed;
static volatile LONG g_moreLock;

static void MoreEnter(void) {
    while (InterlockedCompareExchange(&g_moreLock, 1, 0)) Sleep(0);
}
static void MoreLeave(void) { InterlockedExchange(&g_moreLock, 0); }

/* how much of it is the game's. all of it when nothing follows */
static uint32_t MoreCut(const uint8_t *data, uint32_t len) {
    const uint8_t *at = data, *end = data + len;
    while (at < end) {
        const uint8_t *from = at;
        uint64_t tag, size;
        if (!ArenaVarint(&at, end, &tag)) return len;
        if (tag == MORE_TAG) return (uint32_t)(from - data);
        switch (tag & 7) {
        case 0: if (!ArenaVarint(&at, end, &size)) return len; continue;
        case 1: size = 8; break;
        case 2: if (!ArenaVarint(&at, end, &size)) return len; break;
        case 5: size = 4; break;
        default: return len;
        }
        if (size > (uint64_t)(end - at)) return len;
        at += size;
    }
    return len;
}

static int MoreParse(const uint8_t *data, uint32_t len, MoreSetting *out) {
    const uint8_t *at = data + MoreCut(data, len), *end = data + len, *next;
    uint64_t size;
    int n = 0;
    if (at >= end || *at++ != MORE_TAG) return 0;
    if (!ArenaVarint(&at, end, &size) || size > (uint64_t)(end - at))
        return 0;
    end = at + size;
    while (n < MORE_MOST && ArenaNested(&at, end, &next)) {
        MoreSetting s;
        uint64_t v;
        memset(&s, 0, sizeof s);
        if (at < next && *at++ == 0x08 && ArenaVarint(&at, next, &v) &&
            at < next) {
            uint8_t tag = *at++;
            s.id = (uint32_t)v;
            if (tag == 0x15 && next - at >= 4) {
                memcpy(&s.want, at, 4);
                s.type = MUTATOR_FLOAT;
            } else if ((tag == 0x18 || tag == 0x28) &&
                       ArenaVarint(&at, next, &v)) {
                s.want = (uint32_t)v;
                s.type = tag == 0x18 ? MUTATOR_INT : MUTATOR_BOOL;
            }
            if (s.type) out[n++] = s;
        }
        at = next;
    }
    return n;
}

/* the arrays of definitions and values, and how long they are */
static int MoreArrays(uint64_t seen[3]) {
    uint64_t reg = *(uint64_t *)ImgAddr(RVA_MUTATORS);
    if (!reg || !CanRead((void *)reg, 0x18)) return 0;
    uint64_t holder = *(uint64_t *)reg, defs = *(uint64_t *)(reg + 0x10);
    if (!CanRead((void *)holder, 0x10) || !CanRead((void *)defs, 0x18))
        return 0;
    uint64_t values = *(uint64_t *)(holder + 8);
    if (!CanRead((void *)values, 0x18)) return 0;
    uint64_t from = *(uint64_t *)(defs + 8), to = *(uint64_t *)(defs + 0x10);
    if (to < from || (to - from) / 8 > MUTATORS_MOST) return 0;
    seen[0] = from;
    seen[1] = (to - from) / 8;
    seen[2] = *(uint64_t *)(values + 8);
    return CanRead((void *)from, seen[1] * 8) &&
           CanRead((void *)seen[2], seen[1] * 16);
}

static void MoreFind(const uint64_t seen[3]) {
    for (int k = 0; k < g_moreCount; k++) g_more[k].def = 0;
    for (uint64_t i = 0; i < seen[1]; i++) {
        uint64_t def = ((uint64_t *)seen[0])[i];
        if (!def || !CanRead((void *)def, 0x48)) continue;
        uint32_t id = *(uint32_t *)(def + DEF_ID);
        for (int k = 0; k < g_moreCount; k++) {
            if (g_more[k].id != id) continue;
            uint32_t type = *(uint32_t *)(def + DEF_TYPE);
            uint32_t index = *(uint32_t *)(def + DEF_INDEX);
            if (type != g_more[k].type || index >= seen[1]) {
                if (!g_more[k].told++)
                    PLog("arena: %08x is another kind of setting, left "
                         "alone", id);
                continue;
            }
            g_more[k].def = def;
            g_more[k].index = index;
        }
    }
    memcpy(g_moreSeen, seen, sizeof g_moreSeen);
}

static int MoreWritable(uint64_t at, size_t len) {
    MEMORY_BASIC_INFORMATION mbi;
    if (at < 0x10000 ||
        VirtualQuery((void *)at, &mbi, sizeof mbi) != sizeof mbi) return 0;
    return mbi.State == MEM_COMMIT && !(mbi.Protect & PAGE_GUARD) &&
           at + len <= (uint64_t)mbi.BaseAddress + mbi.RegionSize &&
           (mbi.Protect & (PAGE_READWRITE | PAGE_WRITECOPY |
                           PAGE_EXECUTE_READWRITE | PAGE_EXECUTE_WRITECOPY));
}

/* where one setting's value is now, 0 when it cannot be told */
static uint64_t MoreValue(const MoreSetting *s) {
    uint64_t at = g_moreSeen[2] + 16 * (uint64_t)s->index + 8;
    if (!s->def || !CanRead((void *)s->def, 0x48) ||
        *(uint32_t *)(s->def + DEF_ID) != s->id || !CanRead((void *)at, 8))
        return 0;
    at = *(uint64_t *)at;
    return MoreWritable(at, s->type == MUTATOR_BOOL ? 1 : 4) ? at : 0;
}

static uint32_t MoreRead(const MoreSetting *s, uint64_t at) {
    return s->type == MUTATOR_BOOL ? *(uint8_t *)at : *(uint32_t *)at;
}
static void MoreWrite(const MoreSetting *s, uint64_t at, uint32_t value) {
    if (s->type == MUTATOR_BOOL) *(uint8_t *)at = (uint8_t)value;
    else *(volatile uint32_t *)at = value;
}

/* 1 when the settings can be written. the registry is built again
   while a level loads, and is unreadable meanwhile. one setting that
   is not in it does not hold up the others, and looking for it goes
   through the whole registry, so that is not done all the time */
static int MoreReady(void) {
    uint64_t seen[3];
    int same = MoreArrays(seen) && !memcmp(seen, g_moreSeen, sizeof seen);
    ULONGLONG now = GetTickCount64(), since = now - g_moreTried;
    if (same) {
        int lost = 0;
        for (int k = 0; k < g_moreCount; k++)
            if (!g_more[k].def) lost = 1;
        if (!lost || since < (g_moreMissed < MORE_SOON ? MORE_SCAN_MS
                                                       : MORE_LATER_MS))
            return 1;
        g_moreMissed++;
    } else {
        if (g_moreTried && since < MORE_SCAN_MS) return 0;
        g_moreMissed = 0;
    }
    g_moreTried = now;
    RefreshRanges();
    if (!MoreArrays(seen)) return 0;
    MoreFind(seen);
    return 1;
}

/* makes every setting what was asked. how many had to be changed */
static int MoreHoldLocked(const char *who) {
    int changed = 0;
    if (!g_moreCount || !MoreReady()) return 0;
    for (int k = 0; k < g_moreCount; k++) {
        MoreSetting *s = &g_more[k];
        uint64_t at = MoreValue(s);
        if (!at) {
            if (!s->told++)
                PLog("arena: %s has no setting %08x", who, s->id);
            continue;
        }
        uint32_t now = MoreRead(s, at);
        if (now == s->want) {
            if (!s->kept && !s->told++)
                PLog("arena: %s had %08x at %08x already", who, s->id, now);
            continue;
        }
        if (!s->kept) { s->old = now; s->kept = 1; }
        MoreWrite(s, at, s->want);
        changed++;
        PLog("arena: %s setting %08x was %08x, now %08x", who, s->id, now,
             MoreRead(s, at));
    }
    return changed;
}

static int MoreHold(const char *who) {
    MoreEnter();
    int changed = MoreHoldLocked(who);
    MoreLeave();
    return changed;
}

/* the last match's settings go back, this one's are taken on */
static int MoreTake(const uint8_t *data, uint32_t len, const char *who) {
    MoreEnter();
    if (g_moreCount) {
        g_moreTried = 0;
        if (MoreReady())
            for (int k = 0; k < g_moreCount; k++) {
                uint64_t at = g_more[k].kept ? MoreValue(&g_more[k]) : 0;
                if (at) MoreWrite(&g_more[k], at, g_more[k].old);
            }
    }
    g_moreCount = len ? MoreParse(data, len, g_more) : 0;
    memset(g_moreSeen, 0, sizeof g_moreSeen);
    g_moreTried = 0;
    int changed = MoreHoldLocked(who);
    MoreLeave();
    return changed;
}

/* ---- the player's side: the same Arena, out of the stream ---- */

#define MORE_WATCH_MS 240000
static uint64_t g_morePlayerCb;
static volatile ULONGLONG g_moreUntil;

static uint64_t MorePlayerCb(uint64_t sub, const char *name,
                             const uint8_t *data, uint32_t len) {
    typedef uint64_t (*Cb)(uint64_t, const char *, const uint8_t *, uint32_t);
    uint32_t cut = data && len <= ARENA_MAX ? MoreCut(data, len) : len;
    uint64_t rc = ((Cb)g_morePlayerCb)(sub, name, data, cut);
    if (data && len <= ARENA_MAX) {
        MoreTake(data, len, "player");
        g_moreUntil = GetTickCount64() + MORE_WATCH_MS;
    }
    return rc;
}

/* the registry is built again between the join and the level */
static DWORD WINAPI MoreWatch(LPVOID param) {
    (void)param;
    for (;;) {
        int busy = g_moreCount && GetTickCount64() < g_moreUntil;
        if (busy) MoreHold("player");
        Sleep(busy ? 10 : 200);
    }
    return 0;
}

static void MoreInstallPlayer(void) {
    uint64_t *slot = (uint64_t *)ImgAddr(RVA_ARENA_VT_CB);
    DWORD old;
    if (g_morePlayerCb) return;
    if (!CanRead(slot, 8) || *slot != ImgAddr(RVA_ARENA_CB)) {
        PLog("arena: unexpected stream callback, only mutators reach the "
             "player");
        return;
    }
    if (!VirtualProtect(slot, 8, PAGE_READWRITE, &old)) return;
    g_morePlayerCb = *slot;
    *slot = (uint64_t)(void *)&MorePlayerCb;
    VirtualProtect(slot, 8, old, &old);
    CreateThread(NULL, 0, MoreWatch, NULL, 0, NULL);
    PLog("arena: the player takes settings beyond the mutators");
}
