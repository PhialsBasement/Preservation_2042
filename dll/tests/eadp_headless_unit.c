#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

static uint64_t ImgAddr(uint64_t rva) { return UINT64_C(0x140000000) + rva; }
static uint64_t g_eadpSvc;
static int logs;
static void PLog(const char *format, ...) { (void)format; logs++; }
static int DsReadNative(uint64_t address, void *out, size_t size) {
    (void)address; (void)out; (void)size; return 0;
}
#include "../runtime/eadp_headless.inc"

static uint8_t owner[0xb0], gateway[0x40], service[0x48], provider[0x160];
static uint8_t hub[8], hub_control[16], persistence[8], persistence_control[16];
static uint8_t connection[8], connection_control[16], vector[32], allocator[8];
static uint64_t control_methods[3], hub_slot, gateway_slot;
typedef struct { uint64_t address; void *data; size_t size; } Region;
static Region regions[16];
static size_t region_count;
static int hub_calls, gateway_calls, environment_calls, fail_hub, fail_gateway;
static char order[4];

static uint64_t address(void *p) { return (uint64_t)(uintptr_t)p; }
static void put64(void *p, size_t offset, uint64_t value) {
    memcpy((uint8_t *)p + offset, &value, 8);
}
static uint64_t get64(void *p, size_t offset) {
    uint64_t value; memcpy(&value, (uint8_t *)p + offset, 8); return value;
}
static void region(uint64_t at, void *p, size_t size) {
    assert(region_count < sizeof regions / sizeof regions[0]);
    regions[region_count++] = (Region){at, p, size};
}
static int read_memory(uint64_t at, void *out, size_t size) {
    for (size_t i = 0; i < region_count; i++) {
        Region *r = &regions[i];
        if (at >= r->address && at - r->address <= r->size &&
            size <= r->size - (size_t)(at - r->address)) {
            memcpy(out, (uint8_t *)r->data + (size_t)(at - r->address), size);
            return 1;
        }
    }
    return 0;
}
static void shared_control(void *p, uint64_t vt) {
    const uint32_t counts[2] = {1, 1};
    put64(p, 0, vt); memcpy((uint8_t *)p + 8, counts, sizeof counts);
}
static void ready_hub(void) {
    put64(service, 0x18, address(hub));
    put64(service, 0x20, address(hub_control));
    put64(service, 0x38, address(persistence));
    put64(service, 0x40, address(persistence_control));
}
static void ready_gateway(void) {
    put64(vector, 0, address(connection));
    put64(vector, 8, address(connection_control));
    put64(provider, 0x140, address(vector));
    put64(provider, 0x148, address(vector) + 16);
    put64(provider, 0x150, address(vector) + sizeof vector);
}
static int __attribute__((ms_abi)) environment(void) {
    environment_calls++; order[0] = 'E'; return 3;
}
static void __attribute__((ms_abi)) initialize_hub(uint64_t self, int env,
        const EadpHeadlessView *id, const EadpHeadlessView *optional4,
        const EadpHeadlessView *optional5) {
    assert(self == address(service) && env == 3 && environment_calls == 1);
    assert(id->length == 6 && !strcmp(id->data, "client"));
    assert(!optional4->data && !optional4->length && !optional5->data && !optional5->length);
    assert(!get64(service, 0x18) && gateway_calls == 0);
    hub_calls++; order[1] = 'H'; if (!fail_hub) ready_hub();
}
static void __attribute__((ms_abi)) initialize_gateway(uint64_t self,
        const EadpHeadlessView *url, const EadpHeadlessView *tenancy,
        const EadpHeadlessOptions *options) {
    assert(self == address(gateway) && get64(service, 0x18) == address(hub));
    assert(url->length == 8 && !strcmp(url->data, "endpoint"));
    assert(tenancy->length == 6 && !strcmp(tenancy->data, "tenant"));
    assert(options->timeout_seconds == 90 && options->maximum_response_size == 0x80000 && options->connections == 1);
    gateway_calls++; order[2] = 'G'; if (!fail_gateway) ready_gateway();
}
static const EadpHeadlessOps ops = {read_memory, environment, initialize_hub, initialize_gateway};
static int initialize(void) {
    return EadpHeadlessInitializeWithOps(address(owner), "client", "endpoint", "tenant", 90, 0x80000, 1, &ops);
}
static void reset(void) {
    void *blocks[] = {owner,gateway,service,provider,hub,hub_control,persistence,persistence_control,connection,connection_control,vector,allocator};
    size_t sizes[] = {sizeof owner,sizeof gateway,sizeof service,sizeof provider,sizeof hub,sizeof hub_control,sizeof persistence,sizeof persistence_control,sizeof connection,sizeof connection_control,sizeof vector,sizeof allocator};
    region_count = 0;
    for (size_t i = 0; i < sizeof blocks / sizeof blocks[0]; i++) {
        memset(blocks[i], 0, sizes[i]); region(address(blocks[i]), blocks[i], sizes[i]);
    }
    memset(&g_eadpHeadlessAttempt, 0, sizeof g_eadpHeadlessAttempt);
    g_eadpHeadlessUntrackedLogged = 0; g_eadpSvc = 0;
    hub_calls = gateway_calls = environment_calls = fail_hub = fail_gateway = logs = 0;
    memset(order, 0, sizeof order);
    put64(owner, 0, ImgAddr(0x48ea7a0)); put64(owner, 0x98, address(gateway)); put64(owner, 0xa0, address(service));
    put64(gateway, 0, ImgAddr(0x48eda78)); put64(gateway, 0x30, address(service)); put64(gateway, 0x38, address(provider));
    put64(service, 0, ImgAddr(0x48e6038)); put64(service, 8, address(allocator));
    put64(provider, 0, ImgAddr(0x48ebcd8)); put64(provider, 0x10, address(service));
    put64(allocator, 0, 1); put64(hub, 0, ImgAddr(0x49ef910)); put64(connection, 0, 1);
    control_methods[0] = 1; control_methods[1] = 2; control_methods[2] = 3;
    shared_control(hub_control, address(control_methods));
    shared_control(connection_control, address(control_methods));
    shared_control(persistence_control, ImgAddr(0x48e51f0));
    region(address(control_methods), control_methods, sizeof control_methods);
    hub_slot = ImgAddr(0x1636730); gateway_slot = ImgAddr(0x1927740);
    region(ImgAddr(0x48e6040), &hub_slot, 8); region(ImgAddr(0x48eda80), &gateway_slot, 8);
}
static void blocked(void) {
    assert(!initialize()); assert(!hub_calls && !gateway_calls && !g_eadpSvc);
    int before = logs; assert(!initialize()); assert(logs == before);
}
int main(void) {
    reset(); assert(initialize()); assert(!strcmp(order, "EHG"));
    assert(g_eadpSvc == address(service)); assert(initialize());
    assert(hub_calls == 1 && gateway_calls == 1 && environment_calls == 1 && logs == 1);
    reset(); ready_hub(); assert(initialize()); assert(!hub_calls && gateway_calls == 1 && !environment_calls);
    reset(); ready_hub(); ready_gateway(); assert(initialize()); assert(!hub_calls && !gateway_calls);
    reset(); ready_gateway(); blocked();
    reset(); put64(service, 0x20, address(hub_control)); blocked();
    reset(); ready_hub(); put64(service, 0x40, 0); blocked();
    reset(); ready_hub(); put64(hub, 0, 1); blocked();
    reset(); ready_hub(); put64(hub_control, 8, 0); blocked();
    reset(); ready_hub(); ready_gateway(); put64(vector, 8, 0); blocked();
    reset(); ready_hub(); ready_gateway(); put64(provider, 0x148, address(vector) + 32); blocked();
    reset(); put64(provider, 0x148, 1); blocked();
    reset(); put64(provider, 0x10, address(owner)); blocked();
    reset(); put64(gateway, 0x30, address(owner)); blocked();
    reset(); hub_slot++; blocked();
    reset(); gateway_slot++; blocked();
    void *objects[] = {owner, gateway, service, provider};
    for (size_t i = 0; i < sizeof objects / sizeof objects[0]; i++) {
        reset(); put64(objects[i], 0, 1); blocked();
    }
    reset(); put64(owner, 0x98, UINT64_MAX); blocked();
    reset(); fail_hub = 1; assert(!initialize()); assert(hub_calls == 1 && !gateway_calls);
    fail_hub = 0; assert(!initialize()); assert(hub_calls == 1 && !gateway_calls);
    reset(); fail_gateway = 1; assert(!initialize()); assert(hub_calls == 1 && gateway_calls == 1);
    fail_gateway = 0; assert(!initialize()); assert(hub_calls == 1 && gateway_calls == 1);
    reset(); assert(initialize()); memset(provider + 0x140, 0, 24);
    assert(!initialize()); assert(gateway_calls == 1);
    reset(); assert(!EadpHeadlessInitialize(0, "", "", "", 0, 0, 0));
    assert(!hub_calls && !gateway_calls);
    puts("EADP headless checks passed: graph/slot validation, native order, ownership, reuse, partial failures and no retries");
    return 0;
}
