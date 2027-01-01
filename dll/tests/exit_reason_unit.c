#include <assert.h>
#include "../repl/core.inc"

static uint8_t *g_image;
static uint64_t ImgAddr(uint64_t rva) { return (uint64_t)g_image + rva; }
static uint8_t *AllocNear(uint64_t target) {
    for (uint64_t back = 0x10000; back < 0x40000000; back += 0x10000) {
        void *p = VirtualAlloc((void *)((target - back) & ~0xFFFFULL), 0x1000,
                               MEM_COMMIT | MEM_RESERVE,
                               PAGE_EXECUTE_READWRITE);
        if (p) return (uint8_t *)p;
    }
    return NULL;
}
#include "../runtime/exit_reason.inc"

static int has(const char *text) {
    static char all[65536];
    FILE *f = fopen("exit.log", "r");
    assert(f);
    size_t n = fread(all, 1, sizeof all - 1, f);
    all[n] = 0;
    fclose(f);
    int found = 0;
    for (char *p = all; (p = strstr(p, text)); p++) found++;
    return found;
}

static void put_rel(uint32_t at, uint8_t op, uint32_t to) {
    int32_t rel = (int32_t)(to - (at + 5));
    g_image[at] = op;
    memcpy(g_image + at + 1, &rel, 4);
}

static void ends(const char *self, const char *code, const char *line) {
    char cmd[MAX_PATH + 32];
    STARTUPINFOA si = {.cb = sizeof si};
    PROCESS_INFORMATION pi;
    snprintf(cmd, sizeof cmd, "\"%s\" %s", self, code);
    assert(CreateProcessA(self, cmd, NULL, NULL, FALSE, 0, NULL, NULL,
                          &si, &pi));
    assert(ExitWatch(pi.dwProcessId));
    for (int i = 0; i < 100 && !has(line); i++) Sleep(50);
    assert(has(line) == 1);
    CloseHandle(pi.hThread);
    CloseHandle(pi.hProcess);
}

int main(int argc, char **argv) {
    if (argc > 1) {
        Sleep(200);
        if (!strcmp(argv[1], "stack")) __asm__("mov $2, %ecx; int $0x29");
        TerminateProcess(GetCurrentProcess(), strtoul(argv[1], NULL, 16));
    }
    g_log = fopen("exit.log", "w");
    g_image = VirtualAlloc(NULL, 0xf000000, MEM_RESERVE, PAGE_NOACCESS);
    assert(g_log && g_image);
    assert(VirtualAlloc(g_image + RVA_QUIT, 16, MEM_COMMIT,
                        PAGE_EXECUTE_READWRITE));
    /* the quit function: mov eax, 7 ; ret */
    memcpy(g_image + RVA_QUIT, "\xB8\x07\0\0\0\xC3", 6);
    for (int i = 0; i < QUIT_COUNT; i++) {
        uint32_t at = QUIT_SITES[i].rva;
        assert(VirtualAlloc(g_image + at - 4, 16, MEM_COMMIT,
                            PAGE_EXECUTE_READWRITE));
        /* even ones call, odd ones jump, as in the game */
        memcpy(g_image + at - 4, i % 2 ? "\x90\x90\x90\x90"
                                       : "\x48\x83\xEC\x28", 4);
        put_rel(at, i % 2 ? 0xE9 : 0xE8, RVA_QUIT);
        memcpy(g_image + at + 5, "\x48\x83\xC4\x28\xC3", 5);
    }
    /* one that goes elsewhere stays as it is */
    put_rel(QUIT_SITES[3].rva, 0xE9, RVA_QUIT + 1);
    uint8_t before[5];
    memcpy(before, g_image + QUIT_SITES[3].rva, 5);
    RefreshRanges();
    QuitSitesArm();
    assert(!memcmp(before, g_image + QUIT_SITES[3].rva, 5));
    assert(has("reasons on for 19 of 20") == 1);
    for (int again = 0; again < 2; again++)
        for (int i = 0; i < QUIT_COUNT; i++) {
            if (i == 3) continue;
            QuitFn from = (QuitFn)(g_image + QUIT_SITES[i].rva - 4);
            assert(from() == 7);
            assert(has(QUIT_SITES[i].why) == 1);
        }
    char self[MAX_PATH];
    GetModuleFileNameA(NULL, self, sizeof self);
    ends(self, "0", "code 00000000, a normal exit");
    ends(self, "c00000fd", "code c00000fd, a crash: stack overflow");
    ends(self, "stack", "killed at once: the stack was overwritten");
    puts("exit reason checks passed");
    return 0;
}
