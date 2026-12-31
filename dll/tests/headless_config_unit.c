#include <assert.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define RVA_ONLINESVC_VT 0x48ea7a0
#define RVA_CFGMAP_COPY 0xb51780
static uint64_t ImgAddr(uint64_t rva) { return UINT64_C(0x140000000) + rva; }
static uint64_t owner_fields[2], allocator_word;
static uint8_t native_code[24];
static int readable_owner, readable_allocator, readable_code;
static int g_cfgHave, captures, reads, allocation_fail, temporary_allocs;
static uint64_t g_cfgPayload[8];
static uint64_t u64(const void *p, size_t off) {
    uint64_t v; memcpy(&v, (const char *)p + off, sizeof v); return v;
}
static uint32_t u32(const void *p, size_t off) {
    uint32_t v; memcpy(&v, (const char *)p + off, sizeof v); return v;
}
static void put64(void *p, size_t off, uint64_t v) {
    memcpy((char *)p + off, &v, sizeof v);
}
static int DsReadNative(uint64_t address, void *out, size_t size) {
    reads++;
    if (address == 0x10000 && size == sizeof owner_fields && readable_owner)
        memcpy(out, owner_fields, size);
    else if (address == 0x20000 && size == sizeof allocator_word && readable_allocator)
        memcpy(out, &allocator_word, size);
    else if (address == ImgAddr(RVA_CFGMAP_COPY) && size == sizeof native_code && readable_code)
        memcpy(out, native_code, size);
    else return 0;
    return 1;
}

/* Independent byte-offset model of the verified native deep copy. */
static char CfgCaptureInvoke(void *payload, void *entry) {
    assert(!entry && !g_cfgHave);
    captures++;
    assert(u32(payload, 0x10) == 1);
    assert(u64(payload, 0x28) == 0x20000);
    assert(((uint8_t *)payload)[0x30] == 1);
    const uint64_t *source_buckets = (void *)(uintptr_t)u64(payload, 8);
    assert(source_buckets[1] == UINT64_MAX);
    uint64_t *buckets = calloc(2, sizeof *buckets);
    assert(buckets);
    buckets[1] = UINT64_MAX;
    uint64_t *link = buckets;
    const uint8_t *src = (void *)(uintptr_t)source_buckets[0];
    uint32_t copied = 0;
    while (src) {
        uint8_t *dst = calloc(1, 0x38);
        assert(dst);
        for (size_t offset = 0; offset <= 0x18; offset += 0x18) {
            assert(src[offset + 0xf] & 0x80);
            assert(u64(src, offset + 0x10) == 0x20000);
            uint32_t len = u32(src, offset + 8);
            assert((u32(src, offset + 0xc) & 0x7fffffff) == len);
            const char *text = (void *)(uintptr_t)u64(src, offset);
            assert(strlen(text) == len);
            char *owned = malloc((size_t)len + 1);
            assert(owned);
            memcpy(owned, text, (size_t)len + 1);
            memcpy(dst + offset, src + offset, 0x18);
            put64(dst, offset, (uint64_t)(uintptr_t)owned);
        }
        *link = (uint64_t)(uintptr_t)dst;
        link = (uint64_t *)(void *)(dst + 0x30);
        src = (void *)(uintptr_t)u64(src, 0x30);
        copied++;
    }
    assert(copied == u32(payload, 0x14));
    memcpy(g_cfgPayload, payload, 0x38);
    put64(g_cfgPayload, 8, (uint64_t)(uintptr_t)buckets);
    g_cfgHave = 1;
    return 1;
}
static void *temporary_calloc(size_t count, size_t size) {
    if (allocation_fail) return NULL;
    void *p = calloc(count, size);
    if (p) temporary_allocs++;
    return p;
}
static void temporary_free(void *p) {
    if (p) temporary_allocs--;
    free(p);
}
#include "../runtime/headless_release_config.h"
#define calloc temporary_calloc
#define free temporary_free
#include "../runtime/headless_config.inc"
#undef calloc
#undef free

