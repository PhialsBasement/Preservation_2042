/* Automatic game integration is opt-in. The REPL alone is a debugger. */
static int g_runtimeEnabled;

static int RuntimeRequested(void) {
    char value[16];
    if (CfgGet("BF2042_RUNTIME", value, sizeof value))
        return CfgOn("BF2042_RUNTIME");
    /* Preserve existing private-server launch configurations. */
    return CfgOn("BF2042_REDIRECT") || CfgOn("BF2042_DEDICATED_BLAZE") ||
           CfgOn("BF2042_SERVER_OF") || CfgOn("BF2042_CERTBYPASS");
}

/* Where the backend listens for a launch naming its player */
#define IDENTITY_PORT 10041

/* the backend runs wherever the EA hosts were redirected to, so
   a launch on one box and services on another still meet. a
   plain 1 means this machine, as it always did */
static void BackendHost(char *out, size_t max) {
    char want[128] = "";
    lstrcpynA(out, "127.0.0.1", (int)max);
    if (CfgGet("BF2042_BACKEND", want, sizeof want) > 0 && want[0]) {
        lstrcpynA(out, want, (int)max);
        return;
    }
    if (CfgGet("BF2042_REDIRECT", want, sizeof want) > 0 && want[0] &&
        strcmp(want, "1") && strcmp(want, "0"))
        lstrcpynA(out, want, (int)max);
}

/* One line to the backend and its one line back, without the line
   ending. -1 when nothing answers there */
static int BackendAsk(const char *line, char *reply, int max) {
    char host[128];
    DWORD wait = 5000;
    int got = 0;
    reply[0] = 0;
    SOCKET link = socket(AF_INET, SOCK_STREAM, IPPROTO_TCP);
    if (link == INVALID_SOCKET) return -1;
    setsockopt(link, SOL_SOCKET, SO_RCVTIMEO, (const char *)&wait,
               sizeof wait);
    BackendHost(host, sizeof host);
    struct sockaddr_in addr;
    memset(&addr, 0, sizeof addr);
    addr.sin_family = AF_INET;
    addr.sin_port = htons(IDENTITY_PORT);
    addr.sin_addr.s_addr = inet_addr(host);
    if (addr.sin_addr.s_addr == INADDR_NONE) {
        struct hostent *found = gethostbyname(host);
        if (found && found->h_addr_list[0])
            memcpy(&addr.sin_addr, found->h_addr_list[0], 4);
    }
    if (connect(link, (struct sockaddr *)&addr, sizeof addr)) {
        PLog("backend: nothing on %s:%d", host, IDENTITY_PORT);
        closesocket(link);
        return -1;
    }
    send(link, line, (int)strlen(line), 0);
    while (got < max - 1 && !strchr(reply, '\n')) {
        int more = recv(link, reply + got, max - 1 - got, 0);
        if (more <= 0) break;
        got += more;
        reply[got] = 0;
    }
    closesocket(link);
    reply[strcspn(reply, "\r\n")] = 0;
    return reply[0] ? (int)strlen(reply) : -1;
}

/* An Arena's bytes by name. 0 when the backend has none of that
   name, -1 when it could not be asked. The port tells it which server
   asks, whose rules may differ from the next one's. A spare is for
   the players alone, and goes without them */
static int ArenaFetch(const char *name, int spare, uint8_t *out,
                      uint32_t max) {
    static char reply[ARENA_MAX * 2 + 64];
    char line[128];
    uint32_t n = 0;
    if (name)
        snprintf(line, sizeof line, "arena %s port %d%s\n", name,
                 g_dsGamePort, spare ? " spare" : "");
    else snprintf(line, sizeof line, "experience port %d\n", g_dsGamePort);
    if (BackendAsk(line, reply, sizeof reply) < 0) return -1;
    if (!strcmp(reply, "none")) return 0;
    /* a backend from before this answers with its usage line */
    if (strncmp(reply, "arena ", 6)) return -1;
    for (const char *at = reply + 6; at[0] && at[1] && n < max; at += 2) {
        int high = HexNibble(at[0]), low = HexNibble(at[1]);
        if (high < 0 || low < 0) return -1;
        out[n++] = (uint8_t)(high << 4 | low);
    }
    return (int)n;
}

static void ClaimIdentity(const char *name, int server) {
    if (!name || !name[0]) return;
    char line[160], port[16] = "", reply[64];
    int len;
    /* the port this instance really binds: the SDK keeps
       advertising the default one, so the backend is told here.
       the copy says what it is, so its menu client stays out of
       matchmaking and out of a seat */
    if (server)
        len = wsprintfA(line, "identity %s role server\n", name);
    else if (CfgGet("BF2042_CLIENT_PORT", port, sizeof port) > 0 && port[0])
        len = wsprintfA(line, "identity %s port %s\n", name, port);
    else
        len = wsprintfA(line, "identity %s\n", name);
    line[len] = 0;
    if (BackendAsk(line, reply, sizeof reply) < 0)
        PLog("identity %s not claimed: no reply", name);
    else
        PLog("identity claimed as %s (%s)", name, reply);
}

/* The name this launch plays as, announced before the game
   reaches Blaze. The copy names itself so the two logins from
   this machine stay apart. */
