/* ---- announcer: tell the matchmaker what we are hosting ---- */

#define ANNOUNCE_PORT   25199
#define GAME_PORT       25200
#define RVA_AI_MANAGER  0x5dbb470
#define SRV_LEVEL_PATH  0xa0
#define WORLD_PLAYERMGR 0xa8
#define PM_ROSTER_BEGIN 0xc8
#define PM_ROSTER_END   0xd0
#define AI_ROSTER_BEGIN 0x10
#define AI_ROSTER_END   0x18

static const char ANN_REQUEST[8] = {'B','F','2','0','4','2','Q','1'};
static const char ANN_REPLY[8]   = {'B','F','2','0','4','2','R','1'};

static int g_annPort = ANNOUNCE_PORT;

/* the level this server is running, bare name only */
static void AnnLevel(char *out, size_t max) {
    out[0] = 0;
    uint64_t creator = ServerCreator();
    if (!creator) return;
    uint64_t server = *(uint64_t *)(creator + 0x100);
    if (!server || !CanRead((void *)server, 0x190)) return;
    const char *path = *(const char **)(server + SRV_LEVEL_PATH);
    if (!path || !CanRead(path, 8)) return;
    const char *tail = path;
    for (const char *scan = path; *scan && scan - path < 250; scan++)
        if (*scan == '/') tail = scan + 1;
    lstrcpynA(out, tail, (int)max);
}

static void AnnCounts(int *players, int *capacity, int *bots) {
    *players = *capacity = *bots = 0;
    uint64_t world = *(uint64_t *)ImgAddr(RVA_SERVER_ENGINE);
    if (world && CanRead((void *)world, 0xf0)) {
        uint64_t pm = *(uint64_t *)(world + WORLD_PLAYERMGR);
        if (pm && CanRead((void *)pm, 0x780)) {
            uint64_t begin = *(uint64_t *)(pm + PM_ROSTER_BEGIN);
            uint64_t end = *(uint64_t *)(pm + PM_ROSTER_END);
            if (end >= begin) *players = (int)((end - begin) / 8);
            *capacity = *(int32_t *)(pm + 0x10);
        }
    }
    uint64_t ai = *(uint64_t *)ImgAddr(RVA_AI_MANAGER);
    if (ai && CanRead((void *)ai, 0x20)) {
        uint64_t begin = *(uint64_t *)(ai + AI_ROSTER_BEGIN);
        uint64_t end = *(uint64_t *)(ai + AI_ROSTER_END);
        if (end >= begin) *bots = (int)((end - begin) / 8);
    }
}

static DWORD WINAPI AnnounceThread(LPVOID param) {
    (void)param;
    char env[16] = {0};
    if (CfgGet("BF2042_ANNOUNCE_PORT", env,
                                sizeof(env)) > 0) {
        int p = atoi(env);
        if (p > 0 && p < 65536) g_annPort = p;
    }
    SOCKET udp = socket(AF_INET, SOCK_DGRAM, 0);
    if (udp == INVALID_SOCKET) {
        PLog("announcer: socket failed %d", WSAGetLastError());
        return 1;
    }
    int reuse = 1;
    setsockopt(udp, SOL_SOCKET, SO_REUSEADDR,
               (const char *)&reuse, sizeof(reuse));
    struct sockaddr_in addr;
    memset(&addr, 0, sizeof(addr));
    addr.sin_family = AF_INET;
    addr.sin_addr.s_addr = htonl(INADDR_ANY);
    addr.sin_port = htons((unsigned short)g_annPort);
    if (bind(udp, (struct sockaddr *)&addr, sizeof(addr)) != 0) {
        PLog("announcer: bind :%d failed %d", g_annPort,
             WSAGetLastError());
        closesocket(udp);
        return 1;
    }
    PLog("announcer listening on 0.0.0.0:%d", g_annPort);
    for (;;) {
        char in[64];
        struct sockaddr_in from;
        int fromlen = sizeof(from);
        int got = recvfrom(udp, in, sizeof(in), 0,
                           (struct sockaddr *)&from, &fromlen);
        if (got < (int)(sizeof(ANN_REQUEST) + 8)) continue;
        if (memcmp(in, ANN_REQUEST, sizeof(ANN_REQUEST))) continue;

        char level[96];
        int players, capacity, bots;
        AnnLevel(level, sizeof(level));
        /* silence means no server here, which is what makes the
           matchmaker fall through to standing one up */
        if (!level[0] || !lstrcmpiA(level, "Flow_StartupLevel")) continue;
        AnnCounts(&players, &capacity, &bots);

        char out[512];
        memcpy(out, ANN_REPLY, sizeof(ANN_REPLY));
        memcpy(out + sizeof(ANN_REPLY), in + sizeof(ANN_REQUEST), 8);
        int head = (int)sizeof(ANN_REPLY) + 8;
        /* the admin port and the name go out too, so a backend
           driving several servers knows which one answered and
           where to send it commands */
        int body = wsprintfA(out + head,
                             "port=%d\nlevel=%s\nplayers=%d\n"
                             "capacity=%d\nbots=%d\nadmin=%d\nname=%s\n",
                             g_dsGamePort ? g_dsGamePort : GAME_PORT,
                             level, players, capacity, bots,
                             g_adminPort, g_dsName);
        sendto(udp, out, head + body, 0,
               (struct sockaddr *)&from, fromlen);
    }
}
