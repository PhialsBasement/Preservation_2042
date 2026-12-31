/* joinlocal: connect the client to the live in-process server */
static void CmdJoinLocal(Resp *r) {
    uint64_t creator = 0;
    uint64_t s = FindServer(r, &creator);
    if (!s) return;
    uint64_t client = *(uint64_t *)ImgAddr(RVA_CLIENT_PTR);
    uint64_t conn = *(uint64_t *)(client + 0xa8);
    if (!conn || !CanRead((void *)conn, 0x110)) {
        RAppend(r, "no connection object at client+0xa8\n");
        return;
    }
    uint32_t port = *(uint32_t *)(s + 0x120);
    if (!port) port = 25200;
    const char *pass = *(const char **)(client + 0x468);
    if (!pass || !CanRead(pass, 1)) pass = "";
    char addr[32];
    snprintf(addr, sizeof(addr), "127.0.0.1:%u", port);
    ShowServer(r, s);
    RAppend(r, "conn %p state=%d connecting to %s\n", (void *)conn,
            *(int32_t *)(conn + 0x100), addr);
    PLog("joinlocal conn %p %s", (void *)conn, addr);
    ((ConnectFn)ImgAddr(RVA_CONNECT_FN))(conn, _strdup(addr), pass);
    RAppend(r, "connect called, conn state=%d\n",
            *(int32_t *)(conn + 0x100));
}

/* serverkick: the game's own local level start (creator slot 14) */
static void CmdServerKick(Resp *r) {
    uint64_t creator = 0;
    uint64_t s = FindServer(r, &creator);
    if (!s) return;
    ShowServer(r, s);
    typedef void (*Slot14)(uint64_t creator);
    Slot14 fn = *(Slot14 *)(*(uint64_t *)creator + 0x70);
    PLog("serverkick creator %p slot14 %p", (void *)creator, (void *)fn);
    fn(creator);
    RAppend(r, "kicked, e3=%d\n", *(uint8_t *)(s + 0xe3));
}

/* serverstate: flags of the in-process Server object */
static void CmdServerState(Resp *r) {
    uint64_t s = FindServer(r, NULL);
    if (s) ShowServer(r, s);
}

/* serverload: ask the server to load its own level setup */
static void CmdServerLoad(Resp *r) {
    uint64_t creator = 0;
    uint64_t s = FindServer(r, &creator);
    if (!s) return;
    ShowServer(r, s);
    PLog("serverload creator %p server %p", (void *)creator, (void *)s);
    ((CreatorLoad)ImgAddr(RVA_CREATOR_LOAD))(creator, 0, 0);
    RAppend(r, "posted ServerLoadLevelMessage\n");
}

/* write want over orig at rva; ok if already patched */
static int PatchCode(Resp *r, const char *what, uint64_t rva,
                     const uint8_t *orig, const uint8_t *want, int n) {
    uint8_t *at = (uint8_t *)ImgAddr(rva);
    DWORD old;
    if (memcmp(at, orig, n) && memcmp(at, want, n)) {
        RAppend(r, "%s: unexpected bytes at %p\n", what, at);
        return 0;
    }
    VirtualProtect(at, n, PAGE_EXECUTE_READWRITE, &old);
    memcpy(at, want, n);
    VirtualProtect(at, n, old, &old);
    FlushInstructionCache(GetCurrentProcess(), at, n);
    RAppend(r, "%s: patched at %p\n", what, at);
    return 1;
}

#define RVA_CONNECT_CALL 0x259ab74
#define RVA_IDLE_BAIL    0x259e5e2

static int HasOpt(const char *a, const char *b, const char *c,
                  const char *name) {
    return !strcmp(a, name) || !strcmp(b, name) || !strcmp(c, name);
}

