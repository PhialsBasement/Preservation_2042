/* ---- local hosting via the Frostbite client state machine ---- */

/* RVAs from the 2042 live image, base 0x140000000 */
#define RVA_SETTINGS_MGR   0x5d65140
#define RVA_SETTINGS_FIND  0x1391620
#define RVA_GAMESETTINGS   0x5f4d7c0
#define RVA_CLIENTSETTINGS 0x5f40750
#define RVA_CLIENT_PTR     0x5f3e4d8
#define RVA_STATE_CHANGED  0x2592a20
#define RVA_STATE_NAME     0x2af440

#define RVA_SERVERSETTINGS 0x5f432c0
#define SS_ADMINPORT    0x38
#define SS_ADMINPASS    0x40
#define SS_ADMINLOG     0x13d
#define SS_ADMINENABLE  0x13f

#define GS_LEVEL        0x20
#define GS_INSTALL      0x60
#define GS_LAYERINCL    0x90
#define GS_LAYERENABLE  0xc9
#define CS_SERVERIP     0x30
#define CLIENT_STATE    0xdc

typedef void (*StateChanged)(uint64_t client, int now, int prev);

static const char *CLIENT_STATES[] = {
    "WaitingForStaticBundleLoad", "LoadProfileOptions",
    "LostConnection", "WaitingForUnload", "Startup", "StartServer",
    "WaitingForLevel", "StartLoadingLevel", "WaitingForLevelLoaded",
    "WaitingForLevelLink", "LevelLinked", "WaitingForGhosts",
    "Ingame", "LeaveIngame", "ConnectToServer", "ShuttingDown",
    "Shutdown", "None"
};

static const char *StateStr(int s) {
    if (s < 0 || s > 17) return "?";
    return CLIENT_STATES[s];
}

static uint64_t ImgAddr(uint64_t rva) {
    return (uint64_t)g_imageBase + rva;
}

/* the game object, seen on the server's own tick. it stays zero
   where a client drives the process */
static volatile uint64_t g_nativeGame;

/* the interface that makes and holds the server. a client keeps
   it at +0xe8, and it is always eight bytes into the game */
static uint64_t ServerCreator(void) {
    if (g_nativeGame) return g_nativeGame + 8;
    uint64_t client = *(uint64_t *)ImgAddr(RVA_CLIENT_PTR);
    if (!client || !CanRead((void *)client, 0x100)) return 0;
    uint64_t creator = *(uint64_t *)(client + 0xe8);
    return creator && CanRead((void *)creator, 0x110) ? creator : 0;
}

/* walks the settings manager hash map without calling the game */
static uint64_t FindSettings(uint64_t key) {
    uint64_t mgr = *(uint64_t *)ImgAddr(RVA_SETTINGS_MGR);
    if (!mgr || !CanRead((void *)mgr, 0xd8)) return 0;
    uint64_t buckets = *(uint64_t *)(mgr + 0xc8);
    uint32_t count = *(uint32_t *)(mgr + 0xd0);
    if (!buckets || !count) return 0;
    if (!CanRead((void *)buckets, (count + 1) * 8)) return 0;
    uint64_t end = *(uint64_t *)(buckets + (uint64_t)count * 8);
    uint64_t node = *(uint64_t *)(buckets + (key % count) * 8);
    for (int guard = 0; node && node != end && guard < 64; guard++) {
        if (!CanRead((void *)node, 24)) return 0;
        if (*(uint64_t *)node == key) return *(uint64_t *)(node + 8);
        node = *(uint64_t *)(node + 16);
    }
    return 0;
}

