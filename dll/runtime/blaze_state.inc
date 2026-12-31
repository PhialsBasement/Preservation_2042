/* ---- dedicated Blaze server: EA's lifecycle, ported ---- */

#define RVA_HUB_INIT_THUNK  0x1137870
#define RVA_HUB_INIT_REAL   0xa8239e0
#define RVA_AUTHCODE_THUNK  0x11f84c0
#define RVA_AUTHCODE_REAL   0xaf3d150
#define RVA_TRUSTED_STATE   0x11f8a30
#define RVA_ALLOC_GET       0xa816490
#define RVA_GM_MEMGROUP     0x5cbe5e2
#define RVA_ROLEINFO_NEW    0x11950b0
#define RVA_JOINDATA_NEW    0x1194160
#define RVA_GM_CREATEGAME   0x1155680
#define RVA_VEC_PUSH        0x1139cf0
#define RVA_GAME_INITDONE   0x115d6f0
#define RVA_GAME_START      0x116da50
#define RVA_GAME_TOPOOL     0x116b200
#define RVA_HUB_IDLE        0x11369e0
#define RVA_GM_CREATEAPI    0x11552e0
#define API_ADAPTER         0x38
#define API_PARAMS_COPY     0x40
#define API_PARAMS_SIZE     0x38
/* Blaze::BlazeNetworkAdapter::ConnApiAdapter(config) */
#define RVA_ADAPTER_CTOR    0xad1dc10
#define ADAPTER_SIZE        0x2a0
#define ADAPTER_CONFIG      0x1f0
#define ADAPTER_CFG_SIZE    0x38
#define CFG_DEMANGLER       0x10
#define CFG_VOIP            0x11
#define RVA_CONN_CONNECT    0xace2670
#define RVA_ALLOC_TABLE     0x5cbe240
/* DirtySockSocketManager: what EA's server fed the engine so it
   read the tunnel's game links instead of a raw socket */
#define RVA_DSSM_CTOR       0x2a787d0
#define RVA_DSSM_ADDAPI     0x2a7c740
#define RVA_DSSM_SETHANDLE  0x2a7cc70
#define RVA_DSSM_ADDCONN    0x2a79220
#define RVA_CONNAPI_LIST    0xd3e2e0
#define RVA_ADAPTER_CONNAPI 0x11c8cb0
/* readFromSockets: drains each game link into the manager's
   packet queue. EA's server called it every update; nothing in
   the client exe drives it for a manager it did not create */
#define RVA_DSSM_PUMP       0x2a7b410
/* ISocketManager::listen on the DirtySock manager: a virtual
   socket that reads the manager's queue. the peer reads and
   replies through its socket, so it gets this one */
#define RVA_DSSM_LISTEN     0x2a79a50
#define PEER_SOCKET         0x808
#define RVA_ARENA_CLIENT    0x5d64c80
#define DSSM_SIZE           0x1c0
#define DSSM_PACKET         0x4b0
#define GAME_MESH           0x3d0
#define CONNAPI_CLIENTS_AT  8
#define CONNAPI_CLIENT_SIZE 0x198
#define SOCKADDR_SIZE       0x48
#define SOCKADDR_KIND       0x40
#define SOCKADDR_BLAZE      0x10

#define HUB_INIT_COPY       0x28c
#define INIT_SIZE           0x4c8
#define HUB_CONNMGR         0x768
#define HUB_LOGINMGRS       0x770
#define CONNMGR_READY       0x1954
#define LM_TRUSTED_SLOT     10
#define INIT_CLIENTTYPE     0x2a8
#define CLIENT_DEDICATED    2
/* InitParameters.GamePort: the port the SDK binds the tunnel
   to. the client holds 3659 on this machine, so the server
   copy needs one of its own; BF2042_GAME_PORT overrides */
#define INIT_GAMEPORT       0x2b4
#define DS_DEFAULT_GAMEPORT 25201

/* the tunnel port a spawned player takes is set in the shim, at
   the bind itself. patching the parameter block was tried here
   and was the wrong site twice over */
#define ADAPTER_TUNNEL      0x230
#define ADAPTER_NETCOUNT    0x25c
#define HUB_GMAPI           0x60
#define HUB_USERMGR         0x798

