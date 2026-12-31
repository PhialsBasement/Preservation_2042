/* ---- the config event ----
   the server persistence module subscribes to aux slot +0x30
   and expects the Blaze client config as a string to string
   hash map. the client side of this same process already
   receives that map at login, so we subscribe to that event,
   keep a copy made with EA's copy ctor, and replay it to the
   server modules through EA's own fire loop */
#define RVA_EVT_PUSH     0xad7190
#define RVA_EVT_BEGIN    0xa471c0
#define RVA_EVT_COMPACT  0xa460a0
#define RVA_CFGMAP_COPY  0xb51780
#define RVA_CFGMAP_DTOR  0xc2530d0
#define CFG_EVT_SLOT     6

typedef void (__attribute__((ms_abi)) *EvtPushFn)(void *, void *);
typedef void (__attribute__((ms_abi)) *EvtBeginFn)(void *);
typedef void *(__attribute__((ms_abi)) *EvtCompactFn)(void *, void *,
                                                     void *);
typedef char (__attribute__((ms_abi)) *EvtInvokeFn)(void *, void *);
typedef void (__attribute__((ms_abi)) *EvtMgrFn)(void *, void *, int);
typedef void *(__attribute__((ms_abi)) *MapCopyFn)(void *, void *);
typedef void (__attribute__((ms_abi)) *MapDtorFn)(void *);

static uint64_t g_cfgPayload[8];
static int g_cfgHave, g_cfgFired;
static uint64_t g_cfgSeen, g_cfgSource;

/* the functor's local storage is two words. ours holds no
   state, so copy and move are plain byte copies */
static void __attribute__((ms_abi)) CfgMgr(void *to, void *from, int op) {
    if ((op == 1 || op == 2) && to && from) memcpy(to, from, 16);
}

/* invoked as (payload, entry). returns whether we stay
   subscribed, which is always */
static char __attribute__((ms_abi)) CfgCaptureInvoke(void *payload,
                                                     void *entry) {
    (void)entry;
    g_cfgSeen++;
    if (!payload || !CanReadNow(payload, 0x38)) return 1;
    if (g_cfgHave)
        ((MapDtorFn)ImgAddr(RVA_CFGMAP_DTOR))(g_cfgPayload);
    memset(g_cfgPayload, 0, sizeof g_cfgPayload);
    ((MapCopyFn)ImgAddr(RVA_CFGMAP_COPY))(g_cfgPayload, payload);
    *((uint8_t *)g_cfgPayload + 0x30) = *((uint8_t *)payload + 0x30);
    g_cfgHave = 1;
    g_cfgFired = 0;
    PLog("cfg: captured config map, %u entries, valid %u",
         *(uint32_t *)((char *)g_cfgPayload + 0x14),
         *((uint8_t *)payload + 0x30));
    return 1;
}

/* subscribe the way FUN_141B52A60 does: lock the event, push
   a {storage, storage, mgr, invoke} entry onto its pending
   list, unlock */
static int CfgSubscribe(uint64_t evt) {
    if (!evt || !CanReadNow((void *)evt, 0x68)) return 0;
    uint64_t entry[4];
    entry[0] = 0;
    entry[1] = 0;
    entry[2] = (uint64_t)&CfgMgr;
    entry[3] = (uint64_t)&CfgCaptureInvoke;
    EnterCriticalSection((CRITICAL_SECTION *)(evt + 0x40));
    ((EvtPushFn)ImgAddr(RVA_EVT_PUSH))((void *)(evt + 0x20), entry);
    LeaveCriticalSection((CRITICAL_SECTION *)(evt + 0x40));
    g_cfgSource = evt;
    PLog("cfg: subscribed to event %p", (void *)evt);
    return 1;
}

/* FUN_140A4AD40 with the payload in place of its flag: merge
   the pending list, invoke each entry, compact the dead */
static void CfgFireEvent(uint64_t *evt, void *payload) {
    ((EvtBeginFn)ImgAddr(RVA_EVT_BEGIN))(evt);
    uint64_t cur = evt[0], end = evt[1];
    while (cur != end) {
        EvtInvokeFn go = *(EvtInvokeFn *)(cur + 0x18);
        if (!go || !go(payload, (void *)cur)) break;
        cur += 0x20;
    }
    if (cur != end) {
        uint64_t keep = cur;
        for (uint64_t n = cur + 0x20; n != end; n += 0x20) {
            EvtInvokeFn go = *(EvtInvokeFn *)(n + 0x18);
            if (!go || !go(payload, (void *)n)) continue;
            if (keep != n) {
                EvtMgrFn km = *(EvtMgrFn *)(keep + 0x10);
                EvtMgrFn nm = *(EvtMgrFn *)(n + 0x10);
                if (km) km((void *)keep, NULL, 0);
                if (nm) nm((void *)keep, (void *)n, 2);
                *(uint64_t *)(keep + 0x10) = *(uint64_t *)(n + 0x10);
                *(uint64_t *)(keep + 0x18) = *(uint64_t *)(n + 0x18);
                *(uint64_t *)(n + 0x10) = 0;
                *(uint64_t *)(n + 0x18) = (uint64_t)ImgAddr(RVA_RET0);
            }
            keep += 0x20;
        }
        cur = keep;
    }
    ((EvtCompactFn)ImgAddr(RVA_EVT_COMPACT))(evt, (void *)cur, (void *)end);
}

