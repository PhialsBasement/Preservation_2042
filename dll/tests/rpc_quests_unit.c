/* A round's quest report, authored without the game. The body is
 * written to body.bin for the backend's own schema to read. */
#include <windows.h>
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define QUESTS 300
#define PLAYERS 64
#define STATS 250
#define ENTRY  0xa0
static uint64_t g_blank[8];
static void PLog(const char *format, ...) { (void)format; }
static int CanRead(const void *p, size_t n) { (void)n; return p != NULL; }
static void RefreshRanges(void) {}
static uint64_t ImgAddr(uint64_t rva) { (void)rva; return (uint64_t)g_blank; }
static void CapPush(uint32_t a, uint32_t b, const uint8_t *p, uint32_t n,
                    uint64_t at) {
    (void)a; (void)b; (void)p; (void)n; (void)at;
}

#pragma GCC diagnostic ignored "-Wunused-function"
#pragma GCC diagnostic ignored "-Wunused-variable"
#include "../runtime/gateway.inc"
#include "../runtime/rpc_queue.inc"

/* what the request rows name and this test leaves alone */
#define RVA_GRS_CTOR 0
#define GRS_SIZE     0
#define RVA_JOB_DESC 0
#define RVA_WRAP_INV 0
#define RVA_QDEF_DESC 0
#define RVA_QPROG_DESC 0
#define RVA_CARD_DESC 0
#define RVA_INV_DESC 0
#define RVA_INVNOTIF_DESC 0
#define RVA_INVNOTIF_CONV 0
typedef void (__attribute__((ms_abi)) *FnInv)(void *, void *);
typedef struct InvStream {
    struct InvStream *next;
    int inflight;
    uint64_t cb[3][4];
} InvStream;
static InvStream *g_invStreams;
static SRWLOCK g_invLock = SRWLOCK_INIT;
static uint8_t g_invLastKey[0x18];
static void *g_fgArg7;
static int g_abandoned;
static int RpcFillRankStatus(char *r, const RpcArgs *a) {
    (void)r; (void)a; return 0;
}
static int RpcFillGetStats(char *r, const RpcArgs *a) {
    (void)r; (void)a; return 0;
}
static void RpcDeliverShared(uint64_t p, uint64_t *r, uint64_t *e) {
    (void)p; (void)r; (void)e;
}
static uint64_t RpcFindService(void) { return 0; }
static void RpcAbandonPromise(uint64_t *p) { (void)p; g_abandoned++; }
static int RpcSend(uint64_t s, const RpcMethod *m, const RpcArgs *a,
                   const uint64_t *p) {
    (void)s; (void)m; (void)a; (void)p; return 0;
}
static int RpcOpenFuture(void *o, const RpcMethod *m, uint64_t *p) {
    (void)o; (void)m; (void)p; return 1;
}
static uint64_t *RpcResultAlloc(int words) { return calloc(words, 8); }
static void __attribute__((ms_abi)) RpcVecOps(int op, uint64_t *d,
                                              uint64_t *s) {
    (void)op; (void)d; (void)s;
}
#include "../runtime/rpc_requests.inc"

/* a string the engine kept on its heap */
static void Text(uint8_t *at, const char *text) {
    *(char **)at = strdup(text);
    *(uint32_t *)(at + 8) = (uint32_t)strlen(text);
    at[0xf] = 0x80;
}

static uint8_t *Request(const RpcArgs *args, uint32_t room, RpcFillFn fill) {
    uint8_t *req = calloc(1, RAW_REQ_SIZE + room);
    RawInit(req, room);
    assert(fill((char *)req, args));
    return req;
}

static void Save(const char *path, const uint8_t *req) {
    FILE *f = fopen(path, "wb");
    assert(f && fwrite(RawOf(req)->body, 1, RawOf(req)->len, f) ==
                    RawOf(req)->len);
    fclose(f);
}

/* a round's stats as the module keeps them: a record per player
 * with a tree of names, here a chain of right hand children */