/* armed as soon as the server hub exists, so the patches are
   in place before the module manager builds its providers.
   typing them by hand every launch kept going wrong */
static void PersistArmServices(uint64_t hub);
static void PersistArmFacade(uint32_t mask);
static int  g_persistAuto = 1;
/* gate k builds one module: 0 inventory, 4 xp modifiers,
   5 rank, 6 quests, 7 stats, 8 dog tags, 9 player service,
   10 the coordinator whose config sets the stat category */
#define PERSIST_MASK ((1u << 0) | (1u << 1) | (1u << 5) | (1u << 6) | \
                      (1u << 7) | (1u << 9) | (1u << 10))
#define USERMGR_LOCALS      0x318
#define GAME_STATE          0x2c
#define GAME_ATTR_BEGIN     0x200
#define GAME_DSTR_BEGIN     0x248
#define GAME_LISTENERS      0x400
#define ATTR_STRIDE         0x30
#define ATTR_VALUE          0x18
#define PARAMS_SIZE         0x300
#define ROLEINFO_AT         0x208
#define GS_PRE_GAME         0x82
#define LOADER_DONE         7

typedef uint64_t (*HubInitFn)(void *out, uint8_t *params, void *a3,
                              void *a4, void *a5, void *a6, void *a7);
typedef void (*TrustedFn)(void *state, const char *token,
                          const char *id, const char *type);
typedef void (*AuthCodeFn)(void *state, const char *code,
                           const char *product, uint64_t x);
typedef void *(*AllocGetFn)(uint32_t group);
typedef void *(*TdfNewFn)(void *alloc, const char *name, void *mem);
typedef uint32_t *(*CreateGameFn)(void *api, uint32_t *job, void *params,
                                  void *joinData, void *functor);
typedef void (*VecPushFn)(void *vec, void *item);
typedef uint32_t *(*GameVerbFn)(void *game, uint32_t *job, void *functor);
typedef void (*HubIdleFn)(uint64_t hub);
typedef void (*CreateApiFn)(uint64_t hub, void *params, void *a3, void *a4);
typedef void *(*AdapterCtorFn)(void *mem, const void *config);
typedef void *(*AllocFn)(void *alloc, uint64_t size, uint64_t a3, uint32_t f);
typedef uint64_t (*BlazeConnectFn)(uint64_t connMgr, void *functor,
                                   uint8_t silent);
typedef void *(*DssmCtorFn)(void *mem, uint64_t arena, uint32_t packet);
typedef void (*DssmAddApiFn)(void *mgr, void *connApi);
typedef void (*DssmSetHandleFn)(void *mgr, uint64_t gameId);
typedef void (*DssmAddConnFn)(void *mgr, void *addr, void *connApi,
                              void *client);
typedef void *(*ConnApiListFn)(void *connApi);
typedef void (*DssmPumpFn)(void *mgr);
typedef void *(*DssmListenFn)(void *mgr, const char *name, uint8_t block);
typedef void *(*AdapterConnApiFn)(uint64_t adapter, uint64_t mesh);

typedef struct { void *invoke; void *obj; void *fn; uint64_t adj; } Functor;

enum { DS_OFF, DS_WAIT_CLIENT, DS_INIT_HUB, DS_CREATE_API, DS_CONNECT,
       DS_WAIT_CONNECT, DS_LOGIN, DS_WAIT_LOGIN, DS_CREATE, DS_WAIT_CREATE,
       DS_PARK, DS_PARKED, DS_LOAD, DS_LOADING, DS_INIT_SENT, DS_LIVE };
static const char *DS_NAMES[] = {
    "off", "wait-client", "init-hub", "create-api", "connect",
    "wait-connect", "login", "wait-login", "create", "wait-create",
    "park", "parked", "load", "loading", "init-sent", "live" };

/* the client's own hub is left alone; the server gets its own */
static volatile uint64_t g_dsClientHub;
static volatile uint64_t g_dsHub, g_dsGame;
static uint8_t g_dsInit[INIT_SIZE];
static volatile int g_dsResetPending;
/* where this instance serves admins, announced so a backend
   driving several servers can tell them apart */
