#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

#define RVA_CLIENT_PTR 0x5f3e4d8
#define CLIENT_STATE 0xdc
#define CLIENT_CREATOR 0xe8
#define RVA_CONNECT_CALL 0x259ab74
#define RVA_IDLE_BAIL 0x259e5e2
#define LOADER_DONE 7

static uint64_t ImgAddr(uint64_t rva) { return UINT64_C(0x140000000) + rva; }
static uint8_t client_slot[8], client[0x100], creator[0x110], server[0xf0];
static uint8_t engine[0x3980], connect_code[5], idle_code[6], ack_code[29];
typedef struct { uint64_t base; uint8_t *bytes; size_t size; int readable; } Region;
static Region regions[] = {
    {UINT64_C(0x145f3e4d8), client_slot, sizeof client_slot, 1},
    {0x10000, client, sizeof client, 1},
    {0x20000, creator, sizeof creator, 1},
    {0x30000, server, sizeof server, 1},
    {0x40000, engine, sizeof engine, 1},
    {UINT64_C(0x14259ab74), connect_code, sizeof connect_code, 1},
    {UINT64_C(0x14259e5e2), idle_code, sizeof idle_code, 1},
    {UINT64_C(0x142571cb0), ack_code, sizeof ack_code, 1},
};
static int reads, calls;
static uint64_t called_server;

static int DsReadNative(uint64_t address, void *out, size_t size) {
    reads++;
    for (size_t i = 0; i < sizeof regions / sizeof regions[0]; i++) {
        Region *r = &regions[i];
        if (r->readable && address >= r->base && address - r->base <= r->size &&
            size <= r->size - (size_t)(address - r->base)) {
            memcpy(out, r->bytes + (size_t)(address - r->base), size);
            return 1;
        }
    }
    return 0;
}

#include "../runtime/blaze_headless.inc"

static void put64(uint8_t *p, size_t offset, uint64_t value) {
    memcpy(p + offset, &value, sizeof value);
}
static void put32(uint8_t *p, size_t offset, uint32_t value) {
    memcpy(p + offset, &value, sizeof value);
}
static void acknowledge(uint64_t manager) {
    calls++;
    called_server = manager;
    assert(manager == 0x30000);
    server[0xe4] = server[0xe5] = 1;
}
static void reset(void) {
    for (size_t i = 0; i < sizeof regions / sizeof regions[0]; i++) {
        memset(regions[i].bytes, 0, regions[i].size);
        regions[i].readable = 1;
    }
    put64(client_slot, 0, 0x10000);
    put32(client, CLIENT_STATE, 5);
    put64(client, CLIENT_CREATOR, 0x20000);
    put64(creator, 0x100, 0x30000);
    put64(server, 0x70, 0x50000);
    put64(server, 0xc0, 0x40000);
    server[0xc9] = server[0xe1] = server[0xe2] = 1;
    put32(engine, 0x3978, 7);
    memset(connect_code, 0x90, sizeof connect_code);
    const uint8_t idle[] = {0xe9, 0xf9, 0, 0, 0, 0x90};
    memcpy(idle_code, idle, sizeof idle);
    /* Exact verified native entry 142571920, including its return. */
    const uint8_t ack[] = {
        0x48, 0x8b, 0x81, 0xe8, 0, 0, 0, 0x48, 0x85, 0xc0, 0x74, 0x07,
        0xc6, 0x80, 0x52, 0x01, 0, 0, 0x01, 0x66, 0xc7, 0x81, 0xe4,
        0, 0, 0, 0x01, 0x01, 0xc3,
    };
    memcpy(ack_code, ack, sizeof ack);
    reads = calls = 0;
    called_server = 0;
}
static void blocked(void) {
    uint8_t before[sizeof server];
    memcpy(before, server, sizeof before);
    assert(DsHeadlessShutdownAck(1, acknowledge) == 0);
    assert(calls == 0 && called_server == 0);
    assert(memcmp(before, server, sizeof before) == 0);
}
static void ready(void) {
    uint8_t expected[sizeof server];
    memcpy(expected, server, sizeof expected);
    expected[0xe4] = expected[0xe5] = 1;
    assert(DsHeadlessShutdownAck(1, acknowledge) == 0x30000);
    assert(calls == 1 && called_server == 0x30000);
    /* Native shutdown flags, current level and engine remain untouched. */
    assert(memcmp(expected, server, sizeof expected) == 0);
    assert(DsHeadlessShutdownAck(1, acknowledge) == 0 && calls == 1);
}

int main(void) {
    reset();
    assert(DsHeadlessShutdownAck(0, acknowledge) == 0);
    assert(reads == 0 && calls == 0);
    assert(DsHeadlessShutdownAck(1, NULL) == 0);
    assert(reads == 0 && calls == 0);
    ready();
    reset(); server[0xe4] = 1; ready();
    reset(); server[0xe5] = 1; ready();
    reset(); server[0xe4] = server[0xe5] = 1; blocked();
    reset(); server[0xc9] = 0; blocked();
    reset(); server[0xe2] = 0; blocked();
    for (uint32_t state = 0; state < 18; state++) {
        if (state == 5) continue;
        reset(); put32(client, CLIENT_STATE, state); blocked();
    }
    for (uint32_t state = 0; state < 10; state++) {
        if (state == 7) continue;
        reset(); put32(engine, 0x3978, state); blocked();
    }
    reset(); put64(server, 0xe8, 0x50000); blocked();
    reset(); put64(server, 0x70, 0); blocked();
    struct Pointer { uint8_t *base; size_t offset; } pointers[] = {
        {client_slot, 0}, {client, CLIENT_CREATOR}, {creator, 0x100}, {server, 0xc0},
    };
    const uint64_t bad[] = {0, 1, UINT64_MAX, UINT64_MAX - 0x80};
    for (size_t i = 0; i < sizeof pointers / sizeof pointers[0]; i++) {
        for (size_t j = 0; j < sizeof bad / sizeof bad[0]; j++) {
            reset(); put64(pointers[i].base, pointers[i].offset, bad[j]); blocked();
        }
    }
    for (size_t i = 0; i < sizeof regions / sizeof regions[0]; i++) {
        reset(); regions[i].readable = 0; blocked();
        regions[i].readable = 1; ready(); /* transient reads are retryable */
    }
    for (size_t region = 5; region < 8; region++) {
        for (size_t byte = 0; byte < regions[region].size; byte++) {
            reset(); regions[region].bytes[byte] ^= 1; blocked();
        }
    }
    puts("Headless shutdown checks passed: opt-in, transition/readiness gates, safe reads, exact code verification, native callback and idempotence");
    return 0;
}
