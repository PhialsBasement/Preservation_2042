
/* auto-arm both ProtoSSL capture points once the code is present */
#define SEND_RVA 0x1D90FCA
#define RECV_RVA 0xCEBD9CD
static const uint8_t SEND_SIG[4] = { 0x48, 0x8D, 0x0C, 0x2B };
static const uint8_t RECV_SIG[6] = { 0x89, 0xC2, 0x48, 0x8B, 0xB4, 0x24 };

/* game UDP. out: send(sock, addr, buf=r8, len=r9d).
   in: receive pump, rdx = buffer, esi = byte count. */
#define UDPOUT_RVA 0xB8F8B00
#define UDPIN_RVA  0x2A3213C
static const uint8_t UDPOUT_SIG[5] = { 0x40, 0x53, 0x55, 0x56, 0x57 };
static const uint8_t UDPIN_SIG[5]  = { 0x48, 0x8D, 0x9F, 0x18, 0x08 };
/* DirtySock socket send, above the tunnel: game packets in
   the clear. (sock=rcx, addr=rdx, buf=r8, len=r9d), dir 6 */
#define GAMEOUT_RVA 0x2A7CB20
static const uint8_t GAMEOUT_SIG[5] = { 0x40, 0x55, 0x56, 0x57, 0x41 };
/* game link read loop head, once per received packet: the
   packet sits at rsp+0x50 (size +0x58, data +0x5c), dir 7 */
#define GAMEIN_RVA 0x2A7B4C0
static const uint8_t GAMEIN_SIG[6] = { 0xFF, 0x85, 0x44, 0x01, 0x00, 0x00 };

static void ArmHook(uint64_t site, int stolen, int ptrReg,
                    int lenReg, int typeReg, int connReg, uint32_t dir) {
    char line[80];
    snprintf(line, sizeof(line), "x %llx %d",
             (unsigned long long)site, stolen);
    Resp rr; RInit(&rr);
    AcquireSRWLockExclusive(&g_hkLock);
    g_hkCap = 1;
    g_hkPtrReg = ptrReg; g_hkLenReg = lenReg; g_hkTypeReg = typeReg;
    g_hkConnReg = connReg;
    g_hkDir = dir;
    BuildHook(&rr, line);
    ReleaseSRWLockExclusive(&g_hkLock);
    PLog("autohook dir=%u: %.*s", dir, rr.len, rr.buf);
    RFree(&rr);
}

/* stack snapshot rsp..rsp+len at a site, as stackcap does */
static void ArmStackHook(uint64_t site, int stolen, uint32_t len,
                         uint32_t dir) {
    char line[80];
    snprintf(line, sizeof(line), "stackcap %llx %d",
             (unsigned long long)site, stolen);
    Resp rr; RInit(&rr);
    AcquireSRWLockExclusive(&g_hkLock);
    g_hkPtrReg = 4; g_hkTypeReg = 2; g_hkConnReg = 3;
    g_hkDir = dir; g_hkStackLen = len;
    g_hkCap = 1; g_hkRegCap = 0;
    BuildHook(&rr, line);
    g_hkStackLen = 0;
    ReleaseSRWLockExclusive(&g_hkLock);
    PLog("autohook dir=%u: %.*s", dir, rr.len, rr.buf);
    RFree(&rr);
}

/* passive register capture; hookinfo shows calls and regs */
static void ArmRegHook(uint64_t site, int stolen, uint32_t id) {
    char line[80];
    snprintf(line, sizeof(line), "regcap %llx %d",
             (unsigned long long)site, stolen);
    Resp rr; RInit(&rr);
    AcquireSRWLockExclusive(&g_hkLock);
    g_hkDir = id; g_hkCap = 1; g_hkRegCap = 1;
    BuildHook(&rr, line);
    g_hkRegCap = 0;
    ReleaseSRWLockExclusive(&g_hkLock);
    PLog("diag hook %u: %.*s", id, rr.len, rr.buf);
    RFree(&rr);
}

typedef struct { uint32_t rva; int stolen; const char *sig; } DiagSite;

/* player: why the client leaves. copy: which connection
   state it idles in. passive, armed once the role is known */