static void CmdClientState(Resp *r) {
    uint64_t client = *(uint64_t *)ImgAddr(RVA_CLIENT_PTR);
    PLog("clientstate client=%p", (void *)client);
    if (!client || !CanRead((void *)client, 0x100)) {
        RAppend(r, "no client instance\n");
        return;
    }
    int state = *(int *)(client + CLIENT_STATE);
    RAppend(r, "client %p state %d %s\n", (void *)client, state,
            StateStr(state));
    uint64_t gs = FindSettings(ImgAddr(RVA_GAMESETTINGS));
    uint64_t cs = FindSettings(ImgAddr(RVA_CLIENTSETTINGS));
    RAppend(r, "GameSettings %p ClientSettings %p\n",
            (void *)gs, (void *)cs);
    if (gs && CanRead((void *)gs, 0x100)) {
        const char *lvl = *(const char **)(gs + GS_LEVEL);
        const char *inst = *(const char **)(gs + GS_INSTALL);
        const char *incl = *(const char **)(gs + GS_LAYERINCL);
        RAppend(r, "  Level=%s\n  InstallationLevel=%s\n",
                lvl ? lvl : "(null)", inst ? inst : "(null)");
        RAppend(r, "  DefaultLayerInclusion=%s enabled=%d\n",
                incl ? incl : "(null)",
                *(uint8_t *)(gs + GS_LAYERENABLE));
    }
    if (cs && CanRead((void *)cs, 0x40)) {
        const char *ip = *(const char **)(cs + CS_SERVERIP);
        RAppend(r, "  ServerIp=%s\n", ip ? ip : "(null)");
    }
    uint64_t ss = FindSettings(ImgAddr(RVA_SERVERSETTINGS));
    RAppend(r, "ServerSettings %p\n", (void *)ss);
    if (ss && CanRead((void *)ss, 0x140)) {
        const char *port = *(const char **)(ss + SS_ADMINPORT);
        const char *pass = *(const char **)(ss + SS_ADMINPASS);
        RAppend(r, "  RemoteAdministrationPort=%s enabled=%d log=%d\n",
                port ? port : "(null)",
                *(uint8_t *)(ss + SS_ADMINENABLE),
                *(uint8_t *)(ss + SS_ADMINLOG));
        RAppend(r, "  AdministrationPassword=%s\n", pass ? pass : "(null)");
    }
}

/* adminport <port> [password]: arm the remote admin listener */
static void CmdAdminPort(Resp *r, const char *line) {
    char port[16] = {0}, pass[64] = {0};
    sscanf(line, "%*s %15s %63s", port, pass);
    if (!port[0]) { RAppend(r, "usage: adminport <port> [pass]\n"); return; }
    uint64_t ss = FindSettings(ImgAddr(RVA_SERVERSETTINGS));
    if (!ss || !CanRead((void *)ss, 0x140)) {
        RAppend(r, "no ServerSettings\n");
        return;
    }
    *(char **)(ss + SS_ADMINPORT) = _strdup(port);
    if (pass[0]) *(char **)(ss + SS_ADMINPASS) = _strdup(pass);
    *(uint8_t *)(ss + SS_ADMINENABLE) = 1;
    *(uint8_t *)(ss + SS_ADMINLOG) = 1;
    PLog("adminport %s set on ServerSettings %p", port, (void *)ss);
    RAppend(r, "ServerSettings %p port=%s pass=%s enabled\n",
            (void *)ss, port, pass[0] ? pass : "(unchanged)");
}

#define RVA_WEBCON_OBJ    0x60b1c80
#define RVA_WEBCON_VTBL   0x4ed2a80
#define CLIENT_CREATOR    0xe8

/* find the console wrapper in the creator's subsystem list */
static uint64_t FindWebConWrapper(uint64_t obj) {
    uint64_t creator = ServerCreator();
    if (!creator) return 0;
    uint64_t vec = *(uint64_t *)(creator + 0x38);
    if (!vec || !CanRead((void *)vec, 0x10)) return 0;
    uint64_t *p = *(uint64_t **)vec, *e = *(uint64_t **)(vec + 8);
    uint64_t vt = ImgAddr(RVA_WEBCON_VTBL);
    for (; p < e && CanRead(p, 8); p++) {
        uint64_t w = *p;
        if (!w || !CanRead((void *)w, 0x28)) continue;
        if (*(uint64_t *)w == vt && *(uint64_t *)(w + 0x18) == obj)
            return w;
    }
    return 0;
}