/* hostlocal <levelpath> <mode>: Kyber's start sequence */
static void CmdHostLocal(Resp *r, const char *line) {
    char lvl[256] = {0}, mode[64] = {0};
    char opt[16] = {0}, opt2[16] = {0}, opt3[16] = {0};
    sscanf(line, "%*s %255s %63s %15s %15s %15s", lvl, mode, opt, opt2,
           opt3);
    int install = HasOpt(opt, opt2, opt3, "install");
    int dedi = HasOpt(opt, opt2, opt3, "dedicated");
    int retail = HasOpt(opt, opt2, opt3, "retail");
    int noconnect = HasOpt(opt, opt2, opt3, "noconnect");
    if (!lvl[0])
        strcpy(lvl, "Game/Levels/MP/MP_Kaleidoscope/MP_Kaleidoscope");
    if (!mode[0]) strcpy(mode, "Conquest0");
    if (dedi) {
        /* spawn info byte +0x2e: replace a redundant zero
           store with mov byte [rsp+0x5e],1 */
        static const uint8_t want[5] = {0xc6, 0x44, 0x24, 0x5e, 0x01};
        static const uint8_t orig[5] = {0x40, 0x88, 0x74, 0x24, 0x62};
        if (!PatchCode(r, "dedicated", RVA_SPAWN_DEDI, orig, want, 5))
            return;
    }
    if (noconnect) {
        /* skip the early connect, and stop the dispatcher
           from leaving when the link is idle in state 6 */
        static const uint8_t o1[5] = {0xe8, 0x77, 0x46, 0xfc, 0xff};
        static const uint8_t w1[5] = {0x90, 0x90, 0x90, 0x90, 0x90};
        static const uint8_t o2[6] = {0x0f, 0x85, 0xf8, 0x00, 0x00, 0x00};
        static const uint8_t w2[6] = {0xe9, 0xf9, 0x00, 0x00, 0x00, 0x90};
        if (!PatchCode(r, "noconnect", RVA_CONNECT_CALL, o1, w1, 5))
            return;
        if (!PatchCode(r, "idlebail", RVA_IDLE_BAIL, o2, w2, 6))
            return;
    }

    uint64_t gs = FindSettings(ImgAddr(RVA_GAMESETTINGS));
    uint64_t cs = FindSettings(ImgAddr(RVA_CLIENTSETTINGS));
    uint64_t client = *(uint64_t *)ImgAddr(RVA_CLIENT_PTR);
    if (!gs || !cs || !client) {
        RAppend(r, "missing gs=%p cs=%p client=%p\n",
                (void *)gs, (void *)cs, (void *)client);
        return;
    }
    char *incl = (char *)malloc(strlen(mode) + 10);
    sprintf(incl, "GameMode=%s", mode);
    *(char **)(gs + GS_LEVEL) = _strdup(lvl);
    *(char **)(gs + GS_INSTALL) = _strdup(install ? lvl : "");
    *(char **)(gs + GS_LAYERINCL) = incl;
    *(uint8_t *)(gs + GS_LAYERENABLE) = 1;
    *(char **)(cs + CS_SERVERIP) = _strdup("");

    if (retail) {
        /* drop the UI-pointer test so the game kicks the
           server's level load right after creating it */
        static const uint8_t orig[2] = {0x75, 0x0d};
        static const uint8_t want[2] = {0x90, 0x90};
        if (!PatchCode(r, "retail", RVA_KICK_JNE, orig, want, 2))
            return;
    }
    int state = *(int *)(client + CLIENT_STATE);
    RAppend(r, "level=%s incl=%s\n", lvl, incl);
    RAppend(r, "client state before: %d %s\n", state, StateStr(state));
    PLog("hostlocal %s %s from state %d, calling handler",
         lvl, incl, state);
    StateChanged changed = (StateChanged)ImgAddr(RVA_STATE_CHANGED);
    changed(client, 4, state);
    PLog("hostlocal handler returned");
    RAppend(r, "sent ClientState_Startup\n");
}

/* The engine's own console dispatcher. It takes a command line,
   splits it on dots and spaces, runs the command and hands back
   the result. The last argument forces it to run while the
   console itself is off, which is how this build ships */
#define RVA_CONSOLE_EXEC 0x3009e60

typedef void *(__attribute__((ms_abi)) *ConsoleFn)(void *out,
                                                   const char *line,
                                                   char force);

static char g_consoleLine[512];
static char g_consoleOut[512];

/* EA's string: inline unless the high bit of byte 15 is set, and
   then the bytes live where the first pointer points */
static const char *ConsoleText(const uint8_t *buf) {
    if (buf[0x0f] & 0x80) {
        const char *heap = *(const char *const *)buf;
        return (heap && CanRead((void *)heap, 1)) ? heap : "";
    }
    return (const char *)buf;
}

static void ConsoleJob(void) {
    uint8_t out[64];
    memset(out, 0, sizeof out);
    ConsoleFn run = (ConsoleFn)ImgAddr(RVA_CONSOLE_EXEC);
    run(out, g_consoleLine, 1);
    lstrcpynA(g_consoleOut, ConsoleText(out), sizeof g_consoleOut);
    PLog("console %s -> %s", g_consoleLine, g_consoleOut);
}

static void CmdConsole(Resp *r, const char *line) {
    const char *text = line;
    while (*text && *text != ' ') text++;
    while (*text == ' ') text++;
    if (!*text) {
        RAppend(r, "usage: console <command>, try 'console list'\n");
        return;
    }
    lstrcpynA(g_consoleLine, text, sizeof g_consoleLine);
    g_consoleOut[0] = 0;
    if (!RunOnGameThread(r, ConsoleJob, 4000)) return;
    RAppend(r, "%s\n", g_consoleOut[0] ? g_consoleOut : "(no output)");
}

