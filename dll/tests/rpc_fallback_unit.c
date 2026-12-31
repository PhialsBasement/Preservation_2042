/* Isolated production queue/future code: no game, network, or game allocator. */
#include <windows.h>
#include <assert.h>
#include <stdint.h>
#include <stdlib.h>
#include <stdio.h>
#include <string.h>

static uint64_t empty_buckets[2] = {0, UINT64_MAX};
static int allocated_words, callback_count, expected_slot, future_ok;
static void PLog(const char *format, ...) { (void)format; }
static int CanRead(const void *p, size_t n) { (void)n; return p != NULL; }
static void RefreshRanges(void) {}
static uint64_t ImgAddr(uint64_t rva) {
    assert(rva == 0x56df3a0);
    return (uint64_t)(uintptr_t)empty_buckets;
}
static void CapPush(uint32_t a, uint32_t b, const uint8_t *p, uint32_t n, uint64_t at) {
    (void)a; (void)b; (void)p; (void)n; (void)at;
}

/* These unity fragments also declare unrelated gateway hooks and diagnostics. */
/* Keep these disabled through EOF: GCC reports undefined, unused unity
 * declarations only after the final source line. */
#pragma GCC diagnostic ignored "-Wunused-function"
#pragma GCC diagnostic ignored "-Wunused-variable"
#include "../runtime/gateway.inc"
#include "../runtime/rpc_queue.inc"

static uint64_t *RpcResultAlloc(int words) {
    allocated_words = words;
    uint64_t *value = calloc((size_t)words, sizeof *value);
    assert(value);
    return value;
}
static void __attribute__((ms_abi)) RpcVecOps(int op, uint64_t *dst, uint64_t *src) {
    if (op != 1 && dst && src) memcpy(dst, src, 0x20);
}
static int RpcOpenFuture(void *out, const RpcMethod *m, uint64_t *prom) {
    (void)m; (void)prom;
    if (future_ok) memset(out, 0x5a, 0x20);
    return future_ok;
}
static void capture_player(RpcArgs *out, const void *a3, const void *a4) {
    (void)a4;
    out->nplayers = a3 != NULL;
}

static void empty_map_contract(const uint64_t *map) {
    assert(map[1] == (uint64_t)(uintptr_t)empty_buckets);
    assert(((const uint32_t *)map)[4] == 1);
    assert(((const uint32_t *)map)[5] == 0);
    assert(((const float *)map)[6] == 1.0f && ((const float *)map)[7] == 2.0f);
    assert(map[4] == 0 && map[5] == 0);
    /* Exact native iteration shape at141b6e34a: buckets must be nonnull,
     * first nonzero bucket must equal the end sentinel for an empty map. */
    const uint64_t *bucket = (const uint64_t *)(uintptr_t)map[1];
    uint64_t first = *bucket;
    if (!first) first = *++bucket;
    assert(first == ((const uint64_t *)(uintptr_t)map[1])[1]);
}
static void __attribute__((ms_abi)) consume(void *result, void *context) {
    (void)context;
    uint64_t *r = result;
    assert(r[0] == 0);
    if (expected_slot == FG_SLOT_QUEST_DEFS) {
        assert(allocated_words == 12);
        empty_map_contract(r + 1);
        assert(r[11] == (uint64_t)(uintptr_t)&RpcOps50);
    } else if (expected_slot == FG_SLOT_QUEST_PROG) {
        assert(allocated_words == 19);
        empty_map_contract(r + 6);
        empty_map_contract(r + 12);
        assert(r[18] == (uint64_t)(uintptr_t)&RpcOps88);
    } else if (expected_slot == FG_SLOT_CARD_LOADOUT) {
        assert(allocated_words == 8 && r[1] == 1);
        assert(r[6] == (uint64_t)(uintptr_t)&RpcVecOps);
        assert(r[7] == (uint64_t)(uintptr_t)&RpcOps30);
    } else if (expected_slot == FG_SLOT_WALLETS) {
        assert(allocated_words == 8);
        assert(r[7] == (uint64_t)(uintptr_t)&RpcOps30);
    } else {
        assert(allocated_words == 6);
        assert(r[5] == (uint64_t)(uintptr_t)&RpcVecOps);
    }
    callback_count++;
    free(result);
}

int main(void) {
    const int slots[] = {18, 19, 13, 15, 12};
    int cases = 0;
    for (size_t i = 0; i < sizeof slots / sizeof slots[0]; i++) {
        RpcMethod method = {.name = "test", .slot = slots[i], .capture = capture_player};
        expected_slot = slots[i];
        for (int failure = 0; failure < 3; failure++) {
            uint64_t future[4] = {0}, copied[4] = {0}, moved[4] = {0};
            uint64_t callback[4] = {0, 0, 0, (uint64_t)(uintptr_t)&consume};
            g_rpcQHead = 0;
            g_rpcQTail = failure == 0 ? RPC_QUEUE : 0;
            future_ok = 0;
            assert(RpcStubCall(&method, future, failure == 1 ? NULL : &method, NULL) == future);
            assert(g_rpcQTail == (failure == 0 ? RPC_QUEUE : 0));
            assert(future[1] == (uint64_t)(slots[i] + 1));
            assert(future[2] == (uint64_t)(uintptr_t)&FgManager);
            assert(future[3] == (uint64_t)(uintptr_t)&FgInvoker);
            FgManager(copied, future, 1);
            assert(copied[1] == future[1]);
            FgManager(moved, copied, 2);
            assert(moved[1] == future[1] && copied[0] == 0 && copied[1] == 0);
            ((FgCbFn)(uintptr_t)future[3])(callback, moved);
            assert(callback_count == ++cases);
        }
    }
    RpcMethod method = {.name = "queued", .slot = 18, .capture = capture_player};
    uint64_t future[4] = {0};
    g_rpcQHead = g_rpcQTail = 0;
    future_ok = 1;
    assert(RpcStubCall(&method, future, &method, NULL) == future);
    assert(g_rpcQTail == 1 && g_rpcQueue[0].method == &method);
    assert(future[0] == UINT64_C(0x5a5a5a5a5a5a5a5a));
    printf("RPC fallback checks passed: %d typed failure callbacks, copy/move slot preservation, native empty-map iteration and successful queueing\n", cases);
    return 0;
}
