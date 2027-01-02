/* ---- match Arena: the mutators a match is played under ---- */

/* the client's own GameArenaStream callback parses an Arena and
   applies it. the server copy carries the same client object,
   so its Arena goes through the same call */
#define RVA_ARENA_CB     0xad4e80
#define RVA_ARENA_VT     0x47b08b0
#define RVA_ARENA_VT_CB  0x47b08e0
#define RVA_ARENA_VT_MSG 0x47b08f8
#define ARENA_OBJ_SIZE   0x160
#define ARENA_MUTATORS   0xc0
/* an experience may come with the settings. Python refuses more */
#define ARENA_MAX        (1 << 20)

/* puts every mutator back to its default */
#define RVA_MUTATOR_RESET 0xb0b320
/* the "settings changed" message, and the server's bus */
#define RVA_MUTATOR_MSG_CTOR 0x4542230
#define MUTATOR_MSG_SIZE     0x30
#define RVA_SERVER_BUS       0x5f22058
#define BUS_MANAGER          0x18

/* registry: [0] holds the values, [2] the definitions. it lists
   every tweakable in the game, 24100 of them on this build */
#define RVA_MUTATORS      0x60fb318
#define MUTATORS_MOST     0x100000
#define ARENA_IDS_MOST    256
#define DEF_INDEX         0x28
#define DEF_TYPE          0x38
#define DEF_ID            0x3c
#define MUTATOR_BOOL     0x155eed5cu
#define MUTATOR_INT       0xe19e1ac1u
#define MUTATOR_FLOAT     0xc17e0ba2u

typedef void (*ArenaCbFn)(uint64_t sub, const char *name,
                          const uint8_t *data, uint32_t len);
typedef void (*MutatorResetFn)(uint64_t mutators);
typedef uint64_t (*MutatorMsgCtor)(uint64_t msg);

static const char ARENA_STREAM[16] = "GameArenaStream";

static int HexNibble(int c) {
    if (c >= '0' && c <= '9') return c - '0';
    if (c >= 'a' && c <= 'f') return c - 'a' + 10;
    if (c >= 'A' && c <= 'F') return c - 'A' + 10;
    return -1;
}

/* the rest of the file as bytes, skipping anything but hex */
static uint32_t ArenaReadHex(FILE *f, uint8_t *out, uint32_t max) {
    uint32_t n = 0;
    int hi = -1, c;
    while ((c = fgetc(f)) != EOF && n < max) {
        int v = HexNibble(c);
        if (v < 0) continue;
        if (hi < 0) { hi = v; continue; }
        out[n++] = (uint8_t)(hi << 4 | v);
        hi = -1;
    }
    return n;
}

/* ---- the server copy ---- */

static uint8_t g_srvArena[ARENA_MAX];
static uint32_t g_srvArenaLen;
static uint64_t g_srvArenaObj;
/* set while the last Arena applied here is still in force */
static int g_srvArenaOn;
static uint32_t g_srvArenaSum;
static uint32_t g_srvIds[ARENA_IDS_MOST];
static int g_srvIdCount;

/* level, layer inclusion, then the Arena. the first two have to
   name the match being loaded, so a stale file does nothing */
static uint32_t ArenaServerFile(const char *level, const char *incl) {
    FILE *f = fopen("bf2042_arena_server.txt", "r");
    if (!f) return 0;
    char forLevel[256] = "", forIncl[192] = "";
    uint32_t n = 0;
    if (fgets(forLevel, sizeof forLevel, f) &&
        fgets(forIncl, sizeof forIncl, f)) {
        forLevel[strcspn(forLevel, "\r\n")] = 0;
        forIncl[strcspn(forIncl, "\r\n")] = 0;
        if (_stricmp(forLevel, level) == 0 && _stricmp(forIncl, incl) == 0)
            n = ArenaReadHex(f, g_srvArena, sizeof g_srvArena);
        else
            PLog("arena: the server file is for %s, ignored", forLevel);
    }
    fclose(f);
    return n;
}