/* webconsole <port>|off: run the HTTP console on the game tick */
static void CmdWebConsole(Resp *r, const char *line) {
    char arg[16] = {0};
    sscanf(line, "%*s %15s", arg);
    if (!arg[0]) { RAppend(r, "usage: webconsole <port>|off\n"); return; }
    uint64_t obj = *(uint64_t *)ImgAddr(RVA_WEBCON_OBJ);
    if (!obj || !CanRead((void *)obj, 0xa0)) {
        RAppend(r, "no console object\n");
        return;
    }
    uint64_t w = FindWebConWrapper(obj);
    RAppend(r, "console %p wrapper %p started=%d enable=%d port=%u\n",
            (void *)obj, (void *)w, *(uint8_t *)(obj + 0x6c),
            *(uint8_t *)(obj + 0x6d), *(uint16_t *)(obj + 0x50));
    if (!w) { RAppend(r, "wrapper missing, no change\n"); return; }
    if (strcmp(arg, "off") == 0) {
        *(uint8_t *)(w + 0x21) = 0;
        RAppend(r, "tick disabled\n");
        return;
    }
    uint16_t port = (uint16_t)atoi(arg);
    *(uint16_t *)(w + 0x22) = port;
    *(uint16_t *)(obj + 0x50) = port;
    *(int32_t *)(obj + 0x54) = 5;
    *(uint16_t *)(obj + 0x58) = 0;
    *(uint8_t *)(obj + 0x6d) = 1;
    *(uint8_t *)(w + 0x20) = 0;
    *(uint8_t *)(w + 0x21) = 1;
    PLog("webconsole port %u obj %p wrapper %p", port, (void *)obj, (void *)w);
    RAppend(r, "enabled on %u, game tick will start it\n", port);
}

#define RVA_MSG_ALLOC     0x9233f0
#define RVA_MSG_ARENA     0x5d64c88
#define RVA_MSG_MGR       0x5d65148
#define RVA_MSG_POST      0x1392d90
#define RVA_LEVELMSG_CTOR 0x12980b50
#define LEVELMSG_SIZE     0x38
#define SERVER_LEVELSETUP 0x90

typedef uint64_t (*MsgAlloc)(uint64_t size, uint64_t arena);
typedef uint64_t (*LevelMsgCtor)(uint64_t msg);
typedef void (*MsgPost)(uint64_t mgr, uint64_t msg, float delay);

/* announce [levelsetup]: hand the client a level to load */
static void CmdAnnounce(Resp *r, const char *line) {
    char arg[32] = {0};
    sscanf(line, "%*s %31s", arg);
    uint64_t setup = arg[0] ? strtoull(arg, NULL, 16) : 0;
    uint64_t client = *(uint64_t *)ImgAddr(RVA_CLIENT_PTR);
    if (!client || !CanRead((void *)client, 0x100)) {
        RAppend(r, "no client\n");
        return;
    }
    /* the client listens on its engine's manager, not the global */
    uint64_t engine = *(uint64_t *)(client + 0xc0);
    if (!engine || !CanRead((void *)engine, 0x40)) {
        RAppend(r, "no client engine\n");
        return;
    }
    uint64_t mgr = engine + 0x18;
    if (!setup) {
        uint64_t creator = *(uint64_t *)(client + CLIENT_CREATOR);
        if (!creator || !CanRead((void *)creator, 0x110)) {
            RAppend(r, "no creator\n");
            return;
        }
        uint64_t server = *(uint64_t *)(creator + 0x100);
        if (!server || !CanRead((void *)server, 0x100)) {
            RAppend(r, "no server\n");
            return;
        }
        setup = server + SERVER_LEVELSETUP;
        RAppend(r, "server %p\n", (void *)server);
    }
    const char *path = *(const char **)(setup + 0x10);
    RAppend(r, "levelsetup %p path=%s\n", (void *)setup,
            path && CanRead(path, 1) ? path : "(null)");
    uint64_t arena = *(uint64_t *)ImgAddr(RVA_MSG_ARENA);
    uint64_t msg = ((MsgAlloc)ImgAddr(RVA_MSG_ALLOC))(LEVELMSG_SIZE, arena);
    if (!msg) { RAppend(r, "alloc failed\n"); return; }
    memset((void *)msg, 0, LEVELMSG_SIZE);
    ((LevelMsgCtor)ImgAddr(RVA_LEVELMSG_CTOR))(msg);
    *(uint64_t *)(msg + 0x30) = setup;
    PLog("announce msg %p setup %p mgr %p", (void *)msg, (void *)setup,
         (void *)mgr);
    ((MsgPost)ImgAddr(RVA_MSG_POST))(mgr, msg, 0.0f);
    RAppend(r, "posted msg %p to mgr %p\n", (void *)msg, (void *)mgr);
}