static int g_adminPort;
static volatile LONG g_dsDestroyed;
/* the last outbound Blaze game manager frames, kept so a
   destroyGame the game issues can be read in context */
static struct { uint16_t cmd, len; uint8_t body[64]; } g_dsOutRing[6];
static int g_dsOutHead;
static volatile uint32_t g_dsLastErr;
static char g_dsName[64] = "kin-server-blaze";
static int g_dsGamePort = DS_DEFAULT_GAMEPORT;
/* the server's DirtySock socket manager and what it is wired to */
static void *g_dsSockMgr, *g_dsOldSockMgr, *g_dsConnApi;
static int g_dsLinksWired;
static char g_dsLevel[256], g_dsIncl[192];
static uint8_t g_dsParams[PARAMS_SIZE];
static void *g_dsJoinData;
static void *g_dsListenerVt[64];
static void *g_dsListenerObj[1] = { g_dsListenerVt };
static void *g_dsListener = g_dsListenerObj;
static const char g_dsEmpty[1] = "";
static int g_dsLoginHooked;

static uint64_t __attribute__((ms_abi)) DsNoop(void) { return 0; }

static void __attribute__((ms_abi)) DsOnPreGame(void *s, uint64_t g) {
    (void)s; PLog("blaze: onPreGame game %p", (void *)g);
}
static void __attribute__((ms_abi)) DsOnStarted(void *s, uint64_t g) {
    (void)s; PLog("blaze: onGameStarted game %p", (void *)g);
}
static void __attribute__((ms_abi)) DsOnEnded(void *s, uint64_t g) {
    (void)s; PLog("blaze: onGameEnded game %p", (void *)g);
}
static void __attribute__((ms_abi)) DsOnPool(void *s, uint64_t g) {
    (void)s; PLog("blaze: onReturnDServerToPool game %p", (void *)g);
}
/* counts level resets. the fake persistence events are rebuilt
   on the first subscription of each new level, once the old
   level's modules and their nodes are gone */
static volatile LONG g_dsResetSeq;
static void __attribute__((ms_abi)) DsOnReset(void *s, uint64_t g) {
    (void)s;
    PLog("blaze: onGameReset game %p", (void *)g);
    g_dsGame = g;
    g_dsResetPending = 1;
    InterlockedIncrement(&g_dsResetSeq);
}

/* native Windows reached createGame 17 ms after the login, before
   the hub had sent its network info, and the SDK refused it
   locally (err 80190000, never on the wire). Wine was slow enough
   to hide the race. createGame now waits a settle after the
   login, and a refusal is retried rather than ending the copy */
#define DS_CREATE_SETTLE_MS 2000
#define DS_CREATE_RETRY_MS  3000
#define DS_CREATE_RETRIES   10
static volatile DWORD g_dsCreateAt;
static int g_dsCreateRetries;

static void __attribute__((ms_abi))
DsCreateGameCb(Functor *f, uint32_t err, uint32_t job, uint64_t game) {
    (void)f;
    PLog("blaze: createGame cb err=%08x job=%u game=%p",
         err, job, (void *)game);
    g_dsLastErr = err;
    if (err || !game) {
        if (g_dsCreateRetries < DS_CREATE_RETRIES) {
            g_dsCreateRetries++;
            g_dsCreateAt = GetTickCount() + DS_CREATE_RETRY_MS;
            PLog("blaze: createGame refused, retry %d of %d in %d ms",
                 g_dsCreateRetries, DS_CREATE_RETRIES, DS_CREATE_RETRY_MS);
            g_dsState = DS_CREATE;
            return;
        }
        PLog("blaze: createGame refused %d times, stop", g_dsCreateRetries);
        g_dsState = DS_OFF;
        return;
    }
    g_dsCreateRetries = 0;
    g_dsGame = game;
    ((VecPushFn)ImgAddr(RVA_VEC_PUSH))((void *)(game + GAME_LISTENERS),
                                       &g_dsListener);
    PLog("blaze: listener added, game state %d", *(int *)(game + GAME_STATE));
    g_dsState = DS_PARK;
}

/* the game thread that runs the tick, and how often it ran */
static volatile DWORD g_dsTickTid;
static volatile uint64_t g_dsTicks;
static volatile int g_dsWatchFired;