static int ArenaObjValid(uint64_t obj) {
    if (!obj || !CanRead((void *)obj, ARENA_OBJ_SIZE)) return 0;
    const uint64_t *at = (const uint64_t *)obj;
    return at[0] == ImgAddr(RVA_ARENA_VT) &&
           at[1] == ImgAddr(RVA_ARENA_VT_CB) &&
           at[2] == ImgAddr(RVA_ARENA_VT_MSG) &&
           CanRead((void *)at[ARENA_MUTATORS / 8], 0x30);
}

/* walks the heap, so never on the game thread */
static uint64_t ArenaFindObj(void) {
    if (ArenaObjValid(g_srvArenaObj)) return g_srvArenaObj;
    MEMORY_BASIC_INFORMATION mbi;
    uint8_t *p = 0;
    uint64_t want = ImgAddr(RVA_ARENA_VT);
    while (VirtualQuery(p, &mbi, sizeof mbi) == sizeof mbi) {
        uint8_t *next = (uint8_t *)mbi.BaseAddress + mbi.RegionSize;
        if (mbi.State == MEM_COMMIT && mbi.Protect == PAGE_READWRITE &&
            mbi.RegionSize <= 0x40000000) {
            const uint64_t *scan = (const uint64_t *)mbi.BaseAddress;
            size_t count = mbi.RegionSize / 8;
            for (size_t i = 0; i < count; i++)
                if (scan[i] == want && ArenaObjValid((uint64_t)&scan[i]))
                    return (uint64_t)&scan[i];
        }
        if (next <= p) break;
        p = next;
    }
    return 0;
}

static int ArenaVarint(const uint8_t **at, const uint8_t *end,
                       uint64_t *out) {
    *out = 0;
    for (int shift = 0; *at < end && shift < 64; shift += 7) {
        uint8_t b = *(*at)++;
        *out |= (uint64_t)(b & 0x7f) << shift;
        if (!(b & 0x80)) return 1;
    }
    return 0;
}

/* a length delimited field 1, which is all an Arena nests */
static int ArenaNested(const uint8_t **at, const uint8_t *end,
                       const uint8_t **stop) {
    uint64_t len;
    if (*at >= end || *(*at)++ != 0x0a) return 0;
    if (!ArenaVarint(at, end, &len) || len > (uint64_t)(end - *at)) return 0;
    *stop = *at + len;
    return 1;
}

/* the ids of the mutators an Arena sets */
static int ArenaIds(const uint8_t *data, uint32_t len, uint32_t *ids,
                    int max) {
    const uint8_t *at = data, *end, *next;
    int n = 0;
    if (!ArenaNested(&at, data + len, &end)) return 0;
    while (n < max && ArenaNested(&at, end, &next)) {
        uint64_t id;
        if (at < next && *at++ == 0x08 && ArenaVarint(&at, next, &id))
            ids[n++] = (uint32_t)id;
        at = next;
    }
    return n;
}

/* the script of the match's experience, which the backend puts behind
   everything the game itself reads. the next Arena replaces it */
#define ARENA_SCRIPT 100
static char *g_script;
static uint32_t g_scriptLen;

/* keeps an Arena's script, and returns how long the Arena is without */
static uint32_t ArenaTakeScript(const uint8_t *arena, uint32_t len) {
    const uint8_t *at = arena, *end = arena + len;
    free(g_script);
    g_script = NULL;
    g_scriptLen = 0;
    while (at < end) {
        const uint8_t *start = at;
        uint64_t tag, size;
        if (!ArenaVarint(&at, end, &tag) || (tag & 7) != 2 ||
            !ArenaVarint(&at, end, &size) || size > (uint64_t)(end - at))
            break;
        if (tag >> 3 != ARENA_SCRIPT) { at += size; continue; }
        g_script = malloc(size + 1);
        if (!g_script) break;
        memcpy(g_script, at, size);
        g_script[size] = 0;
        g_scriptLen = (uint32_t)size;
        return (uint32_t)(start - arena);
    }
    return len;
}

/* the texts of the experience, as JSON. the server wants them as well: it
   sends no message that has none of its own */