static void DsArmDiagnostics(int child) {
    static const DiagSite player[] = {
        {0x2594390, 10, "48895c2410574883ec20"},
        {0xed5a6c0, 12, "40574883ec20488b014889cf"},
        {0x2593370, 15, "48895c24084889742410574883ec30"},
    };
    static const DiagSite copy[] = {
        {0x25d34e0, 13, "4889742410574881ecc0000000"},
        {0x25d3160, 10, "48895c2410574883ec20"},
        {0x25d2d80, 13, "40534883ec20f682d0a2000020"},
        {0x25d3270, 10, "48895c2408574883ec20"},
    };
    const DiagSite *s = child ? copy : player;
    int n = child ? 4 : 3;
    RefreshRanges();
    for (int i = 0; i < n; i++) {
        uint8_t want[32];
        int len = ParsePattern(s[i].sig, want, sizeof want);
        uint8_t *at = (uint8_t *)ImgAddr(s[i].rva);
        if (len != s[i].stolen || memcmp(at, want, len) != 0) {
            PLog("diag hook at %p: prologue differs, skipped", at);
            continue;
        }
        ArmRegHook((uint64_t)at, s[i].stolen, 10 + i);
    }
    if (child) QuitSitesArm();
}

/* player: the server sends the match's Arena as the join
   subscribes. the file beside the game is only a fallback, for a
   server that sent nothing while the client still waits for it */
#define RVA_ARENA_JOIN 0xad5350
#define ARENA_PENDING  0x108
#define ARENA_WAIT_MS  5000
static uint64_t g_arenaObj;

/* 1 when the join was answered or asked for nothing, 0 when it
   is still waiting. the client gives up after ten seconds */
static int ArenaDelivered(void) {
    uint64_t obj = g_arenaObj;
    int asked = 0;
    for (int ms = 0; ms < ARENA_WAIT_MS; ms += 50) {
        if (!obj || !DsReadable((void *)obj, ARENA_PENDING + 4)) return 0;
        int waiting = *(volatile uint32_t *)(obj + ARENA_PENDING) & 1;
        if (waiting) asked = 1;
        if (asked && !waiting) {
            PLog("arena: delivered by the server after %d ms", ms);
            return 1;
        }
        if (!asked && ms >= 1000) {
            PLog("arena: nothing pending on %p", (void *)obj);
            return 1;
        }
        Sleep(50);
    }
    PLog("arena: the server sent none, trying the local file");
    return 0;
}

static void ArenaFeedJob(void) {
    static uint8_t buf[ARENA_MAX];
    uint64_t obj = g_arenaObj;
    FILE *f = fopen("bf2042_arena.txt", "r");
    if (!f) { PLog("arena: no bf2042_arena.txt"); return; }
    uint32_t n = ArenaReadHex(f, buf, sizeof buf);
    fclose(f);
    if (!obj || !DsReadable((void *)obj, ARENA_PENDING + 4)) {
        PLog("arena: component %p unreadable", (void *)obj);
        return;
    }
    volatile uint32_t *pend = (uint32_t *)(obj + ARENA_PENDING);
    if (!(*pend & 1)) {
        PLog("arena: nothing pending on %p", (void *)obj);
        return;
    }
    uint64_t sub = obj + 8, vt = *(uint64_t *)sub;
    uint64_t cb = (uint64_t)ImgAddr(RVA_ARENA_CB);
    if (g_morePlayerCb) cb = (uint64_t)(void *)&MorePlayerCb;
    if (!DsReadable((void *)vt, 8) || *(uint64_t *)vt != cb) {
        PLog("arena: subscriber %p callback is not %p", (void *)sub,
             (void *)cb);
        return;
    }
    ((ArenaCbFn)cb)(sub, ARENA_STREAM, buf, n);
    PLog("arena: fed %u bytes to %p, pending now %x", n, (void *)obj,
         *pend);
}

static DWORD WINAPI ArenaFeedThread(LPVOID param) {
    (void)param;
    static const uint8_t sig[9] = {0x40, 0x53, 0x48, 0x83, 0xec, 0x50,
                                   0x48, 0x8b, 0xd9};
    uint8_t *site = (uint8_t *)ImgAddr(RVA_ARENA_JOIN), *stub = NULL;
    for (int i = 0; i < 300 && !stub; i++) {
        RefreshRanges();
        if (!CanRead(site, 9) || memcmp(site, sig, 9) != 0) {
            Sleep(200);
            continue;
        }
        ArmRegHook((uint64_t)site, 9, 20);
        for (int k = 0; k < g_nhooks; k++)
            if (g_hooks[k].addr == (uint64_t)site) stub = g_hooks[k].stub;
        if (!stub) return 0;
    }
    if (!stub) { PLog("arena: join handler never matched"); return 0; }
    MoreInstallPlayer();
    uint64_t seen = 0;
    for (;;) {
        Sleep(100);
        uint64_t calls = *(volatile uint64_t *)(stub + HK_COUNT);
        if (calls == seen) continue;
        seen = calls;
        g_arenaObj = *(volatile uint64_t *)(stub + 0x220);
        PLog("arena: join %llu on component %p", (unsigned long long)calls,
             (void *)g_arenaObj);
        if (ArenaDelivered()) continue;
        static int dumped;
        Resp rr;
        for (int t = 0; t < 20; t++) {
            RInit(&rr);
            int ok = RunOnGameThread(&rr, ArenaFeedJob, 3000);
            PLog("arena: %.*s", rr.len, rr.buf);
            RFree(&rr);
            if (ok) break;
            if (!dumped) {
                dumped = 1;
                PLog("arena: game thread stalled, dumping every thread");
                DumpAllThreads(10);
            }
            Sleep(100);
        }
    }
}