#define RVA_CREATOR_LOAD 0x360e30
#define RVA_SPAWN_DEDI   0x259aa4d
#define RVA_KICK_JNE     0x259ab14
#define RVA_CONNECT_FN   0x255f1f0

typedef void (*ConnectFn)(uint64_t conn, const char *addr,
                          const char *password);

typedef void (*CreatorLoad)(uint64_t creator, uint64_t ovr, uint32_t len);

static uint64_t FindServer(Resp *r, uint64_t *creatorOut) {
    uint64_t creator = ServerCreator();
    if (!creator) {
        RAppend(r, "no creator\n");
        return 0;
    }
    if (creatorOut) *creatorOut = creator;
    uint64_t server = *(uint64_t *)(creator + 0x100);
    if (!server || !CanRead((void *)server, 0x100)) {
        RAppend(r, "no server\n");
        return 0;
    }
    return server;
}

static void ShowServer(Resp *r, uint64_t s) {
    const char *path = *(const char **)(s + SERVER_LEVELSETUP + 0x10);
    RAppend(r, "server %p engine %p level=%s\n", (void *)s,
            *(void **)(s + 0x58), path && CanRead(path, 1) ? path : "(null)");
    RAppend(r, "  c9=%d ca=%d cb=%d cc=%d e0=%d e1=%d e2=%d e3=%d cur=%p\n",
            *(uint8_t *)(s + 0xc9), *(uint8_t *)(s + 0xca),
            *(uint8_t *)(s + 0xcb), *(uint8_t *)(s + 0xcc),
            *(uint8_t *)(s + 0xe0), *(uint8_t *)(s + 0xe1),
            *(uint8_t *)(s + 0xe2), *(uint8_t *)(s + 0xe3),
            *(void **)(s + 0x70));
    uint64_t eng = *(uint64_t *)(s + 0xc0);
    uint64_t ldr = *(uint64_t *)(s + 0xe8);
    if (eng && CanRead((void *)eng, 0x3980))
        RAppend(r, "  engine %p loadstate=%d flag3924=%d\n", (void *)eng,
                *(int32_t *)(eng + 0x3978), *(uint8_t *)(eng + 0x3924));
    if (ldr && CanRead((void *)ldr, 0x218))
        RAppend(r, "  loader %p done=%d gate=%d\n", (void *)ldr,
                *(uint8_t *)(ldr + 0x151), *(uint8_t *)(ldr + 0x152));
    else
        RAppend(r, "  loader (none)\n");
}

#define RVA_LEVEL_MGR 0x60b0220

static const char *SafeStr(uint64_t p) {
    return (p && CanRead((void *)p, 1)) ? (const char *)p : "(null)";
}