#define ARENA_MOD      3
#define ARENA_MOD_TEXT 3
static char *g_texts;
static uint32_t g_textsLen;
static int g_textsNew;
/* set as a level is about to load, and read on the game thread */
static SRWLOCK g_textsLock = SRWLOCK_INIT;

/* a field of bytes in a message, or NULL */
static const uint8_t *ArenaField(const uint8_t *at, const uint8_t *end,
                                 uint32_t field, uint32_t *size) {
    while (at < end) {
        uint64_t tag, value;
        if (!ArenaVarint(&at, end, &tag) || !ArenaVarint(&at, end, &value))
            return NULL;
        if ((tag & 7) == 0) continue;
        if ((tag & 7) != 2 || value > (uint64_t)(end - at)) return NULL;
        if (tag >> 3 == field) {
            *size = (uint32_t)value;
            return at;
        }
        at += value;
    }
    return NULL;
}

static void ArenaKeepTexts(const uint8_t *arena, uint32_t len) {
    uint32_t size = 0;
    const uint8_t *mod = ArenaField(arena, arena + len, ARENA_MOD, &size);
    const uint8_t *texts = mod ? ArenaField(mod, mod + size, ARENA_MOD_TEXT,
                                            &size) : NULL;
    AcquireSRWLockExclusive(&g_textsLock);
    free(g_texts);
    g_texts = texts && size ? malloc(size + 1) : NULL;
    g_textsLen = g_texts ? size : 0;
    if (g_texts) {
        memcpy(g_texts, texts, size);
        g_texts[size] = 0;
    }
    g_textsNew = 1;
    ReleaseSRWLockExclusive(&g_textsLock);
}

/* what the match server applies: nothing when there are no settings,
   as with an experience that only has texts for the players */
static uint32_t ArenaForServer(const uint8_t *arena, uint32_t len) {
    uint32_t id;
    ArenaKeepTexts(arena, len);
    return ArenaIds(arena, len, &id, 1) ? len : 0;
}

/* how many of the Arena's plain settings the registry has, and a
   sum of their values, so a wipe shows. -1 when unreadable */
static int MutatorSurvey(const uint32_t *ids, int count, uint32_t *sum) {
    uint64_t reg = *(uint64_t *)ImgAddr(RVA_MUTATORS);
    if (!reg || !CanRead((void *)reg, 0x18)) return -1;
    uint64_t holder = *(uint64_t *)reg;
    uint64_t defs = *(uint64_t *)(reg + 0x10);
    if (!CanRead((void *)holder, 0x10) || !CanRead((void *)defs, 0x18))
        return -1;
    uint64_t values = *(uint64_t *)(holder + 8);
    if (!CanRead((void *)values, 0x18)) return -1;
    uint64_t defAt = *(uint64_t *)(defs + 8);
    uint64_t defEnd = *(uint64_t *)(defs + 0x10);
    uint64_t valAt = *(uint64_t *)(values + 8);
    uint64_t n = (defEnd - defAt) / 8;
    if (defEnd < defAt || n > MUTATORS_MOST) return -1;
    if (!CanRead((void *)defAt, n * 8) || !CanRead((void *)valAt, n * 16))
        return -1;
    int found = 0;
    uint32_t hash = 0x811c9dc5u;
    for (uint64_t i = 0; i < n; i++) {
        uint64_t def = ((uint64_t *)defAt)[i];
        if (!def || !CanRead((void *)def, 0x48)) continue;
        uint32_t id = *(uint32_t *)(def + DEF_ID);
        int ours = 0;
        for (int k = 0; k < count && !ours; k++) ours = ids[k] == id;
        uint32_t index = *(uint32_t *)(def + DEF_INDEX);
        if (!ours || index >= n) continue;
        uint32_t type = *(uint32_t *)(def + DEF_TYPE);
        uint64_t data = *(uint64_t *)(valAt + 16 * (uint64_t)index + 8);
        uint32_t now;
        if (type == MUTATOR_BOOL) {
            if (!CanRead((void *)data, 1)) continue;
            now = *(uint8_t *)data;
        } else if (type == MUTATOR_INT || type == MUTATOR_FLOAT) {
            if (!CanRead((void *)data, 4)) continue;
            now = *(uint32_t *)data;
        } else {
            continue;
        }
        found++;
        hash = (hash ^ now) * 0x01000193u;
    }
    *sum = hash;
    return found;
}