static void ClaimLaunchIdentity(int child) {
    char name[64] = "";
    if (child) {
        /* This queue is consumed by ordinary player login. A headless
           server has no menu-client login to consume its claim, and its
           TrustedLogin already supplies the dedicated identity directly.
           Leaving a claim here would name the next player as the server. */
        if (CfgOn("BF2042_HEADLESS")) {
            PLog("identity: headless server uses TrustedLogin; no player claim queued");
            return;
        }
        if (CfgGet("BF2042_SERVER_NAME", name, sizeof name) > 0 && name[0])
            ClaimIdentity(name, 1);
        return;
    }
    if (CfgGet("BF2042_USERNAME", name, sizeof name) > 0 && name[0]) {
        ClaimIdentity(name, 0);
        return;
    }
    if (CfgGet("BF2042_PLAYER", name, sizeof name) > 0 && name[0])
        ClaimIdentity(name, 0);
}

/* BF2042_SERVER_ONLY=1: this launch is the dedicated server and
   nothing else. It spawns no copy, takes the copy's ports and
   writes the server log, so a machine can host without a player */
static int ServerOnly(void) {
    return CfgOn("BF2042_SERVER_ONLY");
}

static void RuntimeStart(void) {
    g_runtimeEnabled = RuntimeRequested();
    if (!g_runtimeEnabled) return;

    if (TitleIsGlacier()) {
        /* Glacier shares none of Kingston's image offsets. The host
           redirect is done in the loader, and the only in-process
           patch that ports is the certificate bypass, so the
           capture, arena, announcer, bot and dedicated-server hooks
           all stay off; only that thread and the name claim run. */
        CreateThread(NULL, 0, AutoHookThread, NULL, 0, NULL);
        ClaimLaunchIdentity(0);
        PLog("glacier: certificate bypass and identity only");
        return;
    }

    g_captureObserver = RuntimeCapture;
    // one file per launch, so a run never truncates the last one
    char capname[MAX_PATH];
    char chosen[MAX_PATH] = "";
    if (CfgGet("BF2042_CAPFILE", chosen,
                                sizeof(chosen)) > 0 && chosen[0]) {
        lstrcpynA(capname, chosen, sizeof(capname));
    } else {
        SYSTEMTIME now;
        GetLocalTime(&now);
        wsprintfA(capname, "2042cap-%02d%02d%02d-%04d%02d%02d.bin",
                  now.wHour, now.wMinute, now.wSecond,
                  now.wYear, now.wMonth, now.wDay);
    }
    g_capOut = fopen(capname, "wb");
    g_capRun = 1;
    CreateThread(NULL, 0, CapWriter, NULL, 0, NULL);
    CreateThread(NULL, 0, AutoHookThread, NULL, 0, NULL);
    PLog("capture streaming to %s", capname);

    /* BF2042_DEDICATED_BLAZE=1: the copy this instance spawns
       becomes the server; the marker below names the child */
    char dedi[8], parent[16] = {0};
    (void)dedi;
    int wantServer = CfgOn("BF2042_DEDICATED_BLAZE");
    int only = ServerOnly();
    g_dsIsChild = only || CfgGet("BF2042_SERVER_OF", parent,
                                          sizeof(parent)) > 0;
    if (only) {
        /* nothing spawned this one, so it takes the ports a copy
           would have been given unless the config names others */
        char named[16];
        if (CfgGet("BF2042_REPL_PORT", named, sizeof named) == 0)
            g_replPort = 9998;
        if (CfgGet("BF2042_ANNOUNCE_PORT", named, sizeof named) == 0)
            g_annPort = 25198;
        PLog("server only: this launch hosts and spawns nothing");
    }
    if (g_dsIsChild) {
        char nm[64];
        if (CfgGet("BF2042_SERVER_NAME", nm,
                                    sizeof(nm)) > 0)
            lstrcpynA(g_dsName, nm, sizeof g_dsName);
        char gp[16];
        if (CfgGet("BF2042_GAME_PORT", gp, sizeof gp) > 0)
            g_dsGamePort = atoi(gp);
        PLog("server copy of pid %s, name %s, game port %d", parent,
             g_dsName, g_dsGamePort);
        DsNameArenaStream();
        ArenaInstallSender();
        CreateThread(NULL, 0, DsArmThread, NULL, 0, NULL);
        CreateThread(NULL, 0, CapRankThread, NULL, 0, NULL);
    } else if (wantServer && only == 0) {
        PLog("player instance, will spawn a server copy");
        DsArmDiagnostics(0);
        CreateThread(NULL, 0, DsSpawnThread, NULL, 0, NULL);
    }
    ClaimLaunchIdentity(g_dsIsChild);
    if (g_dsIsChild == 0) LoginCodeInstall();

    /* the tunnel port a spawned player takes is handled in the
       shim, at the bind itself. hooking the parameter block was
       the wrong site: it sat in a hot path and logged on every
       hit, which is what froze the instance */

    /* private-server players get the match's arena fed in */
    if (g_dsIsChild == 0 && CfgOn("BF2042_REDIRECT"))
        CreateThread(NULL, 0, ArenaFeedThread, NULL, 0, NULL);

    CreateThread(NULL, 0, AnnounceThread, NULL, 0, NULL);
    CreateThread(NULL, 0, BotHoldThread, NULL, 0, NULL);

}