/* levels: the level manager's registry and its selections */
static void CmdLevels(Resp *r) {
    uint64_t mgr = *(uint64_t *)ImgAddr(RVA_LEVEL_MGR);
    if (!mgr || !CanRead((void *)mgr, 0x700)) {
        RAppend(r, "no level manager\n");
        return;
    }
    uint64_t *b = *(uint64_t **)(mgr + 0x10);
    uint64_t *e = *(uint64_t **)(mgr + 0x18);
    uint64_t pend = *(uint64_t *)(mgr + 0x30);
    uint64_t cur = *(uint64_t *)(mgr + 0x40);
    RAppend(r, "levelmgr %p entries %p..%p pending %p current %p\n",
            (void *)mgr, (void *)b, (void *)e, (void *)pend, (void *)cur);
    int n = 0;
    for (; b && e && b < e && CanRead(b, 8) && n < 400; b++, n++) {
        uint64_t ent = *b;
        if (!ent || !CanRead((void *)ent, 0x40)) continue;
        uint64_t sb = *(uint64_t *)(ent + 0x30);
        uint32_t nsb = 0;
        if (sb && CanRead((void *)(sb - 4), 4))
            nsb = *(uint32_t *)(sb - 4) & 0x7fffffff;
        RAppend(r, "  %c%c %p %s sb=%u\n",
                ent == pend ? 'P' : ' ', ent == cur ? 'C' : ' ',
                (void *)ent, SafeStr(*(uint64_t *)(ent + 0x28)), nsb);
    }
    RAppend(r, "%d entries\n", n);
}

#define SERVER_PEER          0x80
#define PEER_SOCKMGR         0x44d8
#define CONN_SOCKMGR         0x38
#define CLIENT_CONN          0xa8
#define RVA_CREATOR_SHUTDOWN 0x25746a0
#define RVA_SERVER_SHUTDOWN  0x2575b10

static int PatchCode(Resp *r, const char *what, uint64_t rva,
                     const uint8_t *orig, const uint8_t *want, int n);

static const uint8_t SHUT_STUB[3] = {0x31, 0xc0, 0xc3};
static const uint8_t CREATOR_ORIG[3] = {0x48, 0x89, 0x5c};
static const uint8_t SERVER_ORIG[3] = {0x40, 0x53, 0x48};

/* keepalive [off]: block every server teardown path */
static void CmdKeepAlive(Resp *r, const char *line) {
    char arg[16] = {0};
    sscanf(line, "%*s %15s", arg);
    if (strcmp(arg, "off") == 0) {
        PatchCode(r, "creator-shutdown restored", RVA_CREATOR_SHUTDOWN,
                  SHUT_STUB, CREATOR_ORIG, 3);
        PatchCode(r, "server-shutdown restored", RVA_SERVER_SHUTDOWN,
                  SHUT_STUB, SERVER_ORIG, 3);
        return;
    }
    PatchCode(r, "creator-shutdown blocked", RVA_CREATOR_SHUTDOWN,
              CREATOR_ORIG, SHUT_STUB, 3);
    PatchCode(r, "server-shutdown blocked", RVA_SERVER_SHUTDOWN,
              SERVER_ORIG, SHUT_STUB, 3);
}

/* realnet: move the client connection onto the real socket
   manager the server peer uses, off the online tunnel */