/* the client side of the copy resets every mutator as it changes
   level, which undoes the server's Arena before the level reads
   it. the reset returns at once while an Arena is in force */
static int ArenaBlockReset(int block) {
    static const uint8_t code[3] = {0x48, 0x8b, 0x09};
    uint8_t *at = (uint8_t *)ImgAddr(RVA_MUTATOR_RESET);
    uint8_t want = block ? 0xc3 : code[0];
    if (!CanRead(at, 3) || memcmp(at + 1, code + 1, 2) ||
        (at[0] != code[0] && at[0] != 0xc3)) {
        PLog("arena: unexpected reset code at %p, left alone", (void *)at);
        return 0;
    }
    if (at[0] == want) return 1;
    DWORD old;
    if (!VirtualProtect(at, 1, PAGE_EXECUTE_READWRITE, &old)) return 0;
    at[0] = want;
    VirtualProtect(at, 1, old, &old);
    FlushInstructionCache(GetCurrentProcess(), at, 1);
    return 1;
}

/* on the game thread: an Arena, or the defaults when this match
   has none and the last one did */
static void ArenaServerJob(void) {
    uint64_t obj = g_srvArenaObj;
    if (!ArenaObjValid(obj)) {
        PLog("arena: server object %p went away", (void *)obj);
        return;
    }
    if (g_srvArenaLen) {
        /* clear the last one first: what the new Arena leaves out
           belongs at its default, not at the old match's value */
        if (g_srvArenaOn && ArenaBlockReset(0))
            ((MutatorResetFn)ImgAddr(RVA_MUTATOR_RESET))(
                obj + ARENA_MUTATORS);
        ((ArenaCbFn)ImgAddr(RVA_ARENA_CB))(obj + 8, ARENA_STREAM,
                                           g_srvArena, g_srvArenaLen);
        g_srvArenaOn = 1;
        g_srvIdCount = ArenaIds(g_srvArena, g_srvArenaLen, g_srvIds,
                                ARENA_IDS_MOST);
        PLog("arena: server applied %d settings, %d readable back",
             g_srvIdCount,
             MutatorSurvey(g_srvIds, g_srvIdCount, &g_srvArenaSum));
        ArenaBlockReset(1);
        return;
    }
    if (!ArenaBlockReset(0)) return;
    ((MutatorResetFn)ImgAddr(RVA_MUTATOR_RESET))(obj + ARENA_MUTATORS);
    g_srvArenaOn = 0;
    PLog("arena: server back to defaults");
}

/* ---- sending it to every player, as EA's server did ---- */

/* the server's handler for a joining player announces the stream.
   each connection carries a file sender beside it, still whole in
   retail because the client uploads through the same class */
#define RVA_ANNOUNCE_SLOT   0x47bb880
#define RVA_ANNOUNCE        0xb69ca0
#define MSG_PLAYER_JOINING  0x87a03ebbu
#define MSG_ID              0x0c
#define MSG_CONNECTION      0x30
/* on the server's side of a connection. the client's is 0x800 */
#define CONN_FILES          0xa010
#define RVA_FILES_VT        0x4e4d418
#define RVA_BUFFER_NEW      0x940870
#define RVA_BUFFER_END      0x940b90
#define RVA_FILES_QUEUE     0x2a30ca0
#define RVA_FILES_START     0x2a2d630

typedef void (*AnnounceFn)(void *self, uint64_t msg);
typedef void (*BufferNewFn)(void *buf, const void *data, uint64_t size,
                            const char *name);
typedef void (*BufferEndFn)(void *buf);
typedef void (*FilesQueueFn)(uint64_t files, void *buf, const void *name);
typedef void (*FilesStartFn)(uint64_t files);

static uint8_t g_sendArena[ARENA_MAX];
static uint32_t g_sendArenaLen;

