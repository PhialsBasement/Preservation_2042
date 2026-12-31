/* ---- the method table ----
   one row per stub slot a provider calls. the send is the same
   for every row; the request type, its fill, the response
   descriptor and the value handed back to the module differ */
#define RPC_MAX_PLAYERS 128
#define RPC_MAX_CATS    4
typedef struct RpcStat {
    char name[40];
    uint64_t value;
} RpcStat;
/* one player's stats in a round's report, one category of them */
typedef struct RpcStatSet {
    uint8_t player[0x18];
    char category[48];
    int first, count;
} RpcStatSet;
/* one quest the module reports: its group and key, the criterion
   values it changed, the quest level value and a completion */
#define RPC_MAX_CRIT   8
typedef struct RpcQuestCrit {
    char key[64];
    int32_t value;
} RpcQuestCrit;
typedef struct RpcQuest {
    char category[48];
    char key[64];
    int ncrit, progress, completed;
    RpcQuestCrit crit[RPC_MAX_CRIT];
} RpcQuest;
typedef struct RpcArgs {
    int nplayers, ncats;
    uint8_t players[RPC_MAX_PLAYERS][0x18];
    char cats[RPC_MAX_CATS][48];
    /* the writes: one player's experience, everybody's stats and
       one player's quests. the last two are as long as the
       match made them, so they grow */
    int hasXp, rankType;
    uint64_t xp;
    int nsets, setRoom, nstats, statRoom, nquests, questRoom;
    RpcStatSet *sets;
    RpcStat *stats;
    RpcQuest *quests;
    /* the inventory view a loadout load names */
    int view;
} RpcArgs;

/* the next empty row, or NULL when memory runs out */
static void *RpcRowAdd(void **rows, int *used, int *room, size_t size) {
    if (*used == *room) {
        int more = *room ? *room * 2 : 32;
        void *grown = realloc(*rows, (size_t)more * size);
        if (!grown) return NULL;
        *rows = grown;
        *room = more;
    }
    uint8_t *row = (uint8_t *)*rows + (size_t)(*used)++ * size;
    memset(row, 0, size);
    return row;
}
static RpcQuest *RpcQuestAdd(RpcArgs *a) {
    return RpcRowAdd((void **)&a->quests, &a->nquests, &a->questRoom,
                     sizeof *a->quests);
}
static RpcStat *RpcStatAdd(RpcArgs *a) {
    return RpcRowAdd((void **)&a->stats, &a->nstats, &a->statRoom,
                     sizeof *a->stats);
}
static RpcStatSet *RpcStatSetAdd(RpcArgs *a) {
    return RpcRowAdd((void **)&a->sets, &a->nsets, &a->setRoom,
                     sizeof *a->sets);
}

static void RpcArgsFree(RpcArgs *a) {
    free(a->sets);
    free(a->stats);
    free(a->quests);
    memset(a, 0, sizeof *a);
}

typedef struct RpcMethod RpcMethod;
typedef int (*RpcFillFn)(char *req, const RpcArgs *args);
typedef void (*RpcDeliverFn)(uint64_t promObj, uint64_t *resp,
                             uint64_t *err);
typedef void (*RpcCaptureFn)(RpcArgs *out, const void *a3, const void *a4);
struct RpcMethod {
    const char *name, *url;
    int slot, catsFromSecond;
    uint32_t reqCtor, reqSize, desc, wrapInv;
    RpcFillFn fill;
    RpcDeliverFn deliver;
    /* nonzero: the body is authored by hand into the tail of an
       EA built object, see RawInit */
    int raw;
    /* reads the provider's arguments when they are not the
       {players, categories} pair the reads pass */
    RpcCaptureFn capture;
};

typedef struct RpcPending {
    const RpcMethod *method;
    RpcArgs args;
    uint64_t prom[2];
} RpcPending;

static const RpcMethod *RpcMethodForSlot(int slot);
static const RpcMethod *RpcMethodByName(const char *name);
static void RawInit(void *msg, uint32_t room);
/* bytes for the body: the most each row can take, and a base */
static uint32_t RawRoom(const RpcArgs *a) {
    return 0x2000 + (uint32_t)a->nquests * 0x400 +
           (uint32_t)a->nsets * 0x100 + (uint32_t)a->nstats * 0x50;
}
static int RpcSend(uint64_t svc, const RpcMethod *m, const RpcArgs *args,
                   const uint64_t *prom);
static void RpcAbandonPromise(uint64_t *prom);
static uint64_t RpcFindService(void);
static int g_rpcOn;
static uint64_t g_rpcService;
/* the provider calls our stub from inside the module manager,
   holding its locks. initialize reaches into the hub allocator
   from there and never returns, so sends queue for the game
   thread, which is where EA's own stubs run them. a player
   sends six on joining, and a full server can do that at once */
#define RPC_QUEUE 1024
static RpcPending g_rpcQueue[RPC_QUEUE];
static volatile LONG g_rpcQHead, g_rpcQTail;
static int RpcOpenFuture(void *out, const RpcMethod *m, uint64_t *prom);
static void RpcDrainPending(void);
static void *FgDoneSlot(void *out, int slot);

/* an EASTL string: sso bytes with the spare count at +0xf, or
   on the heap with the pointer at +0 and the length at +8 */
static void RpcReadString(const uint8_t *s, char *out, size_t cap) {
    out[0] = 0;
    if (!CanReadNow(s, 0x10)) return;
    const char *src;
    size_t len;
    if ((int8_t)s[0xf] < 0) {
        src = *(const char *const *)s;
        len = *(const uint32_t *)(s + 8);
        if (!src || !CanReadNow(src, len)) return;
    } else {
        src = (const char *)s;
        len = 15 - s[0xf];
    }
    if (len >= cap) len = cap - 1;
    memcpy(out, src, len);
    out[len] = 0;
}