static void Stats(void) {
    uint8_t *recs = calloc(PLAYERS, 0x60);
    char name[64];
    for (int p = 0; p < PLAYERS; p++) {
        uint8_t *rec = recs + p * 0x60, *last = NULL;
        *(uint64_t *)rec = 1000 + p;
        Text(rec + 0x18, "kingston_mp");
        *(uint32_t *)(rec + 0x50) = STATS;
        for (int i = 0; i < STATS; i++) {
            uint8_t *node = calloc(1, 0x40);
            snprintf(name, sizeof name, "kw_wp_some_long_gun_%03d", i);
            Text(node + 0x20, name);
            *(uint32_t *)(node + 0x38) = p * 1000 + i;
            *(uint64_t *)(node + 0x10) = (uint64_t)(last ? last : rec + 0x30);
            if (last) *(uint64_t *)last = (uint64_t)node;
            else *(uint64_t *)(rec + 0x38) = (uint64_t)node;
            last = node;
        }
    }
    uint64_t vec[4] = {(uint64_t)recs, (uint64_t)(recs + PLAYERS * 0x60)};
    uint64_t future[4];
    RpcStubCall(RpcMethodByName("reportCategoryStatsForCurrentRound"),
                future, vec, NULL);
    RpcArgs *args = &g_rpcQueue[g_rpcQHead].args;
    assert(args->nsets == PLAYERS && args->nstats == PLAYERS * STATS);
    uint8_t *req = Request(args, RawRoom(args), RpcFillStatReport);
    assert(RawOf(req)->lost == 0);
    Save("stats.bin", req);
    RpcDrainPending();
}

/* a full server joining in one tick: six sends each */
static void Crowd(void) {
    uint64_t player[3] = {1, 2, 1}, keys[4], future[4];
    keys[0] = (uint64_t)player;
    keys[1] = (uint64_t)(player + 3);
    const RpcMethod *m = RpcMethodByName("getRankStatus");
    LONG before = g_rpcQTail;
    for (int i = 0; i < 128 * 6; i++) {
        player[0] = i + 1;
        RpcStubCall(m, future, keys, NULL);
    }
    assert(g_rpcQTail - before == 128 * 6);
    g_abandoned = 0;
    RpcDrainPending();
    assert(g_abandoned == 128 * 6);
}

int main(void) {
    uint64_t player[3] = {1000000100001, 1000100000001, 1};
    uint8_t *rows = calloc(QUESTS, ENTRY);
    char name[64];
    for (int i = 0; i < QUESTS; i++) {
        uint8_t *row = rows + i * ENTRY, *crit = calloc(2, 0x20);
        Text(row + 0x20, "category1");
        snprintf(name, sizeof name, "hwprog_some_long_weapon_base%03d", i);
        Text(row + 0x38, name);
        for (int k = 0; k < 2; k++) {
            snprintf(name, sizeof name, "hwprog_some_long_weapon_%03d_c%d",
                     i, k);
            *(int32_t *)(crit + k * 0x20) = i * 10 + k;
            Text(crit + k * 0x20 + 8, name);
        }
        *(uint64_t *)(row + 0x58) = (uint64_t)crit;
        *(uint64_t *)(row + 0x60) = (uint64_t)(crit + 0x40);
    }
    uint64_t vec[4] = {(uint64_t)rows, (uint64_t)(rows + QUESTS * ENTRY)};

    const RpcMethod *m = RpcMethodByName("updateQuestsProgress");
    uint64_t future[4];
    RpcStubCall(m, future, player, vec);
    RpcArgs *args = &g_rpcQueue[0].args;
    assert(g_rpcQTail == 1 && args->nquests == QUESTS);

    uint8_t *req = Request(args, RawRoom(args), RpcFillQuestUpdate);
    assert(RawOf(req)->lost == 0 && RawOf(req)->len > 0x2000);
    Save("body.bin", req);

    /* too little room leaves whole rows out and says how many */
    req = Request(args, 0x1000, RpcFillQuestUpdate);
    assert(RawOf(req)->lost > 0 && RawOf(req)->len <= 0x1000);
    Save("short.bin", req);

    /* the queue gives the rows back once they are sent */
    RpcDrainPending();
    assert(g_rpcQHead == 1 && g_abandoned == 1 && !args->quests);
    Stats();
    Crowd();
    puts("round report checks passed");
    return 0;
}