static int CfgSubscribers(uint64_t *evt) {
    return (int)((evt[1] - evt[0]) / 0x20 + (evt[5] - evt[4]) / 0x20);
}

/* the client side online services object, found by its
   vtable the way the rank service is. its config event pointer
   sits at +0x2a8 and the EADP hub service at +0xa0 */
#define RVA_ONLINESVC_VT   0x48ea7a0
#define ONLINESVC_CFGEVT   0x2a8
#define ONLINESVC_HUBSVC   0xa0
static uint64_t g_cfgOwner;
static DWORD g_cfgLastScan;
#define CFG_PAGE 0x1000

static uint64_t CfgFindOwner(void) {
    if (g_cfgOwner) return g_cfgOwner;
    uint64_t want = (uint64_t)ImgAddr(RVA_ONLINESVC_VT);
    MEMORY_BASIC_INFORMATION mbi;
    uint8_t *p = 0;
    while (VirtualQuery(p, &mbi, sizeof mbi) == sizeof mbi) {
        uint8_t *next = (uint8_t *)mbi.BaseAddress + mbi.RegionSize;
        /* a region is only committed until another thread frees
           it, and this runs while the game is still carving up
           its address space, so every page is checked again
           immediately before it is read rather than trusting the
           one query for the whole region */
        if (mbi.State == MEM_COMMIT &&
            (mbi.Protect == PAGE_READWRITE ||
             mbi.Protect == PAGE_EXECUTE_READWRITE) &&
            mbi.RegionSize <= 0x40000000) {
            uint8_t *page = (uint8_t *)mbi.BaseAddress;
            for (; page + CFG_PAGE <= next; page += CFG_PAGE) {
                MEMORY_BASIC_INFORMATION now;
                if (VirtualQuery(page, &now, sizeof now) != sizeof now)
                    break;
                if (now.State != MEM_COMMIT) continue;
                if (now.Protect & (PAGE_GUARD | PAGE_NOACCESS)) continue;
                if (now.Protect != PAGE_READWRITE &&
                    now.Protect != PAGE_EXECUTE_READWRITE) continue;
                uint64_t *scan = (uint64_t *)page;
                for (size_t i = 0; i < CFG_PAGE / 8; i++) {
                    if (scan[i] != want) continue;
                    uint64_t *at = &scan[i];
                    /* the fields sit far past the vtable and may
                       land on another page, so each is checked */
                    if (!CanReadNow(at, ONLINESVC_CFGEVT + 8)) continue;
                    uint64_t evt = at[ONLINESVC_CFGEVT / 8];
                    uint64_t hub = at[ONLINESVC_HUBSVC / 8];
                    if (!evt || !hub) continue;
                    if (!CanReadNow((void *)evt, 0x68)) continue;
                    if (!CanReadNow((void *)hub, 8)) continue;
                    g_cfgOwner = (uint64_t)at;
                    PLog("cfg: online services %p, config event %p, "
                         "hub svc %p", (void *)g_cfgOwner, (void *)evt,
                         (void *)hub);
                    return g_cfgOwner;
                }
            }
        }
        if (next <= p) break;
        p = next;
    }
    return 0;
}

/* subscribe as soon as the object exists, which is before the
   server hub logs in and fetches its config */
static void CfgAutoSubscribe(void) {
    if (g_cfgSource || !g_dsIsChild) return;
    /* the object appears during the server hub's login and
       the config fetch follows within a second, so look on
       every tick until the copy has parked */
    DWORD now = GetTickCount();
    DWORD gap = (g_dsState < DS_PARKED) ? 0 : 1000;
    if (now - g_cfgLastScan < gap) return;
    g_cfgLastScan = now;
    if (!CfgFindOwner()) return;
    CfgSubscribe(*(uint64_t *)(g_cfgOwner + ONLINESVC_CFGEVT));
}

/* game thread: once the server persistence module has
   subscribed to slot +0x30 and a config map is held, replay */
/* every level builds new modules that subscribe afresh, and the
   stats module needs the category from this config before its
   first load or its provider raises 139002 and the whole player
   load fails. so the replay is per level reset, not per process */
