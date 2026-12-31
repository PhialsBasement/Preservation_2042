#include <windows.h>
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

static unsigned char *test_image;
static uint64_t ImgAddr(uint64_t rva) {
    return (uint64_t)(uintptr_t)test_image + rva;
}

#include "../runtime/blaze_discovery.inc"

static uint64_t address(const void *p) { return (uint64_t)(uintptr_t)p; }
static void put64(void *p, size_t offset, uint64_t value) {
    memcpy((unsigned char *)p + offset, &value, sizeof value);
}
static void *page(void) {
    void *p = VirtualAlloc(NULL, 0x1000, MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE);
    assert(p);
    return p;
}

typedef struct {
    unsigned char *root, *service, *hub, *api, *adapter, *connection;
    uint64_t *node, *low, *high;
} Fixture;

static void reset(Fixture *f) {
    memset(f->root, 0, 0x1000);
    memset(f->service, 0, 0x1000);
    memset(f->hub, 0, 0x1000);
    memset(f->api, 0, 0x1000);
    memset(f->adapter, 0, 0x1000);
    memset(f->connection, 0, 0x1000);
    memset(f->node, 0, 0x1000);
    memset(f->low, 0, 0x1000);
    memset(f->high, 0, 0x1000);
    put64(test_image, 0x5bdd6b0, address(f->root));
    put64(f->root, 0, ImgAddr(0x47b0b48));
    put64(f->root, 0x380, address(f->node));
    f->node[4] = ImgAddr(0x5fb69a0);
    f->node[5] = address(f->service);
    put64(f->service, 0, ImgAddr(0x47f5c10));
    put64(f->service, 0x98, address(f->hub));
    put64(f->hub, 0, ImgAddr(0x4846a48));
    put64(f->hub, 8, ImgAddr(0x4846a70));
    put64(f->hub, 0xbd8, ImgAddr(0x4846cd0));
    put64(f->hub, 0x60, address(f->api));
    put64(f->hub, 0x768, address(f->connection));
    put64(f->api, 8, address(f->hub));
    put64(f->api, 0x38, address(f->adapter));
    put64(f->connection, 0x10, address(f->hub));
}

static void reject_pointer(Fixture *f, void *owner, size_t offset) {
    static const uint64_t invalid[] = {0, 1, UINT64_MAX};
    for (size_t i = 0; i < sizeof invalid / sizeof invalid[0]; i++) {
        reset(f);
        put64(owner, offset, invalid[i]);
        assert(DsDiscoverClientHub() == 0);
    }
}

