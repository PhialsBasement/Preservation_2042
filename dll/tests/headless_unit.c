#include <windows.h>
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "../bf2042_cfg.h"

static void rlog(const char *message) { (void)message; }
static int g_headlessActive;
#include "../shim/headless.inc"

#define TEST_IMAGE_SIZE 0x12000000

static void commit_page(unsigned char *base, size_t rva) {
    assert(VirtualAlloc(base + (rva & ~(size_t)0xfff), 0x1000,
                        MEM_COMMIT, PAGE_EXECUTE_READWRITE));
}

static void originals(unsigned char *base) {
    HeadlessPatch patches[sizeof HEADLESS_PATCHES / sizeof HEADLESS_PATCHES[0]];
    HeadlessResolve(base, patches);
    for (size_t i = 0; i < sizeof HEADLESS_PATCHES / sizeof HEADLESS_PATCHES[0]; i++) {
        const HeadlessPatch *p = &patches[i];
        DWORD old;
        assert(VirtualProtect(base + p->rva, p->length,
                              PAGE_EXECUTE_READWRITE, &old));
        memcpy(base + p->rva, p->original, p->length);
    }
}

static void assert_originals(unsigned char *base) {
    HeadlessPatch patches[sizeof HEADLESS_PATCHES / sizeof HEADLESS_PATCHES[0]];
    HeadlessResolve(base, patches);
    for (size_t i = 0; i < sizeof HEADLESS_PATCHES / sizeof HEADLESS_PATCHES[0]; i++) {
        const HeadlessPatch *p = &patches[i];
        assert(!memcmp(base + p->rva, p->original, p->length));
    }
}

static UINT posted_message;
static void *posted_window, *registered_window;
static BOOL WINAPI fake_post(DWORD thread, UINT message, WPARAM window, LPARAM arg) {
    assert(thread == 7 && arg == 0);
    posted_message = message;
    posted_window = (void *)window;
    return TRUE;
}

static void fake_register(void *window, unsigned char created) {
    assert(created == 1);
    registered_window = window;
}

