/* Exercise the assembled implementation without touching a game process. */
#include "../bf2042_repl.c"
#include <assert.h>

int main(void) {
    char bytes[12];
    memset(bytes, '!', sizeof bytes);
    Resp small = { bytes, 0, 8 };
    RAppend(&small, "%s", "123456789abcdef");
    assert(small.len == 7 && bytes[7] == 0 && bytes[8] == '!');
    RAppend(&small, "more");
    assert(small.len == 7 && bytes[8] == '!');
    Resp missing = { NULL, 0, 0 };
    RAppend(&missing, "ignored");
    assert(missing.len == 0);

    uint8_t pattern[4];
    assert(ParsePattern("aa BB\t01", pattern, 4) == 3);
    assert(pattern[0] == 0xaa && pattern[1] == 0xbb && pattern[2] == 1);
    assert(ParsePattern("a", pattern, 4) == 0);
    assert(ParsePattern("aa xx", pattern, 4) == 0);
    assert(ParsePattern("0011223344", pattern, 4) == 0);
    assert(!CanRead((void *)(UINTPTR_MAX - 3), 8));

    SetEnvironmentVariableA("BF2042_REDIRECT", "1");
    SetEnvironmentVariableA("BF2042_RUNTIME", "0");
    assert(!RuntimeRequested());
    SetEnvironmentVariableA("BF2042_RUNTIME", "1");
    assert(RuntimeRequested());
    SetEnvironmentVariableA("BF2042_RUNTIME", "0");
    RuntimeStart();
    assert(!g_runtimeEnabled && !g_capRun && !g_captureObserver && !g_nhooks);

    Resp r; RInit(&r); assert(r.buf);
    Dispatch("help", &r);
    assert(strstr(r.buf, "hookinfo") && strstr(r.buf, "readstr"));
    assert(!strstr(r.buf, "hostlocal"));
    r.len = 0; Dispatch("hostlocal", &r);
    assert(strstr(r.buf, "runtime disabled"));
    r.len = 0; Dispatch("read 0 -1", &r);
    assert(strstr(r.buf, "usage:"));
    r.len = 0; Dispatch("read 0 ffffffffffffffff", &r);
    assert(strstr(r.buf, "usage:"));
    r.len = 0; Dispatch("baseball", &r);
    assert(strstr(r.buf, "unknown command"));
    for (size_t i = 0; i < ARRAY_COUNT(DEBUG_COMMANDS); i++) {
        assert(!strncmp(DEBUG_COMMANDS[i].usage, DEBUG_COMMANDS[i].name,
                        strlen(DEBUG_COMMANDS[i].name)));
        for (size_t j = i + 1; j < ARRAY_COUNT(DEBUG_COMMANDS); j++)
            assert(strcmp(DEBUG_COMMANDS[i].name, DEBUG_COMMANDS[j].name));
    }

    /* An 80-byte hook must restore all 80 bytes, including bytes 32..79. */
    uint8_t *code = VirtualAlloc(NULL, 4096, MEM_COMMIT | MEM_RESERVE,
                                 PAGE_EXECUTE_READWRITE);
    assert(code); memset(code, 0x90, 80); code[80] = 0xc3;
    RefreshRanges();
    char command[128];
    snprintf(command, sizeof command, "hook %llx 80", (unsigned long long)code);
    r.len = 0; Dispatch(command, &r);
    assert(g_nhooks == 1 && code[0] == 0xe9);
    r.len = 0; Dispatch("unhook", &r);
    assert(g_nhooks == 0);
    for (int i = 0; i < 80; i++) assert(code[i] == 0x90);
    assert(code[80] == 0xc3);
    VirtualFree(code, 0, MEM_RELEASE);
    RFree(&r);
    puts("REPL unit checks passed");
    return 0;
}
