/* The login code answers against stand-in functions: no game. */
#include <windows.h>
#include <assert.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

static int g_redirect;
static uint8_t *g_image;

static void PLog(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vprintf(fmt, ap);
    va_end(ap);
    puts("");
}
static int CfgOn(const char *name) {
    assert(!strcmp(name, "BF2042_REDIRECT"));
    return g_redirect;
}
static int CanRead(const void *p, size_t n) { (void)n; return p != NULL; }
static void RefreshRanges(void) {}
static uint64_t ImgAddr(uint64_t rva) { return (uint64_t)g_image + rva; }
static uint8_t *AllocNear(uint64_t target) {
    for (uint64_t back = 0x10000; back < 0x40000000; back += 0x10000) {
        void *p = VirtualAlloc((void *)((target - back) & ~0xFFFFULL), 0x1000,
                               MEM_COMMIT | MEM_RESERVE,
                               PAGE_EXECUTE_READWRITE);
        if (p) return p;
    }
    return NULL;
}

#include "../runtime/login_code.inc"

static uint64_t g_got[6];
static char g_code[64];
static int g_calls;

static uint64_t __attribute__((ms_abi)) Game(
    uint64_t who, uint32_t worked, const char *code, uint64_t client,
    uint64_t fifth, uint64_t sixth) {
    uint64_t got[6] = {who, worked, 0, client, fifth, sixth};
    memcpy(g_got, got, sizeof got);
    snprintf(g_code, sizeof g_code, "%s", code ? code : "(none)");
    g_calls++;
    return 0x77;
}

/* the game's opening instruction, then on to the stand-in */
static void Place(uint64_t rva) {
    static const uint8_t opening[5] = {0x48, 0x89, 0x5c, 0x24, 0x10};
    uint8_t *at = g_image + rva;
    assert(VirtualAlloc((void *)((uint64_t)at & ~0xFFFULL), 0x2000,
                        MEM_COMMIT, PAGE_EXECUTE_READWRITE));
    memcpy(at, opening, 5);
    LoginCodeJump(at + 5, (uint64_t)(void *)Game);
}

static void Ask(uint64_t rva, uint32_t worked, const char *code) {
    LoginCodeFn call = (LoginCodeFn)(void *)(g_image + rva);
    assert(call(1, worked, code, 4, 5, 6) == 0x77);
    assert(g_got[0] == 1 && g_got[3] == 4 && g_got[4] == 5 && g_got[5] == 6);
}

int main(void) {
    g_image = VirtualAlloc(NULL, 0x3000000, MEM_RESERVE, PAGE_NOACCESS);
    assert(g_image);
    Place(RVA_CODE_FOR_BLAZE);
    Place(RVA_CODE_FOR_GRPC);

    /* on EA's servers the EA app's own answer is left alone */
    LoginCodeInstall();
    Ask(RVA_CODE_FOR_BLAZE, 0, NULL);
    assert(g_got[1] == 0 && !strcmp(g_code, "(none)"));

    g_redirect = 1;
    LoginCodeInstall();
    Ask(RVA_CODE_FOR_BLAZE, 0, NULL);
    assert(g_got[1] == 1 && !strncmp(g_code, "private-", 8));
    assert(strlen(g_code) == 40);
    char first[64];
    strcpy(first, g_code);
    /* a real code is held back, and both logins send the same */
    Ask(RVA_CODE_FOR_GRPC, 1, "a real EA code");
    assert(g_got[1] == 1 && !strcmp(g_code, first));
    assert(g_calls == 3);

    /* unexpected code is left as it is */
    uint8_t *other = g_image + RVA_CODE_FOR_GRPC;
    uint8_t before[5];
    other[0] = 0x90;
    memcpy(before, other, 5);
    assert(!LoginCodeHook((uint64_t)other, LoginCodeGrpc, &g_codeForGrpc));
    assert(!memcmp(before, other, 5));
    puts("login code checks passed");
    return 0;
}