int main(int argc, char **argv) {
    SetEnvironmentVariableA("BF2042_HEADLESS", "0");
    SetEnvironmentVariableA("BF2042_SERVER_ONLY", "0");
    SetEnvironmentVariableA("BF2042_SERVER_OF", "");
    assert(!HeadlessRequested());
    install_headless(); /* default mode must not touch this executable */
    SetEnvironmentVariableA("BF2042_HEADLESS", "1");
    assert(!HeadlessRequested()); /* player instance */
    SetEnvironmentVariableA("BF2042_SERVER_ONLY", "1");
    assert(HeadlessRequested());
    SetEnvironmentVariableA("BF2042_SERVER_ONLY", "false");
    assert(!HeadlessRequested());
    SetEnvironmentVariableA("BF2042_SERVER_OF", "123");
    assert(HeadlessRequested());
    SetEnvironmentVariableA("BF2042_HEADLESS", "off");
    assert(!HeadlessRequested());

    unsigned char *base = VirtualAlloc(NULL, TEST_IMAGE_SIZE, MEM_RESERVE, PAGE_NOACCESS);
    assert(base);
    for (size_t i = 0; i < sizeof HEADLESS_PATCHES / sizeof HEADLESS_PATCHES[0]; i++)
        commit_page(base, HEADLESS_PATCHES[i].rva);
    originals(base);
    assert(!HeadlessApply(base, 0x1000));
    assert_originals(base);
    base[0x259e5e2] ^= 1; /* late mismatch must not leave early render patch */
    assert(!HeadlessApply(base, TEST_IMAGE_SIZE));
    base[0x259e5e2] ^= 1;
    assert_originals(base);
    DWORD old;
    assert(VirtualProtect(base + 0x259e000, 0x1000, PAGE_NOACCESS, &old));
    assert(!HeadlessApply(base, TEST_IMAGE_SIZE));
    assert(VirtualProtect(base + 0x259e000, 0x1000, old, &old));
    assert_originals(base);

    /* Execute the real settings branch, with synthetic settings objects and
     * a getter stub. The byte fixture is checked against the unpacked PE by
     * verify_headless.py. It tests both cached and uncached settings lookup,
     * the Enable store, restored RCX, exact branch target, and unchanged role.
     */
    static const unsigned char settings_code[] = {
        0x48,0x8b,0x0d,0x74,0x63,0xa0,0x05,0x80,0x7f,0x38,0x00,
        0x0f,0x84,0xd9,0x00,0x00,0x00,0x48,0x8b,0x05,0xf3,0xb4,0x3f,0x05,
        0x48,0x85,0xc0,0x75,0x14,0x48,0x8d,0x15,0xd7,0xe8,0xc8,0x05,
        0xe8,0x32,0x28,0x03,0x01,0x90,0x48,0x89,0x05,0xda,0xb4,0x3f,0x05,
        0x48,0x8b,0x05,0xd3,0xb4,0x3f,0x05,0xc6,0x80,0x6c,0x01,0x00,0x00,0x00
    };
    commit_page(base, 0x575a2d0);
    commit_page(base, 0x5d65140);
    commit_page(base, 0x1391620);
    memcpy(base + 0x35edc5, settings_code, sizeof settings_code);
    /* Save RDI and reserve call shadow space; entry immediately precedes fixture. */
    static const unsigned char entry[] = {0x57,0x48,0x83,0xec,0x20,0x48,0x89,0xcf};
    memcpy(base + 0x35edbd, entry, sizeof entry);
    static const unsigned char finish[] = {0x48,0x89,0xc8,0x48,0x83,0xc4,0x20,0x5f,0xc3};
    memcpy(base + 0x35eeaf, finish, sizeof finish);
    unsigned char settings[0x180] = {0}, app[0x40] = {0};
    uint64_t object = (uint64_t)(uintptr_t)settings;
    unsigned char getter[] = {0x48,0xb8,0,0,0,0,0,0,0,0,0xc3};
    memcpy(getter + 2, &object, 8);
    memcpy(base + 0x1391620, getter, sizeof getter);
    *(uint64_t *)(base + 0x5d65140) = 0x123456789abcdef0ULL;

    assert(VirtualProtect(base + 0x35e000, 0x1000, PAGE_EXECUTE_READ, &old));
    assert(HeadlessApply(base, TEST_IMAGE_SIZE));
    MEMORY_BASIC_INFORMATION info;
    assert(VirtualQuery(base + 0x35edd0, &info, sizeof info));
    assert(info.Protect == PAGE_EXECUTE_READ); /* shared page restored correctly */
    assert(HeadlessApply(base, TEST_IMAGE_SIZE)); /* idempotent */
    assert(*(uintptr_t *)(base + 0x47738b8) == (uintptr_t)base + 0x806870);
    assert(*(uint32_t *)(base + 0x10cd9255) == 0xc3a9f85f);
    assert(!memcmp(base + 0x31ff966, "\xb1\x01\x90", 3));
    assert(!memcmp(base + 0x11aa562d, "\xb1\x01\x90", 3));
    assert(!memcmp(base + 0x31ffc7f, "\xb1\x01\x90\x90", 4));
    assert(!memcmp(base + 0x11111b5a, "\xb1\x01\x90\x90", 4));
    FlushInstructionCache(GetCurrentProcess(), base, TEST_IMAGE_SIZE);
    for (int cached = 0; cached < 2; cached++) {
        *(uint64_t *)(base + 0x575a2d0) = cached ? object : 0;
        settings[0x16c] = 1;
        typedef uint64_t (*SettingsBranch)(void *);
        uint64_t manager = ((SettingsBranch)(base + 0x35edbd))(app);
        assert(manager == 0x123456789abcdef0ULL);
        assert(settings[0x16c] == 0 && app[0x38] == 0);
        assert(*(uint64_t *)(base + 0x575a2d0) == object);
    }
    if (argc == 2) {
        /* Run the actual compatible initializer and synthetic creator from
         * the unpacked PE. Stub only string helpers, thread-id lookup,
         * PostThreadMessage and registry insertion; never invoke game code
         * in another process or create an OS window. */
        size_t pages[] = {0x806870,0x91f150,0x91bad0,0x13aa060,
                          0x4665cb8,0x5515a88,0x807080};
        for (size_t i = 0; i < sizeof pages / sizeof pages[0]; i++)
            commit_page(base, pages[i]);
        FILE *fixture = fopen(argv[1], "rb");
        assert(fixture);
        assert(fread(base + 0x806870, 1, 0x11b, fixture) == 0x11b);
        assert(fread(base + 0x8061a0, 1, 0x29, fixture) == 0x29);
        assert(fgetc(fixture) == EOF);
        fclose(fixture);
        base[0x91f150] = base[0x91bad0] = 0xc3;
        static const unsigned char thread_id[] = {0xb8,7,0,0,0,0xc3};
        memcpy(base + 0x13aa060, thread_id, sizeof thread_id);
        *(uintptr_t *)(base + 0x4665cb8) = (uintptr_t)&fake_post;
        unsigned char jump[] = {0x48,0xb8,0,0,0,0,0,0,0,0,0xff,0xe0};
        uintptr_t register_fn = (uintptr_t)&fake_register;
        memcpy(jump + 2, &register_fn, 8);
        memcpy(base + 0x807080, jump, sizeof jump);
        *(uint64_t *)(base + 0x5515a88) = 123;
        unsigned char window[0x188], descriptor[0x170] = {0};
        memset(window, 0xcc, sizeof window);
        *(uint64_t *)(descriptor + 0x148) = 1920;
        *(uint64_t *)(descriptor + 0x150) = 1080;
        FlushInstructionCache(GetCurrentProcess(), base, TEST_IMAGE_SIZE);
        typedef void (*WindowInit)(void *, void *);
        ((WindowInit)(base + 0x806870))(window, descriptor);
        assert(posted_message == 0x8007 && posted_window == window);
        assert(*(uint64_t *)(window + 0x150) == 0);
        assert(*(uint64_t *)(window + 0x158) == 1920);
        assert(*(uint64_t *)(window + 0x160) == 1080);
        typedef void (*WindowCreate)(void *);
        ((WindowCreate)(base + 0x8061a0))(window);
        assert(registered_window == window && window[0x179] == 1);
        assert(*(uint64_t *)(window + 0x150) == 123);
        assert(*(uint64_t *)(base + 0x5515a88) == 124);
        for (size_t i = 0x17a; i < sizeof window; i++) assert(window[i] == 0xcc);
        puts("native synthetic-window checks passed: descriptor copy, posted create message, synthetic id and registration");
    }
    assert(VirtualFree(base, 0, MEM_RELEASE));
    puts("headless patch checks passed: role isolation, mismatch/unmapped rejection, protection restoration, cached/uncached native settings execution");
    return 0;
}