/* the provider hands players as {persona, nucleus, namespace}
   0x18 each, and a second vector that is strings for stats */
static void RpcCaptureArgs(RpcArgs *out, const RpcMethod *m,
                           const void *players, const void *second) {
    if (players && CanReadNow(players, 0x20)) {
        const uint64_t *v = (const uint64_t *)players;
        uint64_t n = (v[1] > v[0]) ? (v[1] - v[0]) / 0x18 : 0;
        if (n > RPC_MAX_PLAYERS) n = RPC_MAX_PLAYERS;
        if (n && CanReadNow((void *)v[0], n * 0x18)) {
            memcpy(out->players, (const void *)v[0], n * 0x18);
            out->nplayers = (int)n;
        }
    }
    if (m->catsFromSecond && second && CanReadNow(second, 0x20)) {
        const uint64_t *v = (const uint64_t *)second;
        uint64_t n = (v[1] > v[0]) ? (v[1] - v[0]) / 0x18 : 0;
        if (n > RPC_MAX_CATS) n = RPC_MAX_CATS;
        for (uint64_t i = 0; i < n; i++)
            RpcReadString((const uint8_t *)v[0] + i * 0x18, out->cats[i],
                          sizeof out->cats[i]);
        out->ncats = (int)n;
    }
}

/* the stub side of a table row: a promise backed future for
   the provider now, the request queued for the game thread */
static void *RpcStubCall(const RpcMethod *m, void *out, void *a3,
                         void *a4) {
    LONG head = g_rpcQHead, tail = g_rpcQTail;
    if (tail - head >= RPC_QUEUE) {
        PLog("rpc: %s queue full, answering empty", m->name);
        return FgDoneSlot(out, m->slot);
    }
    RpcPending *p = &g_rpcQueue[tail % RPC_QUEUE];
    memset(p, 0, sizeof *p);
    p->method = m;
    if (m->capture) m->capture(&p->args, a3, a4);
    else RpcCaptureArgs(&p->args, m, a3, a4);
    if (p->args.nplayers == 0) {
        PLog("rpc: %s players vector unreadable, answering empty",
             m->name);
        RpcArgsFree(&p->args);
        return FgDoneSlot(out, m->slot);
    }
    if (!RpcOpenFuture(out, m, p->prom)) {
        RpcArgsFree(&p->args);
        PLog("rpc: %s could not open a future, answering empty",
             m->name);
        return FgDoneSlot(out, m->slot);
    }
    MemoryBarrier();
    InterlockedExchange(&g_rpcQTail, tail + 1);
    PLog("rpc: %s queued for the game thread, %d player(s), %d "
         "category(s)", m->name, p->args.nplayers, p->args.ncats);
    return out;
}

static void *FgDoneSlot(void *out, int slot) {
    if (out && CanRead(out, 0x20)) {
        uint64_t *f = (uint64_t *)out;
        f[0] = 0;
        f[1] = (uint64_t)(slot + 1);
        f[2] = (uint64_t)&FgManager;
        f[3] = (uint64_t)&FgInvoker;
    }
    return out;
}

/* dump what an argument points at, so the request the
   provider built can be read rather than guessed */
static void FgPeek(const char *tag, void *p) {
    if (!p || !CanRead(p, 0x40)) {
        PLog("gw   %s %p unreadable", tag, p);
        return;
    }
    const uint64_t *q = (const uint64_t *)p;
    PLog("gw   %s %p: %016llx %016llx %016llx %016llx", tag, p,
         (unsigned long long)q[0], (unsigned long long)q[1],
         (unsigned long long)q[2], (unsigned long long)q[3]);
    PLog("gw   %s      %016llx %016llx %016llx %016llx", tag,
         (unsigned long long)q[4], (unsigned long long)q[5],
         (unsigned long long)q[6], (unsigned long long)q[7]);
}

/* the write slots fire on every kill and scoring action, so
   the payload goes to the capture ring rather than the log.
   the log flushes every line and would stall the game, and a
   payload missed here cannot be recovered afterwards because
   the heap is reused within the same round */
#define CAP_DIR_STUB 50
#define FG_RAW       0x100

/* the request is a heap block allocated this frame, so the
   cached range list has usually never seen it. refresh once
   and retry rather than drop the payload */
static int FgCap(int slot, int which, const void *p, uint32_t len) {
    if (!p || !len) return 0;
    if (!CanRead(p, len)) {
        RefreshRanges();
        if (!CanRead(p, len)) {
            PLog("gw   slot %d arg %d %p unreadable, LOST", slot,
                 which, p);
            return 0;
        }
    }
    CapPush(CAP_DIR_STUB, (uint32_t)(slot * 8 + which),
            (const uint8_t *)p, len, (uint64_t)(uintptr_t)p);
    return 1;
}

/* the request arrives as an EASTL vector, {begin, end, cap,
   allocator}. reading it after the fact is useless because the
   heap is reused, so take the elements here, whole */
static void FgPeekVec(int slot, int which, const char *tag, void *p) {
    if (!p || !CanRead(p, 0x20)) return;
    const uint64_t *v = (const uint64_t *)p;
    uint64_t beg = v[0], end = v[1];
    if (!beg || end <= beg) return;
    uint64_t n = end - beg;
    if (n > 0x4000) n = 0x4000;
    int ok = FgCap(slot, which + 4, (const void *)beg, (uint32_t)n);
    PLog("gw   %s vector %llu bytes at %p, %s", tag,
         (unsigned long long)(end - beg), (void *)beg,
         ok ? "captured" : "LOST");
}