static int CertBypassApply(char *note, size_t notelen);

static DWORD WINAPI AutoHookThread(LPVOID param) {
    (void)param;
    uint64_t s = (uint64_t)g_imageBase + SEND_RVA;
    uint64_t r = (uint64_t)g_imageBase + RECV_RVA;
    char cv[8];
    (void)cv;
    int wantCert = CfgOn("BF2042_CERTBYPASS");
    uint64_t uo = (uint64_t)g_imageBase + UDPOUT_RVA;
    uint64_t ui = (uint64_t)g_imageBase + UDPIN_RVA;
    char uv[8];
    (void)uv;
    int wantUdp = CfgOn("BF2042_UDPCAP");
    int uodone = !wantUdp, uidone = !wantUdp;
    int sdone = 0, rdone = 0, cdone = !wantCert;
    uint64_t go = (uint64_t)g_imageBase + GAMEOUT_RVA;
    /* on unless BF2042_GAMECAP=0 */
    char gv[8] = {0};
    CfgGet("BF2042_GAMECAP", gv, sizeof(gv));
    int godone = gv[0] == '0';
    /* incoming game packets; on unless BF2042_RECVCAP=0 */
    uint64_t gi = (uint64_t)g_imageBase + GAMEIN_RVA;
    char rv[8] = {0};
    CfgGet("BF2042_RECVCAP", rv, sizeof(rv));
    int gidone = rv[0] == '0';
    /* the capture sites are Kingston's; on Glacier only the
       certificate bypass ports, so the rest stays unarmed */
    if (TitleIsGlacier())
        sdone = rdone = uodone = uidone = godone = gidone = 1;
    for (int i = 0; i < 300 && (!sdone || !rdone || !cdone || !uodone ||
                                !uidone || !godone || !gidone); i++) {
        RefreshRanges();
        if (!godone && CanRead((void *)go, 13) &&
            memcmp((void *)go, GAMEOUT_SIG, 5) == 0) {
            ArmHook(go, 13, 8, 9, 2, 3, 6);
            godone = 1;
        }
        if (!gidone && CanRead((void *)gi, 6) &&
            memcmp((void *)gi, GAMEIN_SIG, 6) == 0) {
            ArmStackHook(gi, 6, 0x520, 7);
            gidone = 1;
        }
        if (!uodone && CanRead((void *)uo, 8) &&
            memcmp((void *)uo, UDPOUT_SIG, 5) == 0) {
            ArmHook(uo, 7, 8, 9, 2, 3, 4);
            uodone = 1;
        }
        if (!uidone && CanRead((void *)ui, 8) &&
            memcmp((void *)ui, UDPIN_SIG, 5) == 0) {
            ArmHook(ui, 7, 3, 6, 2, 7, 5);
            uidone = 1;
        }
        if (!sdone && CanRead((void *)s, 7) &&
            memcmp((void *)s, SEND_SIG, 4) == 0) {
            ArmHook(s, 7, 12, 15, 14, 7, 0);
            sdone = 1;
        }
        if (!rdone && CanRead((void *)r, 10) &&
            memcmp((void *)r, RECV_SIG, 6) == 0) {
            ArmHook(r, 10, 7, 0, 0, 1, 1);
            rdone = 1;
        }
        if (!cdone) {
            char note[160];
            if (CertBypassApply(note, sizeof(note))) {
                PLog("autocert: %s", note);
                cdone = 1;
            }
        }
        Sleep(1000);
    }
    PLog("autohook done: send=%d recv=%d cert=%d", sdone, rdone, cdone);
    return 0;
}
