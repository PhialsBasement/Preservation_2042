/* ---- the server persistence gateway ----
   the rank and stats providers want an RPC stub the retail
   client never shipped. this supplies one, plus the completed
   future its callers chain, and gates isOnline by return
   address so the other nine subsystems stay offline. */

#define RVA_FACADE_VT   0x47c9aa8
#define RVA_ISONLINE    0xb5b670
#define RVA_RET0        0x359060
#define GATE_RANK       0x199124e
#define GATE_STATS      0x1991701
#define FG_SLOTS        32

/* the stub object carries the allocator arena at +8, which is
   where EA's response conversion reads it from */
static uint64_t g_fgVt[FG_SLOTS], g_fgObj[2];
static uint64_t g_auxVt[16], g_auxObj[1];
static uint64_t g_fgCalls[FG_SLOTS], g_auxCalls[16];
static uint64_t g_fgSavedVt[3];
static uint64_t g_fgLastReq[FG_SLOTS];
static int g_fgArmed, g_fgOnlineHits, g_fgOfflineHits;

typedef void (__attribute__((ms_abi)) *FgCbFn)(void *, void *);
typedef char (__attribute__((ms_abi)) *FgOrigOnline)(void *);

/* results handed to a continuation must outlive the call: EA's
   functor posts a job that reads them later, so a stack array
   is read after it is gone. see RpcResultAlloc */
static uint64_t *RpcResultAlloc(int words);
static void __attribute__((ms_abi)) RpcVecOps(int op, uint64_t *dst,
                                               uint64_t *src);

/* the Future the providers chain: storage, manager, invoker */
static int64_t __attribute__((ms_abi))
FgManager(uint64_t *dst, uint64_t *src, int op) {
    if (op == 0 || dst == NULL || src == NULL) return 0;
    dst[0] = src[0];
    dst[1] = src[1];
    if (op == 2) { src[0] = 0; src[1] = 0; }
    return 0;
}

/* ---- placeholder replies shaped per slot ----
   a Result is {tag, T, ops right after T}. slots without a
   table row get an empty T of the size their continuation
   reads. the empty EASTL hash_map form is {pad, buckets =
   the game's own sentinel pair, count 1, size 0, 1.0f, 2.0f,
   next resize 0, allocator 0}, which FUN_14183D6B0 frees
   nothing for. copies are plain: nothing here is owned */
#define RVA_EMPTY_BUCKETS 0x56df3a0
#define FG_SLOT_QUEST_DEFS  18
#define FG_SLOT_QUEST_PROG  19

static void FgEmptyHashMap(uint64_t *m) {
    m[0] = 0;
    m[1] = (uint64_t)ImgAddr(RVA_EMPTY_BUCKETS);
    ((uint32_t *)m)[4] = 1;
    ((uint32_t *)m)[5] = 0;
    ((float *)m)[6] = 1.0f;
    ((float *)m)[7] = 2.0f;
    m[4] = 0;
    m[5] = 0;
}

static void __attribute__((ms_abi)) RpcOps50(int op, uint64_t *dst,
                                              uint64_t *src) {
    if (op == 1 || !dst || !src) return;
    memcpy(dst, src, 0x50);
}

static void __attribute__((ms_abi)) RpcOps88(int op, uint64_t *dst,
                                              uint64_t *src) {
    if (op == 1 || !dst || !src) return;
    memcpy(dst, src, 0x88);
}

static void __attribute__((ms_abi)) RpcOps30(int op, uint64_t *dst,
                                              uint64_t *src) {
    if (op == 1 || !dst || !src) return;
    memcpy(dst, src, 0x30);
}

/* player card loadouts (slot 13, asked at join once the network
   service is online). the value is an optional vector of 0x90
   records with its own ops: {flag, begin, end, cap, alloc, ops},
   read by FUN_141AF5FC0 (inner ops at word 6) and moved whole by
   FUN_1415F4490 (outer ops at word 7). empty: present, no records */
#define FG_SLOT_CARD_LOADOUT 13
#define FG_SLOT_INVENTORY    12
#define FG_SLOT_WALLETS      15
static uint64_t *FgCardLoadoutEmpty(void) {
    uint64_t *r = RpcResultAlloc(8);
    if (!r) return NULL;
    r[1] = 1;
    r[6] = (uint64_t)&RpcVecOps;
    r[7] = (uint64_t)&RpcOps30;
    return r;
}

/* quest definitions: T is {hash_map 0x30, vector 0x20} */
static uint64_t *FgQuestDefsEmpty(void) {
    uint64_t *r = RpcResultAlloc(12);
    if (!r) return NULL;
    FgEmptyHashMap(r + 1);
    r[11] = (uint64_t)&RpcOps50;
    return r;
}

/* player quests: T is {vector 0x20, flag, hash_map, hash_map} */
static uint64_t *FgQuestProgressEmpty(void) {
    uint64_t *r = RpcResultAlloc(19);
    if (!r) return NULL;
    FgEmptyHashMap(r + 6);
    FgEmptyHashMap(r + 12);
    r[18] = (uint64_t)&RpcOps88;
    return r;
}

/* the placeholder future keeps its slot in word 1, which EA
   only ever copies, so the invoker can shape the reply */
static void __attribute__((ms_abi)) FgInvoker(void *cb, void *self) {
    if (cb == NULL || !CanRead(cb, 0x20)) return;
    int slot = -1;
    if (self && CanRead(self, 0x10)) slot = (int)((uint64_t *)self)[1] - 1;
    uint64_t *result;
    if (slot == FG_SLOT_QUEST_DEFS) result = FgQuestDefsEmpty();
    else if (slot == FG_SLOT_QUEST_PROG) result = FgQuestProgressEmpty();
    else if (slot == FG_SLOT_CARD_LOADOUT) result = FgCardLoadoutEmpty();
    else if (slot == FG_SLOT_WALLETS) {
        /* wallets: tag 0 and a zeroed 0x30 struct copied out of +8 */
        result = RpcResultAlloc(8);
        if (result) result[7] = (uint64_t)&RpcOps30;
    } else {
        result = RpcResultAlloc(6);
        if (result) result[5] = (uint64_t)&RpcVecOps;
    }
    if (!result) return;
    PLog("gw: slot %d answered with an empty %s", slot,
         slot == FG_SLOT_QUEST_DEFS ? "quest definition set"
         : slot == FG_SLOT_QUEST_PROG ? "quest progress set"
         : slot == FG_SLOT_CARD_LOADOUT ? "card loadout set"
         : "vector");
    FgCbFn go = *(FgCbFn *)((char *)cb + 0x18);
    if (go) go(result, cb);
}

/* a block allocated this frame is absent from the cached
   range list, so a plain CanRead says no and the caller
   silently skips real work. refresh once before believing it */
static int CanReadNow(const void *p, size_t n) {
    if (CanRead(p, n)) return 1;
    RefreshRanges();
    return CanRead(p, n);
}