static void CmdRealNet(Resp *r) {
    uint64_t client = *(uint64_t *)ImgAddr(RVA_CLIENT_PTR);
    if (!client || !CanRead((void *)client, 0x200)) {
        RAppend(r, "no client\n");
        return;
    }
    uint64_t conn = *(uint64_t *)(client + CLIENT_CONN);
    if (!conn || !CanRead((void *)conn, 0x110)) {
        RAppend(r, "no connection object\n");
        return;
    }
    uint64_t s = FindServer(r, NULL);
    if (!s) return;
    uint64_t peer = *(uint64_t *)(s + SERVER_PEER);
    if (!peer || !CanRead((void *)peer, 0x4500)) {
        RAppend(r, "no server peer\n");
        return;
    }
    uint64_t mgr = *(uint64_t *)(peer + PEER_SOCKMGR);
    if (!mgr || !CanRead((void *)mgr, 0x40)) {
        RAppend(r, "no socket manager on peer\n");
        return;
    }
    uint64_t old = *(uint64_t *)(conn + CONN_SOCKMGR);
    RAppend(r, "conn %p old mgr %p vt %p\n", (void *)conn, (void *)old,
            old ? *(void **)old : NULL);
    *(uint64_t *)(conn + CONN_SOCKMGR) = mgr;
    PLog("realnet conn %p mgr %p", (void *)conn, (void *)mgr);
    RAppend(r, "seeded real mgr %p vt %p\n", (void *)mgr, *(void **)mgr);
}

static void CmdHostLocal(Resp *r, const char *line);

/* the server we unhooked from the client's creator */
static uint64_t g_detached;

/* detach: keep the running server, free the creator slot
   so the client can go build its own menu server again */
static void CmdDetach(Resp *r) {
    uint64_t creator = 0;
    uint64_t s = FindServer(r, &creator);
    if (!s) return;
    uint64_t eng = *(uint64_t *)(s + 0xc0);
    if (eng && CanRead((void *)eng, 0x3980)) {
        int st = *(int32_t *)(eng + 0x3978);
        if (st != 7) {
            RAppend(r, "loader state %d, wait for 7 before detaching\n", st);
            return;
        }
    }
    g_detached = s;
    ShowServer(r, s);
    *(uint64_t *)(creator + 0x100) = 0;
    PLog("detached server %p from creator %p", (void *)s, (void *)creator);
    RAppend(r, "detached %p, creator slot cleared\n", (void *)s);
    RAppend(r, "send the client home now, the server keeps running\n");
}

/* dstate: the detached server, which FindServer can no longer see */
static void CmdDState(Resp *r) {
    if (!g_detached) { RAppend(r, "nothing detached\n"); return; }
    uint64_t s = g_detached;
    if (!CanRead((void *)s, 0x190)) {
        RAppend(r, "detached %p unreadable, it was freed\n", (void *)s);
        return;
    }
    ShowServer(r, s);
    uint64_t peer = *(uint64_t *)(s + SERVER_PEER);
    if (peer && CanRead((void *)peer, 0x4500)) {
        uint64_t sock = *(uint64_t *)(peer + 0x808);
        RAppend(r, "  peer %p socket %p arms %02x%02x\n", (void *)peer,
                (void *)sock, *(uint8_t *)(peer + 0x820),
                *(uint8_t *)(peer + 0x821));
        if (sock && CanRead((void *)sock, 0xe0)) {
            uint8_t *sa = (uint8_t *)(sock + 0xd0);
            RAppend(r, "  bound %u.%u.%u.%u:%u handle %u\n", sa[4], sa[5],
                    sa[6], sa[7], (unsigned)((sa[2] << 8) | sa[3]),
                    *(uint32_t *)(sock + 0xc8));
        }
    }
}

/* dedicated [lvl] [mode]: host it and make it unkillable */
static void CmdDedicated(Resp *r, const char *line) {
    char lvl[256] = {0}, mode[96] = {0};
    sscanf(line, "%*s %255s %95s", lvl, mode);
    char buf[420];
    snprintf(buf, sizeof(buf), "hostlocal %s %s retail",
             lvl[0] ? lvl
                    : "Game/Levels/MP/MP_Kaleidoscope/MP_Kaleidoscope",
             mode[0] ? mode : "Conquest0;OverallGameMode=StandAlone");
    CmdHostLocal(r, buf);
    /* keepalive must wait until the new server exists,
       else it blocks the old one from being replaced */
    RAppend(r, "hosted; run keepalive once the level is up\n");
}