/* what this match's players are given, read as the level loads */
static void ArenaReadPlayers(void) {
    g_sendArenaLen = 0;
    FILE *f = fopen("bf2042_arena.txt", "r");
    if (!f) { PLog("arena: no Arena file to send players"); return; }
    g_sendArenaLen = ArenaReadHex(f, g_sendArena, sizeof g_sendArena);
    fclose(f);
}

/* asks the system, since a new connection is outside the cache */
static int ArenaMapped(uint64_t at, size_t len) {
    MEMORY_BASIC_INFORMATION mbi;
    if (at < 0x10000 ||
        VirtualQuery((void *)at, &mbi, sizeof mbi) != sizeof mbi) return 0;
    uint64_t end = (uint64_t)mbi.BaseAddress + mbi.RegionSize;
    return mbi.State == MEM_COMMIT && at + len <= end &&
           !(mbi.Protect & (PAGE_NOACCESS | PAGE_GUARD));
}

static void ArenaSend(uint64_t conn) {
    /* the engine's inline string: 15 characters fill it, and the
       spare length after them is the terminator */
    static const struct { char text[16]; uint64_t heap; } name =
        {"GameArenaStream", 0};
    __attribute__((aligned(16))) uint8_t buf[0x200];
    uint64_t files = conn + CONN_FILES;
    if (!g_sendArenaLen) { PLog("arena: nothing to send"); return; }
    if (!ArenaMapped(files, 8) ||
        *(uint64_t *)files != ImgAddr(RVA_FILES_VT)) {
        PLog("arena: connection %p has no file sender", (void *)conn);
        return;
    }
    memset(buf, 0, sizeof buf);
    ((BufferNewFn)ImgAddr(RVA_BUFFER_NEW))(buf, g_sendArena, g_sendArenaLen,
                                           "MemoryInBuffer");
    ((FilesQueueFn)ImgAddr(RVA_FILES_QUEUE))(files, buf, &name);
    ((FilesStartFn)ImgAddr(RVA_FILES_START))(files);
    ((BufferEndFn)ImgAddr(RVA_BUFFER_END))(buf);
    PLog("arena: sent %u bytes to the player on %p", g_sendArenaLen,
         (void *)conn);
}

static void ArenaAnnounce(void *self, uint64_t msg) {
    ((AnnounceFn)ImgAddr(RVA_ANNOUNCE))(self, msg);
    if (*(uint32_t *)(msg + MSG_ID) != MSG_PLAYER_JOINING) return;
    uint64_t conn = *(uint64_t *)(msg + MSG_CONNECTION);
    if (conn) ArenaSend(conn);
}

/* as for a joining player, for one who is in already: the game asks
   for the stream again and is sent what the next level plays by */
static void ArenaSendAgain(uint64_t conn) {
    /* all the handler reads of itself is the stream's name */
    static struct { uint64_t table; char name[16]; uint64_t heap; } self =
        {0, "GameArenaStream", 0};
    uint64_t msg[(MSG_CONNECTION + 8) / 8] = {0};
    memcpy((uint8_t *)msg + MSG_ID, &(uint32_t){MSG_PLAYER_JOINING}, 4);
    msg[MSG_CONNECTION / 8] = conn;
    ArenaAnnounce(&self, (uint64_t)msg);
}

/* on the server copy, before anyone joins */
static void ArenaInstallSender(void) {
    uint64_t *slot = (uint64_t *)ImgAddr(RVA_ANNOUNCE_SLOT);
    if (!ArenaMapped((uint64_t)slot, 8) || *slot != ImgAddr(RVA_ANNOUNCE)) {
        PLog("arena: unexpected announce handler, players get no Arena");
        return;
    }
    DWORD old;
    if (!VirtualProtect(slot, 8, PAGE_READWRITE, &old)) return;
    *slot = (uint64_t)(void *)&ArenaAnnounce;
    VirtualProtect(slot, 8, old, &old);
    PLog("arena: the server sends the Arena as players join");
}

/* set when an admin's level change has picked the Arena, so the
   files the backend wrote for the last match are left alone */
static int g_arenaChosen;