static LONG g_cfgFiredSeq = -1;
static void CfgFireTick(void) {
    CfgAutoSubscribe();
    if (!g_cfgHave || !g_evtReady) return;
    /* keyed on the event generation, so the replay waits for
       the rebuilt events and the new level's subscriber rather
       than firing at the old node the reset is about to drop */
    if (!g_evtRebuild) {
        if (g_cfgFired) return;
    } else {
        if (g_evtGen != g_dsResetSeq) return;
        if (g_cfgFired && g_cfgFiredSeq == g_evtGen) return;
    }
    uint64_t *evt = g_evt[CFG_EVT_SLOT];
    if (CfgSubscribers(evt) == 0) return;
    PLog("cfg: firing config event to %d subscriber(s), level reset %ld",
         CfgSubscribers(evt), (long)g_evtGen);
    CfgFireEvent(evt, g_cfgPayload);
    g_cfgFired = 1;
    g_cfgFiredSeq = g_evtGen;
}

static void CmdCfgEvt(Resp *r, const char *line) {
    char as[32] = {0}, bs[32] = {0};
    sscanf(line, "%*s %31s %31s", as, bs);
    if (strcmp(as, "src") == 0 && bs[0]) {
        RAppend(r, CfgSubscribe(ParseHex(bs)) ? "subscribed\n"
                                              : "event unreadable\n");
        return;
    }
    if (strcmp(as, "fire") == 0) {
        g_cfgFired = 0;
        CfgFireTick();
        RAppend(r, "fired=%d\n", g_cfgFired);
        return;
    }
    RAppend(r, "source %p seen %llu have %d fired %d entries %u\n",
            (void *)g_cfgSource, (unsigned long long)g_cfgSeen,
            g_cfgHave, g_cfgFired,
            g_cfgHave ? *(uint32_t *)((char *)g_cfgPayload + 0x14) : 0);
    if (g_evtReady)
        for (int i = 0; i < 16; i++)
            if (CfgSubscribers(g_evt[i]))
                RAppend(r, "  aux +0x%02x event %p subscribers %d\n",
                        i * 8, (void *)g_evt[i], CfgSubscribers(g_evt[i]));
    RAppend(r, "usage: cfgevt [src <event> | fire]\n");
}

/* true only for the rank and stats gates. everything else is
   answered by the engine, which keeps nine other subsystems on
   their offline providers */
/* every facade isOnline gate in FUN_141990430, found by
   scanning for ff 50 08 followed by test al,al. rank is
   index 5, stats index 7 */
static const uint32_t FG_GATES[11] = {
    0x1990b42, 0x1990d45, 0x1990edc, 0x1990ff6, 0x19910c2,
    0x199124e, 0x19913b1, 0x1991701, 0x1991ab1, 0x1991e59,
    0x1992150,
};
static int g_fgAll;
/* gate 1 is the server network service, the server to client
   notifications: level ups and awards ride on it */
static uint32_t g_fgMask = (1u << 0) | (1u << 1) | (1u << 5) | (1u << 6) |
                           (1u << 7);
static uint64_t g_fgGateHits[11];

/* every isOnline caller outside the eleven, so a subsystem
   gated somewhere else (the persistence stream manager, for
   one) shows up in gw output instead of staying invisible */
#define FG_OTHERS 24
static uint64_t g_fgOtherRa[FG_OTHERS], g_fgOtherHits[FG_OTHERS];
static int g_fgOtherCount;

static char __attribute__((ms_abi)) FgIsOnline(void *self) {
    uint64_t ra = (uint64_t)__builtin_return_address(0);
    for (int i = 0; i < 11; i++) {
        if (ra != (uint64_t)ImgAddr(FG_GATES[i])) continue;
        if (g_fgAll || (g_fgMask >> i) & 1u) {
            g_fgGateHits[i]++;
            g_fgOnlineHits++;
            return 1;
        }
        g_fgOfflineHits++;
        return ((FgOrigOnline)ImgAddr(RVA_ISONLINE))(self);
    }
    int k;
    for (k = 0; k < g_fgOtherCount; k++)
        if (g_fgOtherRa[k] == ra) break;
    if (k == g_fgOtherCount && k < FG_OTHERS) {
        g_fgOtherRa[k] = ra;
        g_fgOtherCount = k + 1;
        PLog("gw: isOnline asked from %p, outside the eleven gates",
             (void *)ra);
    }
    if (k < FG_OTHERS) g_fgOtherHits[k]++;
    g_fgOfflineHits++;
    return ((FgOrigOnline)ImgAddr(RVA_ISONLINE))(self);
}

static void *__attribute__((ms_abi)) FgGetStub(void *self) {
    (void)self;
    return g_fgObj;
}

static void *__attribute__((ms_abi)) FgGetAux(void *self) {
    (void)self;
    return g_auxObj;
}
