#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

static uint64_t ImgAddr(uint64_t rva) { return UINT64_C(0x140000000) + rva; }
static int logs;
static void PLog(const char *format, ...) { (void)format; logs++; }
static int DsReadNative(uint64_t address, void *out, size_t size) {
    (void)address; (void)out; (void)size; return 0;
}
#include "../runtime/headless_rpc_service.inc"

static uint64_t service[5], hub[1], hub_ctrl[2], rank[4], rank_ctrl[2], net[1], net_ctrl[2];
static uint64_t methods[3], getter;
static uint8_t thunk_code[5], factory_code[11], ctor_code[34];
typedef struct { uint64_t base; void *data; size_t size; } Region;
static Region regions[16];
static size_t region_count;
static int gets, creates, fail_create, wrong_getter;
static uint64_t ptr(void *p) { return (uint64_t)(uintptr_t)p; }
static void add(uint64_t base, void *data, size_t size) {
    assert(region_count < sizeof regions / sizeof regions[0]);
    regions[region_count++] = (Region){base, data, size};
}
static int read_memory(uint64_t base, void *out, size_t size) {
    for (size_t i = 0; i < region_count; i++) {
        Region *r = &regions[i];
        if (base >= r->base && base - r->base <= r->size &&
            size <= r->size - (size_t)(base - r->base)) {
            memcpy(out, (uint8_t *)r->data + (size_t)(base - r->base), size);
            return 1;
        }
    }
    return 0;
}
static void *__attribute__((ms_abi)) get_hub(uint64_t self, uint64_t *out) {
    assert(self == ptr(service)); gets++;
    out[0] = service[3]; out[1] = service[4];
    hub_ctrl[1] += UINT64_C(0x100000001);
    if (wrong_getter) out[0]++;
    return out;
}
static void *__attribute__((ms_abi)) create(uint64_t *out, uint64_t *input, uint64_t *handler) {
    assert(gets == 1 && input[0] == ptr(hub) && input[1] == ptr(hub_ctrl));
    assert(!handler[0] && !handler[1]);
    assert(hub_ctrl[1] == UINT64_C(0x200000002));
    creates++;
    hub_ctrl[1] -= UINT64_C(0x100000001); /* consumes the fresh Hub reference */
    if (!fail_create) {
        rank[0] = ImgAddr(0x4f9a7d0); rank[1] = ptr(hub);
        rank[2] = ptr(net); rank[3] = ptr(net_ctrl);
        out[0] = ptr(rank); out[1] = ptr(rank_ctrl);
    }
    return out;
}
static const HeadlessRpcServiceOps ops = {read_memory, get_hub, create};
static uint64_t run(void) { return HeadlessRpcServiceWithOps(ptr(service), &ops); }
static void reset(void) {
    memset(g_headlessRankService, 0, sizeof g_headlessRankService);
    g_headlessRankOwner = g_headlessRankHub = 0;
    g_headlessRankAttempted = g_headlessRankLogged = 0;
    gets = creates = fail_create = wrong_getter = logs = 0;
    region_count = 0;
    void *blocks[] = {service,hub,hub_ctrl,rank,rank_ctrl,net,net_ctrl,methods};
    size_t sizes[] = {sizeof service,sizeof hub,sizeof hub_ctrl,sizeof rank,sizeof rank_ctrl,sizeof net,sizeof net_ctrl,sizeof methods};
    for (size_t i = 0; i < sizeof blocks / sizeof blocks[0]; i++) {
        memset(blocks[i], 0, sizes[i]); add(ptr(blocks[i]), blocks[i], sizes[i]);
    }
    service[0] = ImgAddr(0x48e6038); service[3] = ptr(hub); service[4] = ptr(hub_ctrl);
    hub[0] = ImgAddr(0x49ef910); net[0] = 1;
    hub_ctrl[0] = net_ctrl[0] = ptr(methods);
    rank_ctrl[0] = ImgAddr(0x49f6558);
    hub_ctrl[1] = net_ctrl[1] = rank_ctrl[1] = UINT64_C(0x100000001);
    methods[0] = 1; methods[1] = 2; methods[2] = 3;
    add(ImgAddr(0x49f6558), methods, sizeof methods);
    getter = ImgAddr(0xc71800); add(ImgAddr(0x48e6060), &getter, sizeof getter);
    const uint8_t t[] = {0xe9,0x1b,0xac,0x46,0x0e};
    const uint8_t f[] = {0x40,0x53,0x56,0x57,0x48,0x81,0xec,0x80,0,0,0};
    const uint8_t c[] = {0x48,0x89,0x5c,0x24,0x10,0x48,0x89,0x6c,0x24,0x18,0x56,0x57,0x41,0x54,0x41,0x56,0x41,0x57,0x48,0x83,0xec,0x50,0x33,0xff,0x48,0x8d,0x05,0x31,0x44,0x4e,0x01,0x48,0x89,0x01};
    memcpy(thunk_code,t,sizeof t); memcpy(factory_code,f,sizeof f); memcpy(ctor_code,c,sizeof c);
    add(ImgAddr(0x3ab8050),thunk_code,sizeof thunk_code);
    add(ImgAddr(0x11f22c70),factory_code,sizeof factory_code);
    add(ImgAddr(0x3ab6380),ctor_code,sizeof ctor_code);
}
static void blocked(void) {
    assert(!run()); assert(!gets && !creates);
    int before = logs; assert(!run()); assert(logs == before);
}
int main(void) {
    reset(); assert(run() == ptr(rank)); assert(gets == 1 && creates == 1);
    assert(hub_ctrl[1] == UINT64_C(0x100000001));
    assert(run() == ptr(rank)); assert(gets == 1 && creates == 1);
    reset(); service[0]++; blocked();
    reset(); service[3] = 0; blocked();
    reset(); hub[0]++; blocked();
    reset(); service[4] = 0; blocked();
    reset(); hub_ctrl[1] = 0; blocked();
    reset(); getter++; blocked();
    reset(); service[3] = UINT64_MAX; blocked();
    for (size_t n = 0; n < sizeof thunk_code + sizeof factory_code + sizeof ctor_code; n++) {
        reset();
        if (n < sizeof thunk_code) thunk_code[n] ^= 1;
        else if (n < sizeof thunk_code + sizeof factory_code) factory_code[n - sizeof thunk_code] ^= 1;
        else ctor_code[n - sizeof thunk_code - sizeof factory_code] ^= 1;
        blocked();
    }
    reset(); fail_create = 1; assert(!run()); fail_create = 0;
    assert(!run()); assert(gets == 1 && creates == 1);
    reset(); wrong_getter = 1; assert(!run()); assert(!creates);
    wrong_getter = 0; assert(!run()); assert(gets == 1);
    reset(); assert(run()); rank[2] = 0; assert(!run()); assert(creates == 1);
    reset(); assert(run()); rank[3] = 0; assert(!run()); assert(creates == 1);
    reset(); assert(run()); rank_ctrl[0]++; assert(!run()); assert(creates == 1);
    reset(); assert(!HeadlessRpcService(0)); assert(!gets && !creates);
    puts("Headless RPC service checks passed: native byte/graph gates, fresh shared ownership, factory construction, retained reuse and no failed retry");
    return 0;
}