/* asks the backend, which keeps the Arenas. without a name it is for
   the experience this match plays */
static int ArenaFetch(const char *name, int spare, uint8_t *out,
                      uint32_t max);

/* For a level change with no match behind it. The same mode keeps
   its Arena, a new one gets its own: the PvEvP one, then the plain
   one, else defaults. 0 changes nothing, and `used` says why */
static int ArenaChoose(const char *mode, int same, const char *asked,
                       char *used, size_t max) {
    static uint8_t found[ARENA_MAX], fallback[ARENA_MAX];
    char name[64];
    int n = 0, spare = 0;
    if (asked[0]) {
        lstrcpynA(name, asked, sizeof name);
        n = ArenaFetch(name, 0, found, sizeof found);
        if (!n) {
            snprintf(used, max, "the backend has no Arena named %s", name);
            return 0;
        }
    } else if (same) {
        lstrcpynA(used, g_srvArenaLen ? "kept from this match" :
                  "none in this match, defaults kept", (int)max);
        g_arenaChosen = 1;
        return 1;
    } else {
        char plain[48];
        lstrcpynA(plain, mode, sizeof plain);
        size_t len = strlen(plain);
        while (len && isdigit((unsigned char)plain[len - 1])) plain[--len] = 0;
        CharLowerA(plain);
        snprintf(name, sizeof name, "%spvevp", plain);
        n = ArenaFetch(name, 0, found, sizeof found);
        if (!n) {
            lstrcpynA(name, plain, sizeof name);
            n = ArenaFetch(name, 0, found, sizeof found);
        }
        /* a joining player waits for one, whatever the server uses */
        if (!n) spare = ArenaFetch("breakthrough", 1, fallback,
                                   sizeof fallback);
    }
    if (n < 0 || spare < 0) {
        lstrcpynA(used, "the backend did not answer about Arenas",
                  (int)max);
        return 0;
    }
    lstrcpynA(used, n ? name : "none, so the game's defaults", (int)max);
    n = (int)ArenaTakeScript(found, (uint32_t)n);
    g_srvArenaLen = ArenaForServer(found, (uint32_t)n);
    memcpy(g_srvArena, found, (size_t)n);
    g_sendArenaLen = (uint32_t)(n ? n : spare);
    memcpy(g_sendArena, n ? found : fallback, g_sendArenaLen);
    g_arenaChosen = 1;
    return 1;
}

/* the match's experience again, as it is now. its script is for right
   away, its texts are sent with the next level */
static int ArenaReloadExperience(void) {
    static uint8_t found[ARENA_MAX];
    int n = ArenaFetch(NULL, 0, found, sizeof found);
    if (n <= 0) return 0;
    g_sendArenaLen = ArenaTakeScript(found, (uint32_t)n);
    ArenaKeepTexts(found, g_sendArenaLen);
    memcpy(g_sendArena, found, g_sendArenaLen);
    return g_scriptLen != 0;
}

/* before a load, from the loader thread: entities read their
   settings as the level brings them up */
static void ArenaServerPrepare(const char *level, const char *incl) {
    if (!g_arenaChosen) {
        ArenaReadPlayers();
        g_srvArenaLen = ArenaForServer(g_srvArena, ArenaTakeScript(
            g_srvArena, ArenaServerFile(level, incl)));
    }
    g_arenaChosen = 0;
    if (!g_srvArenaLen && !g_srvArenaOn) {
        PLog("arena: none for this mode, the server keeps its defaults");
        return;
    }
    RefreshRanges();
    g_srvArenaObj = ArenaFindObj();
    if (!g_srvArenaObj) {
        PLog("arena: no Arena object on the server, nothing applied");
        g_srvArenaLen = 0;
        return;
    }
    PLog("arena: server object %p, %u bytes for %s",
         (void *)g_srvArenaObj, g_srvArenaLen, incl);
    if (g_srvArenaLen) BotsRelease();
    for (int i = 0; i < 5; i++) {
        Resp rr;
        RInit(&rr);
        int ok = RunOnGameThread(&rr, ArenaServerJob, 3000);
        if (!ok) PLog("arena: %.*s", rr.len, rr.buf);
        RFree(&rr);
        if (ok) return;
        Sleep(200);
    }
    PLog("arena: the server never ran the job, nothing applied");
}

