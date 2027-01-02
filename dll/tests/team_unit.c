/* The admin port's team command against a made up game image.

   Given a folder of pages read from a live game, named by their
   address in hex, the game's own code is called instead. */
#include "../bf2042_repl.c"
#include <assert.h>

#define IMAGE_SIZE 0x15400000
#define SET_BODY   0xeeefca0

static uint8_t *g_game;
static uint8_t g_player[3][0x340];
static uint64_t g_world[0x100], g_pm[0x100], g_slots[8];
static volatile int g_stop;
static uint64_t g_body[2] = {1, 1};
static int g_real;

static void Put(uint64_t rva, const void *what, size_t size) {
    memcpy(g_game + rva, what, size);
}

static void MakeGame(void) {
    g_game = VirtualAlloc(NULL, IMAGE_SIZE, MEM_COMMIT | MEM_RESERVE,
                          PAGE_EXECUTE_READWRITE);
    assert(g_game);
    g_imageBase = g_game;
    /* one frame of the game: push rbx, sub rsp 32, and back */
    Put(RVA_CLIENT_DISPATCH, "\x40\x53\x48\x83\xec\x20"
                             "\x90\x90\x90\x90\x90\x90"
                             "\x48\x83\xc4\x20\x5b\xc3", 18);
    /* the setter as the game has it: a jump to where it was moved */
    int32_t away = SET_BODY - (RVA_SET_TEAM + 5);
    Put(RVA_SET_TEAM, "\xe9", 1);
    Put(RVA_SET_TEAM + 1, &away, 4);
    Put(SET_BODY, "\x48\x89\x5c\x24\x18\x48\x89\x74\x24\x20\x41\x56"
                  "\x48\x83\xec\x60\x44\x8b\x71\x68"
                  "\x89\x51\x68"                     /* team */
                  "\x89\x91\x8c\x01\x00\x00"         /* team sent */
                  "\x83\x89\x7c\x01\x00\x00\x01"     /* marked changed */
                  "\x48\x8b\x9c\x24\x80\x00\x00\x00"
                  "\x48\x83\xc4\x60\x41\x5e\xc3", 51);
    /* the context: keep what comes in, hand back what was there */
    uint64_t at = (uint64_t)(g_game + 0x100);
    Put(RVA_CONTEXT_SET, "\x48\x89\x5c\x24\x08\x57\x48\x83\xec\x30"
                         "\x48\xba", 12);
    Put(RVA_CONTEXT_SET + 12, &at, 8);
    Put(RVA_CONTEXT_SET + 20, "\x48\x8b\x02\x48\x89\x0a\xff\x42\x08"
                              "\x48\x83\xc4\x30\x5f\xc3", 15);
    *(uint64_t *)(g_game + 0x100) = 0x1234;
    /* a client drives this one, so its frame is the one used */
    *(uint64_t *)ImgAddr(RVA_NATIVE_INIT_SLOT) =
        ImgAddr(RVA_CLIENT_INIT_SLOT);
}

static int LoadReal(const char *folder) {
    char find[MAX_PATH];
    WIN32_FIND_DATAA entry;
    snprintf(find, sizeof find, "%s\\*", folder);
    HANDLE h = FindFirstFileA(find, &entry);
    int pages = 0;
    if (h == INVALID_HANDLE_VALUE) return 0;
    /* a page nobody read returns at once */
    memset(g_game + 0x1000, 0xc3, 0x3d6a000);
    memset(g_game + 0x3d6c000, 0xc3, 0x8f8000);
    do {
        uint64_t at = _strtoui64(entry.cFileName, NULL, 16);
        if (at < 0x140001000ull || at >= 0x140000000ull + IMAGE_SIZE) continue;
        char path[MAX_PATH * 2];
        snprintf(path, sizeof path, "%s\\%s", folder, entry.cFileName);
        FILE *f = fopen(path, "rb");
        if (!f) continue;
        pages += fread(g_game + (at - 0x140000000ull), 1, 0x1000, f) > 0;
        fclose(f);
    } while (FindNextFileA(h, &entry));
    FindClose(h);
    /* the frame stays ours, the dispatcher needs a whole game */
    Put(RVA_CLIENT_DISPATCH, "\x40\x53\x48\x83\xec\x20"
                             "\x48\x83\xc4\x20\x5b\xc3", 12);
    /* so does the context: it lives in the game's thread storage */
    uint64_t at = (uint64_t)(g_game + 0x100);
    Put(RVA_CONTEXT_SET + 10, "\x48\xba", 2);
    Put(RVA_CONTEXT_SET + 12, &at, 8);
    Put(RVA_CONTEXT_SET + 20, "\x48\x8b\x02\x48\x89\x0a\xff\x42\x08"
                              "\x48\x83\xc4\x30\x5f\xc3", 15);
    /* nobody is there to hear its events */
    Put(0x1390970, "\xc3", 1);
    return pages;
}