int main(void) {
    test_image = VirtualAlloc(NULL, 0x6000000, MEM_RESERVE, PAGE_NOACCESS);
    assert(test_image);
    assert(VirtualAlloc(test_image + 0x5bdd000, 0x1000, MEM_COMMIT, PAGE_READWRITE));
    Fixture f = {page(), page(), page(), page(), page(), page(), page(), page(), page()};
    reset(&f);
    assert(DsDiscoverClientHub() == address(f.hub));

    /* The native ordered tree uses child0 for a key below the requested key,
     * and child1 for a key at/above it. Exercise both directions and roots. */
    f.low[4] = ImgAddr(0x5fb6998);
    f.high[4] = ImgAddr(0x5fb69a8);
    f.low[0] = address(f.high);
    f.high[1] = address(f.node);
    put64(f.root, 0x380, address(f.low));
    assert(DsDiscoverClientHub() == address(f.hub));
    reset(&f);
    f.low[4] = ImgAddr(0x5fb6998);
    f.high[4] = ImgAddr(0x5fb69a8);
    f.high[1] = address(f.low);
    f.low[0] = address(f.node);
    put64(f.root, 0x380, address(f.high));
    assert(DsDiscoverClientHub() == address(f.hub));

    reject_pointer(&f, test_image, 0x5bdd6b0);
    reject_pointer(&f, f.root, 0x380);
    reject_pointer(&f, f.node, 0x28);
    reject_pointer(&f, f.service, 0x98);
    reject_pointer(&f, f.hub, 0x60);
    reject_pointer(&f, f.hub, 0x768);
    reject_pointer(&f, f.api, 0x38);

    struct WrongField { void *owner; size_t offset; uint64_t value; } wrong[] = {
        {f.root, 0, ImgAddr(0x47b0b50)},
        {f.node, 0x20, ImgAddr(0x5fb69a8)},
        {f.service, 0, ImgAddr(0x47f5c18)},
        {f.hub, 0, ImgAddr(0x4846a50)},
        {f.hub, 8, ImgAddr(0x4846a78)},
        {f.hub, 0xbd8, ImgAddr(0x4846cd8)},
        {f.api, 8, address(f.service)},
        {f.connection, 0x10, address(f.service)},
    };
    for (size_t i = 0; i < sizeof wrong / sizeof wrong[0]; i++) {
        reset(&f);
        put64(wrong[i].owner, wrong[i].offset, wrong[i].value);
        assert(DsDiscoverClientHub() == 0);
    }
    reset(&f);
    f.hub[0x534] = 2; /* dedicated hub must never become the source client hub */
    assert(DsDiscoverClientHub() == 0);
    reset(&f);
    put64(f.root, 0x380, address(f.root + 0x370)); /* empty/sentinel tree */
    assert(DsDiscoverClientHub() == 0);

    void *protected_pages[] = {f.root, f.node, f.service, f.hub, f.api, f.adapter, f.connection};
    for (size_t i = 0; i < sizeof protected_pages / sizeof protected_pages[0]; i++) {
        DWORD old;
        reset(&f);
        assert(VirtualProtect(protected_pages[i], 0x1000, PAGE_NOACCESS, &old));
        assert(DsDiscoverClientHub() == 0);
        assert(VirtualProtect(protected_pages[i], 0x1000, old, &old));
        reset(&f);
        assert(VirtualProtect(protected_pages[i], 0x1000, PAGE_READWRITE | PAGE_GUARD, &old));
        assert(DsDiscoverClientHub() == 0);
        assert(VirtualProtect(protected_pages[i], 0x1000, old, &old));
    }
    reset(&f);
    void *unmapped = VirtualAlloc(NULL, 0x1000, MEM_RESERVE, PAGE_NOACCESS);
    assert(unmapped);
    put64(f.api, 0x38, address(unmapped));
    assert(DsDiscoverClientHub() == 0);
    assert(VirtualFree(unmapped, 0, MEM_RELEASE));

    /* Readiness includes complete API/adapter ranges, not just their prefix. */
    reset(&f);
    unsigned char *edge = VirtualAlloc(NULL, 0x2000, MEM_RESERVE, PAGE_NOACCESS);
    assert(edge && VirtualAlloc(edge, 0x1000, MEM_COMMIT, PAGE_READWRITE));
    put64(f.hub, 0x60, address(edge + 0xfc0));
    put64(edge + 0xfc0, 8, address(f.hub));
    put64(edge + 0xfc0, 0x38, address(f.adapter));
    assert(DsDiscoverClientHub() == 0);
    reset(&f);
    put64(f.api, 0x38, address(edge + 0xf00));
    assert(DsDiscoverClientHub() == 0);
    assert(VirtualFree(edge, 0, MEM_RELEASE));

    reset(&f);
    f.node[4] = ImgAddr(0x5fb6998);
    f.node[0] = address(f.low);
    f.low[4] = ImgAddr(0x5fb6990);
    f.low[0] = address(f.node);
    ULONGLONG start = GetTickCount64();
    assert(DsDiscoverClientHub() == 0);
    assert(GetTickCount64() - start < 2000);
    reset(&f);
    assert(DsDiscoverClientHub() == address(f.hub)); /* failed discovery is retryable */

    void *allocated[] = {f.root, f.service, f.hub, f.api, f.adapter,
                         f.connection, f.node, f.low, f.high, test_image};
    for (size_t i = 0; i < sizeof allocated / sizeof allocated[0]; i++)
        assert(VirtualFree(allocated[i], 0, MEM_RELEASE));
    puts("Blaze discovery checks passed: ordered-tree lookup, source validation, readiness, protected/unmapped memory, bounded cycles and retry");
    return 0;
}