/* tell the server's own entities to read their settings again */
static void ArenaNotifyServer(void) {
    uint64_t bus = *(uint64_t *)ImgAddr(RVA_SERVER_BUS);
    if (!bus || !CanRead((void *)bus, 0x40)) {
        PLog("arena: no server bus to notify");
        return;
    }
    uint64_t heap = *(uint64_t *)ImgAddr(RVA_ARENA_CLIENT);
    uint64_t msg = ((MsgAlloc)ImgAddr(RVA_MSG_ALLOC))(MUTATOR_MSG_SIZE, heap);
    if (!msg) return;
    ((MutatorMsgCtor)ImgAddr(RVA_MUTATOR_MSG_CTOR))(msg);
    ((MsgPost)ImgAddr(RVA_MSG_POST))(bus + BUS_MANAGER, msg, 0.0f);
}

/* every frame of a load. the level reads its settings once as it
   comes up, so a wipe has to be undone before that rather than
   when the load is over */
static void ArenaServerGuard(void) {
    static ULONGLONG last;
    if (!g_srvArenaOn) return;
    uint32_t sum = 0;
    ULONGLONG now = GetTickCount64();
    int found = MutatorSurvey(g_srvIds, g_srvIdCount, &sum);
    if (found > 0 && sum == g_srvArenaSum) { last = 0; return; }
    if (last && now - last < 250) return;
    last = now;
    /* a registry being rebuilt is unreadable or empty for a while,
       and its new memory is outside the cached ranges */
    if (found <= 0) { RefreshRanges(); return; }
    PLog("arena: wiped during the load, applying again");
    ArenaServerJob();
    ArenaNotifyServer();
}

/* on the game thread, once the level is up: whether what was
   applied is still there, as a last resort */
static void ArenaServerVerify(const char *when) {
    if (!g_srvArenaOn) return;
    uint32_t sum = 0;
    int found = MutatorSurvey(g_srvIds, g_srvIdCount, &sum);
    if (found < 0) {
        PLog("arena: %s, server settings unreadable, left alone", when);
        return;
    }
    if (sum == g_srvArenaSum) {
        PLog("arena: %s, server kept its %d settings", when, found);
        return;
    }
    PLog("arena: %s, server settings changed, applying again", when);
    ArenaServerJob();
    if (g_srvArenaOn) ArenaNotifyServer();
}

/* ---- an admin's level change, followed frame by frame ---- */

enum { SWAP_NONE, SWAP_POSTED, SWAP_LOADING };
static volatile int g_swapState;
static DWORD g_swapSince;
static char g_swapLevel[256];
#define SWAP_START_MS 30000
#define SWAP_LOAD_MS  300000

static void SwapBegin(const char *level) {
    lstrcpynA(g_swapLevel, level, sizeof g_swapLevel);
    g_swapSince = GetTickCount();
    g_swapState = SWAP_POSTED;
}

/* The old map still reads as loaded when the change is posted, so
   the load has to be seen starting before it can be called done */
static void SwapStep(int busy, const char *running) {
    DWORD took = GetTickCount() - g_swapSince;
    if (g_swapState == SWAP_NONE) return;
    ArenaServerGuard();
    if (g_swapState == SWAP_POSTED) {
        if (busy) {
            g_swapState = SWAP_LOADING;
        } else if (took > SWAP_START_MS) {
            PLog("level change: %s never started loading", g_swapLevel);
            g_swapState = SWAP_NONE;
        }
        return;
    }
    if (busy || _stricmp(running, g_swapLevel) != 0) {
        if (took < SWAP_LOAD_MS) return;
        PLog("level change: %s did not finish loading", g_swapLevel);
        g_swapState = SWAP_NONE;
        return;
    }
    g_swapState = SWAP_NONE;
    PLog("level change: %s loaded in %lu ms", g_swapLevel,
         (unsigned long)took);
    ArenaServerVerify("level changed");
}