static void MakePlayers(void) {
    static const char *names[] = {"Alice", "PFC K. ROBERTSON [AI]", "Proxy-1"};
    memset(g_player, 0, sizeof g_player);
    for (int i = 0; i < 3; i++) {
        *(int32_t *)(g_player[i] + PLAYER_TEAM) = 1;
        *(int32_t *)(g_player[i] + PLAYER_TEAM_SENT) = 1;
        *(uint8_t *)(g_player[i] + PLAYER_CONN) = i ? CONN_NONE : 1;
        strcpy((char *)g_player[i] + PLAYER_NAME, names[i]);
        g_slots[i * 2] = (uint64_t)g_player[i];
    }
    *(uint64_t *)((uint8_t *)g_pm + PM_SLOTS) = (uint64_t)g_slots;
    *(int32_t *)((uint8_t *)g_pm + PM_MAXPLAYERS) = 8;
    *(uint64_t *)((uint8_t *)g_world + WORLD_PLAYERMGR2) = (uint64_t)g_pm;
}

static DWORD WINAPI Frames(LPVOID unused) {
    /* the hook copies 256 bytes of stack, more than is above a
       frame called straight from a new thread */
    volatile char deep[0x400];
    deep[0] = unused != NULL;
    while (!g_stop && !deep[0]) {
        ((void (*)(void))ImgAddr(RVA_CLIENT_DISPATCH))();
        Sleep(1);
    }
    return 0;
}

static char g_said[4096];

static const char *Say(const char *line) {
    Resp r;
    RInit(&r);
    AdminDispatch(line, &r);
    lstrcpynA(g_said, r.buf ? r.buf : "", sizeof g_said);
    RFree(&r);
    printf("> %s\n%s", line, g_said);
    fflush(stdout);
    return g_said;
}

static int Team(int i) { return *(int32_t *)(g_player[i] + PLAYER_TEAM); }
static int Sent(int i) { return *(int32_t *)(g_player[i] + PLAYER_TEAM_SENT); }

int main(int argc, char **argv) {
    MakeGame();
    if (argc > 1) {
        g_real = LoadReal(argv[1]);
        printf("%d pages of the real game\n", g_real);
        assert(g_real);
    }
    MakePlayers();
    InitializeCriticalSection(&g_capCs);
    g_cap = VirtualAlloc(NULL, CAP_MAX, MEM_COMMIT | MEM_RESERVE,
                         PAGE_READWRITE);
    g_captureObserver = RuntimeCapture;
    RefreshRanges();
    assert(strstr(Say("team Alice 2"), "no server running"));
    *(uint64_t *)ImgAddr(RVA_SERVER_ENGINE) = (uint64_t)g_world;
    HANDLE game = CreateThread(NULL, 0, Frames, NULL, 0, NULL);
    uint64_t *context = (uint64_t *)(g_game + 0x100);

    assert(strstr(Say("team Alice 2"),
                  "Alice was on team 1, now on team 2, not deployed"));
    assert(Team(0) == 2 && Sent(0) == 2);
    assert(*(uint32_t *)(g_player[0] + 0x17c) & 1);
    /* in the server's context, and back out of it */
    assert(*(uint32_t *)&context[1] == 2 && context[0] == 0x1234);
    assert(Team(1) == 1 && Team(2) == 1);

    /* names with spaces, whatever the case, and a body on the field */
    if (!g_real) *(uint64_t *)(g_player[1] + PLAYER_BODY) = (uint64_t)g_body;
    assert(strstr(Say("team pfc k. robertson [ai]  2 "), "now on team 2"));
    assert(g_real || strstr(g_said, "alive"));
    assert(Team(1) == 2 && Sent(1) == 2);
    assert(strstr(Say("team Alice 1"), "was on team 2, now on team 1"));
    assert(strstr(Say("players"), "Alice                    team 1 human"));

    assert(strstr(Say("team Nobody 2"), "no player named Nobody"));
    const char *bad[] = {"team", "team Alice", "team 2", "team Alice 0",
                         "team Alice 3", "team Alice 12", "team Alice2"};
    for (size_t i = 0; i < sizeof bad / sizeof *bad; i++)
        assert(strstr(Say(bad[i]), "usage: team"));
    assert(Team(0) == 1);

    /* other code at that address is left alone */
    g_game[SET_BODY + 2] ^= 1;
    assert(strstr(Say("team Alice 2"), "some other way"));
    assert(Team(0) == 1);

    g_stop = 1;
    WaitForSingleObject(game, 2000);
    puts("team command: ok");
    return 0;
}