static const char *lookup(const char *key) {
    uint32_t hash = 0x811c9dc5;
    for (const unsigned char *p = (const unsigned char *)key; *p; p++)
        hash = hash * 0x1000193 ^ *p;
    uint64_t *buckets = (void *)(uintptr_t)u64(g_cfgPayload, 8);
    uint8_t *node = (void *)(uintptr_t)buckets[hash % u32(g_cfgPayload, 0x10)];
    while (node) {
        if (!strcmp(key, (void *)(uintptr_t)u64(node, 0)))
            return (void *)(uintptr_t)u64(node, 0x18);
        node = (void *)(uintptr_t)u64(node, 0x30);
    }
    return NULL;
}
static void dispose(void) {
    if (!g_cfgHave) return;
    uint64_t *buckets = (void *)(uintptr_t)u64(g_cfgPayload, 8);
    uint8_t *node = (void *)(uintptr_t)buckets[0];
    while (node) {
        uint8_t *next = (void *)(uintptr_t)u64(node, 0x30);
        free((void *)(uintptr_t)u64(node, 0));
        free((void *)(uintptr_t)u64(node, 0x18));
        free(node);
        node = next;
    }
    free(buckets);
    g_cfgHave = 0;
}
static void reset(void) {
    dispose();
    owner_fields[0] = ImgAddr(RVA_ONLINESVC_VT);
    owner_fields[1] = 0x20000;
    const uint8_t code[] = {
        0x40,0x55,0x56,0x41,0x54,0x41,0x55,0x48,0x83,0xec,0x38,0x8b,
        0x02,0x4c,0x8b,0xe2,0x89,0x01,0x48,0x8b,0xf1,0x8b,0x42,0x10,
    };
    memcpy(native_code, code, sizeof code);
    readable_owner = readable_allocator = readable_code = 1;
    captures = reads = allocation_fail = 0;
    assert(temporary_allocs == 0);
}
static void blocked(uint64_t owner) {
    assert(!HeadlessConfigSeed(owner));
    assert(!g_cfgHave && !captures && !temporary_allocs);
}
int main(void) {
    assert(offsetof(HeadlessConfigMap, buckets) == 8);
    assert(offsetof(HeadlessConfigMap, size) == 0x14);
    assert(offsetof(HeadlessConfigMap, allocator) == 0x28);
    assert(offsetof(HeadlessConfigMap, valid) == 0x30);
    assert(offsetof(HeadlessConfigNode, next) == 0x30);
    reset();
    assert(HeadlessConfigSeed(0x10000) && captures == 1 && !temporary_allocs);
    for (size_t i = 0; i < sizeof HEADLESS_RELEASE_CONFIG / sizeof HEADLESS_RELEASE_CONFIG[0]; i++) {
        const char *value = lookup(HEADLESS_RELEASE_CONFIG[i].key);
        assert(value && !strcmp(value, HEADLESS_RELEASE_CONFIG[i].value));
        assert(value != HEADLESS_RELEASE_CONFIG[i].value);
        for (size_t j = 0; j < i; j++)
            assert(strcmp(HEADLESS_RELEASE_CONFIG[i].key, HEADLESS_RELEASE_CONFIG[j].key));
    }
    assert(!lookup("missing config key"));
    int prior_reads = reads;
    assert(HeadlessConfigSeed(0) && captures == 1 && reads == prior_reads);
    reset(); blocked(0);
    reset(); readable_owner = 0; blocked(0x10000);
    reset(); owner_fields[0]++; blocked(0x10000);
    reset(); owner_fields[1] = 0; blocked(0x10000);
    reset(); readable_allocator = 0; blocked(0x10000);
    reset(); readable_code = 0; blocked(0x10000);
    for (size_t i = 0; i < sizeof native_code; i++) {
        reset(); native_code[i] ^= 1; blocked(0x10000);
    }
    reset(); allocation_fail = 1; blocked(0x10000);
    const char *strings[] = {"", "123456789012345", "1234567890123456", "a longer string beyond the SSO boundary"};
    for (size_t i = 0; i < sizeof strings / sizeof strings[0]; i++) {
        HeadlessConfigString string = {0};
        assert(HeadlessConfigBorrow(&string, strings[i], 0x20000));
        assert(string.length == strlen(strings[i]));
        assert(string.capacity == (strlen(strings[i]) | UINT32_C(0x80000000)));
        assert(string.data == (uint64_t)(uintptr_t)strings[i]);
        assert(string.allocator == 0x20000);
        assert(!HeadlessConfigBorrow(&string, NULL, 0x20000));
    }
    puts("headless config: layout, all release keys, deep-copy ownership and guards passed");
    return 0;
}
