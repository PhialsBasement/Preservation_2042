#define RVA_CREATE_SERVER 0x3618c0
#define RVA_STR_ASSIGN    0x91f380
#define RVA_LAYER_APPLY   0x25faad0
#define RVA_LEVEL_ISMP    0x25fe630
#define RVA_LOADER_KICK   0x2571ce0
#define RVA_EMPTY_STR     0x57a1880
#define RVA_EMPTY_ARR     0x4e762f0
#define RVA_SERVER_ENGINE 0x5f22058

typedef void (*CreateServerFn)(uint64_t creator, void *info);
typedef void (*StrAssignFn)(void *str, const char *s, size_t n);
typedef void (*LayerApplyFn)(void *setup, const char *s);
typedef uint8_t (*LevelIsMpFn)(void *levelStr);
typedef void (*LoaderKickFn)(uint64_t server);

static uint8_t g_mkSetup[0x40];
static uint8_t g_mkInfo[0x80];
static char g_mkLvl[256], g_mkIncl[192];
static int g_mkDed;
static volatile uint64_t g_mkOld, g_mkSrv, g_mkEngB, g_mkEngA;
static volatile int g_mkStep;

/* runs on the game thread via RunOnGameThread */
static void MkJob(void) {
    uint64_t client = *(uint64_t *)ImgAddr(RVA_CLIENT_PTR);
    uint64_t creator = *(uint64_t *)(client + 0xe8);
    g_mkOld = *(uint64_t *)(creator + 0x100);
    g_mkEngB = *(uint64_t *)ImgAddr(RVA_SERVER_ENGINE);

    uint64_t emptyStr = ImgAddr(RVA_EMPTY_STR);
    uint64_t emptyArr = ImgAddr(RVA_EMPTY_ARR);
    memset(g_mkSetup, 0, sizeof(g_mkSetup));
    *(uint64_t *)(g_mkSetup + 0x00) = emptyStr;
    *(uint64_t *)(g_mkSetup + 0x08) = emptyStr;
    *(uint64_t *)(g_mkSetup + 0x10) = emptyStr;
    *(uint64_t *)(g_mkSetup + 0x18) = emptyStr;
    *(uint64_t *)(g_mkSetup + 0x20) = emptyArr;
    *(int32_t *)(g_mkSetup + 0x28) = -1;
    ((StrAssignFn)ImgAddr(RVA_STR_ASSIGN))(g_mkSetup + 0x10, g_mkLvl,
                                           strlen(g_mkLvl));
    g_mkStep = 1;
    PLog("mkjob level %s", *(char **)(g_mkSetup + 0x10));
    ((LayerApplyFn)ImgAddr(RVA_LAYER_APPLY))(g_mkSetup, g_mkIncl);
    g_mkStep = 2;
    PLog("mkjob layers %p", *(void **)(g_mkSetup + 0x20));

    memset(g_mkInfo, 0, sizeof(g_mkInfo));
    *(uint64_t *)(g_mkInfo + 0x20) = (uint64_t)g_mkSetup;
    g_mkInfo[0x31] =
        ((LevelIsMpFn)ImgAddr(RVA_LEVEL_ISMP))(g_mkSetup + 0x10);
    g_mkInfo[0x32] = (uint8_t)g_mkDed;
    *(uint64_t *)(g_mkInfo + 0x38) = emptyArr;
    g_mkStep = 3;
    PLog("mkjob create mp=%u ded=%u", g_mkInfo[0x31], g_mkInfo[0x32]);

    ((CreateServerFn)ImgAddr(RVA_CREATE_SERVER))(creator, g_mkInfo);
    g_mkSrv = *(uint64_t *)(creator + 0x100);
    *(uint64_t *)(creator + 0x100) = g_mkOld;
    g_mkEngA = *(uint64_t *)ImgAddr(RVA_SERVER_ENGINE);
    g_mkStep = 4;
    PLog("mkjob made %p menu %p", (void *)g_mkSrv, (void *)g_mkOld);

    if (g_mkSrv && g_mkSrv != g_mkOld) {
        ((LoaderKickFn)ImgAddr(RVA_LOADER_KICK))(g_mkSrv);
        g_mkStep = 5;
        PLog("mkjob kicked loader %p", *(void **)(g_mkSrv + 0xe8));
    }
}

/* mkserver [lvl] [mode] [dedicated]: build a second server
   through creator slot 0, then hand the menu its own back */
static void CmdMkServer(Resp *r, const char *line) {
    char mode[160] = {0}, opt[16] = {0};
    memset(g_mkLvl, 0, sizeof(g_mkLvl));
    sscanf(line, "%*s %255s %159s %15s", g_mkLvl, mode, opt);
    if (!g_mkLvl[0])
        strcpy(g_mkLvl, "Game/Levels/MP/MP_Kaleidoscope/MP_Kaleidoscope");
    if (!mode[0])
        strcpy(g_mkIncl, "GameMode=Conquest0;OverallGameMode=StandAlone");
    else if (strncmp(mode, "GameMode=", 9) == 0)
        snprintf(g_mkIncl, sizeof(g_mkIncl), "%s", mode);
    else
        snprintf(g_mkIncl, sizeof(g_mkIncl), "GameMode=%s", mode);
    g_mkDed = (strcmp(opt, "dedicated") == 0);

    uint64_t client = *(uint64_t *)ImgAddr(RVA_CLIENT_PTR);
    if (!client || !CanRead((void *)client, 0x500)) {
        RAppend(r, "no client\n");
        return;
    }
    uint64_t creator = *(uint64_t *)(client + 0xe8);
    if (!creator || !CanRead((void *)creator, 0x140)) {
        RAppend(r, "no creator\n");
        return;
    }
    RAppend(r, "level %s\ninclusion %s\n", g_mkLvl, g_mkIncl);
    g_mkStep = 0;
    g_mkSrv = 0;
    if (!RunOnGameThread(r, MkJob, 8000)) {
        RAppend(r, "reached step %d\n", g_mkStep);
        return;
    }
    RAppend(r, "menu server %p kept; engine global %p -> %p%s\n",
            (void *)g_mkOld, (void *)g_mkEngB, (void *)g_mkEngA,
            g_mkEngA == g_mkEngB ? "" : "  (CHANGED)");
    uint64_t srv = g_mkSrv;
    if (!srv || srv == g_mkOld || !CanRead((void *)srv, 0x190)) {
        RAppend(r, "create produced nothing usable (step %d)\n", g_mkStep);
        return;
    }
    g_detached = srv;
    RAppend(r, "new server %p\n", (void *)srv);
    ShowServer(r, srv);
    RAppend(r, "loader %p\n", *(void **)(srv + 0xe8));
}

/* the bot hold is defined below, but proxykick arms it */
#define RVA_AISPAWN_SETTINGS 0x5dc80b0
#define AISPAWN_TEAM1        0x20
#define AISPAWN_TEAM2        0x24
static volatile int g_botWant;
static volatile int g_botsOff;
static uint64_t AiSpawnSettings(void);
static int BotFillCount(int most);
