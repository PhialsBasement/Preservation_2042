/* GetStatsRequest, common.stats.types, ctor FUN_143BC32C0 and
   the client getStats descriptor with its typed handler */
#define RVA_GSR_CTOR  0x3bc35b0
#define GSR_SIZE      0xE8
#define RVA_GSR_DESC  0x4fabca8
#define RVA_GSR_VT    0x4fab978

/* ---- hand serialized requests ----
   the write request codecs were stripped from the dedicated
   build. their bodies are authored here and carried by a
   GetStatsRequest object EA constructed: name, allocator and
   destructor stay EA's, only the three size and serialize
   slots of ProtobufMessage are ours. the encoder calls
   getByteSize, then serialize checks getCachedSize and calls
   onSerialize(target), which must return target + size */
#define RAW_MAGIC    0x57415221u
typedef struct RawTail {
    uint32_t magic, len, room, lost;
    uint8_t *body;
} RawTail;
/* a row or a field written on its own first, then nested */
#define RAW_PART(name, size) \
    uint8_t name##Bytes[size]; \
    RawTail name = { 0, 0, size, 0, name##Bytes }
/* the body itself follows, sized by RawRoom */
#define RAW_REQ_SIZE (GSR_SIZE + (uint32_t)sizeof(RawTail))
static uint64_t g_rawMsgVt[6];

static RawTail *RawOf(const void *msg) {
    return (RawTail *)((const char *)msg + GSR_SIZE);
}
static uint64_t __attribute__((ms_abi)) RawMsgSize(void *msg) {
    return RawOf(msg)->len;
}
static uint8_t *__attribute__((ms_abi)) RawMsgSerialize(void *msg,
                                                        uint8_t *target) {
    RawTail *t = RawOf(msg);
    memcpy(target, t->body, t->len);
    return target + t->len;
}
static void RawInit(void *msg, uint32_t room) {
    if (!g_rawMsgVt[0]) {
        memcpy(g_rawMsgVt, (const void *)ImgAddr(RVA_GSR_VT),
               sizeof g_rawMsgVt);
        g_rawMsgVt[0] = (uint64_t)&RawMsgSize;
        g_rawMsgVt[1] = (uint64_t)&RawMsgSize;
        g_rawMsgVt[2] = (uint64_t)&RawMsgSerialize;
    }
    RawTail *t = RawOf(msg);
    t->magic = RAW_MAGIC;
    t->len = 0;
    t->room = room;
    t->lost = 0;
    t->body = (uint8_t *)(t + 1);
    *(uint64_t *)msg = (uint64_t)g_rawMsgVt;
}

/* protobuf wire format into a tail. a field goes in whole or is
   left out and counted, so a full body still parses */
#define RAW_VARINT_MAX 10
static int RawFits(RawTail *t, uint32_t n) {
    if (t->len + n <= t->room) return 1;
    t->lost++;
    return 0;
}
static void RawVarint(RawTail *t, uint64_t v) {
    while (v >= 0x80) {
        t->body[t->len++] = (uint8_t)(v | 0x80);
        v >>= 7;
    }
    t->body[t->len++] = (uint8_t)v;
}
static void RawUint(RawTail *t, int field, uint64_t v) {
    if (!RawFits(t, 2 * RAW_VARINT_MAX)) return;
    RawVarint(t, ((uint64_t)field << 3) | 0);
    RawVarint(t, v);
}
static void RawFixed64(RawTail *t, int field, double d) {
    if (!RawFits(t, RAW_VARINT_MAX + 8)) return;
    RawVarint(t, ((uint64_t)field << 3) | 1);
    memcpy(t->body + t->len, &d, 8);
    t->len += 8;
}
static void RawBytes(RawTail *t, int field, const void *p, uint32_t n) {
    if (!RawFits(t, 2 * RAW_VARINT_MAX + n)) return;
    RawVarint(t, ((uint64_t)field << 3) | 2);
    RawVarint(t, n);
    memcpy(t->body + t->len, p, n);
    t->len += n;
}
static void RawStr(RawTail *t, int field, const char *s) {
    RawBytes(t, field, s, (uint32_t)strlen(s));
}
static void RawSub(RawTail *t, int field, const RawTail *sub) {
    RawBytes(t, field, sub->body, sub->len);
}

/* Player on the wire as the reads send it: 1 nucleus, 2 persona,
   3 namespace. the provider's triple is {persona, nucleus, ns} */
static void RawPlayer(RawTail *t, int field, const uint8_t *p) {
    RAW_PART(sub, 96);
    RawUint(&sub, 1, *(const uint64_t *)(p + 8));
    RawUint(&sub, 2, *(const uint64_t *)(p + 0));
    RawUint(&sub, 3, *(const uint32_t *)(p + 0x10));
    RawSub(t, field, &sub);
}

/* ---- the writes ----
   what the providers pass, read off the captured frames of a
   live round end:
   updateRankExperience: one record on the stack, player triple
   at 0, has at 0x18, RankType variant tag at 0x28, experience
   at 0x40.
   reportCategoryStatsForCurrentRound: a vector of 0x60 records,
   player triple at 0, category string at 0x18, an rbtree of
   stat entries anchored at 0x30 (right, left, parent), count at
   0x50. entry nodes: right, left, parent, colour, name string
   at 0x20, value at 0x38, as the repository consumer reads them */
static void RpcCaptureRankXp(RpcArgs *out, const void *a3, const void *a4) {
    (void)a4;
    if (!a3 || !CanReadNow(a3, 0x48)) return;
    const uint8_t *r = (const uint8_t *)a3;
    if (!r[0x18]) return;
    memcpy(out->players[0], r, 0x18);
    out->nplayers = 1;
    out->rankType = *(const int32_t *)(r + 0x28);
    out->xp = *(const uint64_t *)(r + 0x40);
    out->hasXp = 1;
}

/* in order walk of an EASTL rbtree: right at 0, left at 8,
   parent at 0x10, the anchor is the end sentinel */
static uint64_t RbNext(uint64_t n) {
    uint64_t right = *(uint64_t *)n;
    if (right) {
        n = right;
        while (*(uint64_t *)(n + 8)) n = *(uint64_t *)(n + 8);
        return n;
    }
    uint64_t p = *(uint64_t *)(n + 0x10);
    while (p && *(uint64_t *)p == n) {
        n = p;
        p = *(uint64_t *)(n + 0x10);
    }
    return p;
}

static void RpcCaptureStatReport(RpcArgs *out, const void *a3,
                                 const void *a4) {
    (void)a4;
    if (!a3 || !CanReadNow(a3, 0x20)) return;
    const uint64_t *v = (const uint64_t *)a3;
    /* one record per (player, category) in the match */
    for (uint64_t rec = v[0]; rec && rec + 0x60 <= v[1]; rec += 0x60) {
        if (!CanReadNow((void *)rec, 0x60)) break;
        RpcStatSet *set = RpcStatSetAdd(out);
        if (!set) break;
        memcpy(set->player, (const void *)rec, 0x18);
        RpcReadString((const uint8_t *)(rec + 0x18), set->category,
                      sizeof set->category);
        set->first = out->nstats;
        uint64_t anchor = rec + 0x30;
        uint64_t n = *(uint64_t *)(anchor + 8);
        uint32_t count = *(const uint32_t *)(rec + 0x50);
        for (uint32_t i = 0; n && n != anchor && i < count + 8; i++) {
            RpcStat *s = CanReadNow((void *)n, 0x40) ? RpcStatAdd(out) : NULL;
            if (!s) break;
            RpcReadString((const uint8_t *)(n + 0x20), s->name,
                          sizeof s->name);
            s->value = *(const uint32_t *)(n + 0x38);
            n = RbNext(n);
        }
        set->count = out->nstats - set->first;
        PLog("rpc: stat report captured %d of %u stat(s) for persona %llu, "
             "%s", set->count, count,
             (unsigned long long)*(uint64_t *)set->player, set->category);
    }
    /* the queue wants a player named, whoever comes first */
    if (out->nsets) memcpy(out->players[0], out->sets[0].player, 0x18);
    out->nplayers = out->nsets > 0;
}

/* quest definitions load: the module passes the view string
   (16 byte SSO) and a call context. the request codec survives
   as the client's GetDefinitionsRequest {1 viewId}, so the body
   is one string */
static void RpcCaptureQuestDefs(RpcArgs *out, const void *a3,
                                const void *a4) {
    (void)a4;
    if (!a3 || !CanReadNow(a3, 0x10)) return;
    RpcReadString((const uint8_t *)a3, out->cats[0], sizeof out->cats[0]);
    out->ncats = 1;
    out->nplayers = 1;
}

static int RpcFillQuestDefs(char *req, const RpcArgs *args) {
    RawStr(RawOf(req), 1, args->cats[0]);
    return 1;
}

/* player quest progress load: a3 is the player key {persona,
   nucleus, ns}, a4 the view string. the client's own
   ListProgressableRequest is {1 player, 2 view} */
static void RpcCaptureQuestProgress(RpcArgs *out, const void *a3,
                                    const void *a4) {
    if (!a3 || !CanReadNow(a3, 0x18)) return;
    memcpy(out->players[0], a3, 0x18);
    out->nplayers = 1;
    if (a4 && CanReadNow(a4, 0x10)) {
        RpcReadString((const uint8_t *)a4, out->cats[0],
                      sizeof out->cats[0]);
        out->ncats = 1;
    }
}

static int RpcFillQuestProgress(char *req, const RpcArgs *args) {
    RawTail *t = RawOf(req);
    RawPlayer(t, 1, args->players[0]);
    RawStr(t, 2, args->ncats ? args->cats[0] : "view1");
    return 1;
}

/* player card loadouts: a3 is a vector of 0x18 player keys, a4
   the inventory view (1 = player card). the client's own
   GetLoadoutsRequest is {1 repeated Player, 2 inventoryType} */
static void RpcCaptureCardLoadout(RpcArgs *out, const void *a3,
                                  const void *a4) {
    if (!a3 || !CanReadNow(a3, 0x20)) return;
    uint64_t b = ((const uint64_t *)a3)[0], e = ((const uint64_t *)a3)[1];
    for (uint64_t p = b; p + 0x18 <= e && out->nplayers < RPC_MAX_PLAYERS;
         p += 0x18) {
        if (!CanReadNow((void *)p, 0x18)) break;
        memcpy(out->players[out->nplayers++], (void *)p, 0x18);
    }
    out->view = (int)(intptr_t)a4;
}

static int RpcFillCardLoadout(char *req, const RpcArgs *args) {
    RawTail *t = RawOf(req);
    for (int i = 0; i < args->nplayers; i++)
        RawPlayer(t, 1, args->players[i]);
    RawUint(t, 2, (uint64_t)(uint32_t)args->view);
    return args->nplayers > 0;
}

/* inventory: a3 is a vector holding one 0x18 player key, a4 the
   mode. the client's GetPlayerInventoryRequest names no player,
   so ours adds one at field 3 for the backend */
static void RpcCaptureInventory(RpcArgs *out, const void *a3,
                                const void *a4) {
    if (!a3 || !CanReadNow(a3, 0x20)) return;
    uint64_t b = ((const uint64_t *)a3)[0], e = ((const uint64_t *)a3)[1];
    if (b == 0 || e < b + 0x18 || !CanReadNow((void *)b, 0x18)) return;
    memcpy(out->players[0], (void *)b, 0x18);
    memcpy(g_invLastKey, (void *)b, 0x18);
    out->nplayers = 1;
    out->view = (int)(intptr_t)a4;
}

static int RpcFillInventory(char *req, const RpcArgs *args) {
    RawTail *t = RawOf(req);
    RawUint(t, 1, 0);
    RawPlayer(t, 3, args->players[0]);
    return 1;
}

/* InventoryNotificationsRequest: 1 offset and 2 cutoff left out,
   field 3 names the hosted player for the backend */
static int RpcFillInvNotif(char *req, const RpcArgs *args) {
    RawPlayer(RawOf(req), 3, args->players[0]);
    return args->nplayers > 0;
}

/* the backend's InventoryNotification for a stream, turned into
   the module's 0xc0 optional delta by the stream path's own
   converter and handed to the stored message callback */
typedef void (__attribute__((ms_abi)) *InvConvFn)(void *, void *, void *);
static void RpcDeliverInvStream(uint64_t promObj, uint64_t *resp,
                                uint64_t *err) {
    InvStream *s = NULL;
    AcquireSRWLockExclusive(&g_invLock);
    for (InvStream *q = g_invStreams; q; q = q->next)
        if ((uint64_t)q == promObj) { s = q; break; }
    ReleaseSRWLockExclusive(&g_invLock);
    if (!s) {
        PLog("inv stream %p: gone before its read came back",
             (void *)promObj);
        return;
    }
    s->inflight = 0;
    uint64_t msg = resp[0];
    if (err[0] || !msg || !CanReadNow((void *)msg, 0x80)) return;
    /* the oneof case at +0x70: 1 event, 2 status, 0 when the
       backend had nothing queued. only an event is converted */
    if (*(int32_t *)(msg + 0x70) != 1) return;
    /* FUN_141799200 builds the delta from the event and moves it
       in with the flag at +0xb8 set */
    uint8_t delta[0xc0];
    memset(delta, 0, sizeof delta);
    ((InvConvFn)ImgAddr(RVA_INVNOTIF_CONV))((void *)msg, delta, NULL);
    uint64_t ib = *(uint64_t *)(delta + 0x20), ie = *(uint64_t *)(delta + 0x28);
    PLog("inv stream %p: event with %llu item(s), delta flag %u", (void *)s,
         (unsigned long long)((ie > ib) ? (ie - ib) / 0x68 : 0), delta[0xb8]);
    FnInv inv = (FnInv)s->cb[1][3];
    if (inv && delta[0xb8]) inv(delta, s->cb[1]);
}

/* the quest writes. a changed entry is the 0xa0 record the
   module keeps per quest: group string 0x20, quest key 0x38,
   criteria vector 0x58 of 0x20 {int32 value, string key}, quest
   level value 0x98. a completion is 0x50: the definition's head
   copied at 0x18, so category at 0x18 and quest key at 0x30 */
static void RpcCaptureQuestEntries(RpcArgs *out, const void *vec) {
    if (!vec || !CanReadNow(vec, 0x20)) return;
    uint64_t b = ((const uint64_t *)vec)[0], e = ((const uint64_t *)vec)[1];
    for (uint64_t p = b; p + 0xa0 <= e; p += 0xa0) {
        if (!CanReadNow((void *)p, 0xa0)) break;
        RpcQuest *q = RpcQuestAdd(out);
        if (!q) break;
        RpcReadString((const uint8_t *)(p + 0x20), q->category,
                      sizeof q->category);
        RpcReadString((const uint8_t *)(p + 0x38), q->key, sizeof q->key);
        q->progress = *(const int32_t *)(p + 0x98);
        uint64_t cb = *(const uint64_t *)(p + 0x58);
        uint64_t ce = *(const uint64_t *)(p + 0x60);
        for (uint64_t c = cb; c + 0x20 <= ce && q->ncrit < RPC_MAX_CRIT;
             c += 0x20) {
            if (!CanReadNow((void *)c, 0x20)) break;
            q->crit[q->ncrit].value = *(const int32_t *)c;
            RpcReadString((const uint8_t *)(c + 8), q->crit[q->ncrit].key,
                          sizeof q->crit[0].key);
            q->ncrit++;
        }
    }
    PLog("rpc: %d quest(s) to report, %llu changed", out->nquests,
         (unsigned long long)((e > b) ? (e - b) / 0xa0 : 0));
}

static void RpcCaptureQuestUpdate(RpcArgs *out, const void *a3,
                                  const void *a4) {
    if (!a3 || !CanReadNow(a3, 0x18)) return;
    memcpy(out->players[0], a3, 0x18);
    out->nplayers = 1;
    RpcCaptureQuestEntries(out, a4);
}

static void RpcCaptureQuestComplete(RpcArgs *out, const void *a3,
                                    const void *a4) {
    if (!a3 || !CanReadNow(a3, 0x18)) return;
    memcpy(out->players[0], a3, 0x18);
    out->nplayers = 1;
    if (a4 && CanReadNow(a4, 0x20)) {
        uint64_t b = ((const uint64_t *)a4)[0], e = ((const uint64_t *)a4)[1];
        for (uint64_t p = b; p + 0x50 <= e; p += 0x50) {
            if (!CanReadNow((void *)p, 0x50)) break;
            RpcQuest *q = RpcQuestAdd(out);
            if (!q) break;
            RpcReadString((const uint8_t *)(p + 0x18), q->category,
                          sizeof q->category);
            RpcReadString((const uint8_t *)(p + 0x30), q->key,
                          sizeof q->key);
            q->completed = 1;
            PLog("rpc: quest %s/%s completed", q->category, q->key);
        }
    }
    /* questComplete(gw, out, player, completed, &view, vector,
       changed entries, ...): the entries are the seventh */
    RpcCaptureQuestEntries(out, g_fgArg7);
}

/* our numbering, the codecs are gone: 1 repeated {1 player,
   2 category, 3 quest key, 4 repeated {1 key, 2 double value},
   6 completed, 7 quest level value} */
static int RpcFillQuestUpdate(char *req, const RpcArgs *args) {
    RawTail *t = RawOf(req);
    RAW_PART(rec, 0x400);
    RAW_PART(crit, 0x80);
    for (int i = 0; i < args->nquests; i++) {
        const RpcQuest *q = &args->quests[i];
        rec.len = 0;
        RawPlayer(&rec, 1, args->players[0]);
        RawStr(&rec, 2, q->category);
        RawStr(&rec, 3, q->key);
        for (int k = 0; k < q->ncrit; k++) {
            crit.len = 0;
            RawStr(&crit, 1, q->crit[k].key);
            RawFixed64(&crit, 2, (double)q->crit[k].value);
            RawSub(&rec, 4, &crit);
        }
        if (q->completed) RawUint(&rec, 6, 1);
        if (q->progress) RawUint(&rec, 7, (uint64_t)(uint32_t)q->progress);
        RawSub(t, 1, &rec);
    }
    if (t->lost + rec.lost + crit.lost)
        PLog("rpc: quest report LOST %u field(s)",
             t->lost + rec.lost + crit.lost);
    return args->nquests > 0;
}

/* UpdatePlayerRankExperienceRequest, our numbering, the codec is
   gone: 1 repeated RankExperienceUpdate {1 player, 2 rank type
   tag, 3 experience} */
static int RpcFillRankXp(char *req, const RpcArgs *args) {
    RawTail *t = RawOf(req);
    RAW_PART(sub, 0x100);
    if (!args->hasXp) return 0;
    RawPlayer(&sub, 1, args->players[0]);
    RawUint(&sub, 2, (uint64_t)args->rankType);
    RawUint(&sub, 3, args->xp);
    RawSub(t, 1, &sub);
    return 1;
}

/* UpdateCategoryStatsRequest, our numbering: 1 repeated
   CategoryPlayerStatUpdate {1 player, 2 category, 3 repeated
   StatsEntry {1 name, 2 StatUpdate {1 value}}} */
static int RpcFillStatReport(char *req, const RpcArgs *args) {
    RawTail *t = RawOf(req);
    RAW_PART(entry, 0x80);
    RAW_PART(val, 0x20);
    for (int k = 0; k < args->nsets; k++) {
        const RpcStatSet *set = &args->sets[k];
        uint32_t room = 0x100 + (uint32_t)set->count * 0x50;
        RawTail rec = { 0, 0, room, 0, malloc(room) };
        if (!rec.body) return 0;
        RawPlayer(&rec, 1, set->player);
        RawStr(&rec, 2, set->category);
        for (int i = 0; i < set->count; i++) {
            const RpcStat *stat = &args->stats[set->first + i];
            val.len = 0;
            RawUint(&val, 1, stat->value);
            entry.len = 0;
            RawStr(&entry, 1, stat->name);
            RawSub(&entry, 2, &val);
            RawSub(&rec, 3, &entry);
        }
        RawSub(t, 1, &rec);
        t->lost += rec.lost;
        free(rec.body);
    }
    if (t->lost + entry.lost)
        PLog("rpc: stat report LOST %u field(s)", t->lost + entry.lost);
    return args->nstats > 0;
}

/* the rows. both resolve the promise with EA's shared response;
   the wrapping invoker decides what the module sees. rank uses
   the client wrapper's rank conversion, stats our own (wrapInv 0,
   see RpcStatsWrapInvoke) because that wrapper was stripped */
static const RpcMethod RPC_METHODS[] = {
    { "getRankStatus", "/server.rank.ServerRank/getRankStatus", 6, 0,
      RVA_GRS_CTOR, GRS_SIZE, RVA_JOB_DESC, RVA_WRAP_INV,
      RpcFillRankStatus, RpcDeliverShared, 0, NULL },
    { "getStats", "/server.stats.ServerStats/getStats", 4, 1,
      RVA_GSR_CTOR, GSR_SIZE, RVA_GSR_DESC, 0,
      RpcFillGetStats, RpcDeliverShared, 0, NULL },
    /* the writes carry hand serialized bodies. their modules take
       a record vector back, empty for now, through the stats
       wrapping invoker; the rank descriptor parses whatever the
       backend answers so a real status can follow later */
    { "updateRankExperience", "/server.rank.ServerRank/updateRankExperience",
      7, 0, RVA_GSR_CTOR, RAW_REQ_SIZE, RVA_JOB_DESC, 0,
      RpcFillRankXp, RpcDeliverShared, 1, RpcCaptureRankXp },
    { "reportCategoryStatsForCurrentRound",
      "/server.stats.ServerStats/reportCategoryStatsForCurrentRound",
      5, 0, RVA_GSR_CTOR, RAW_REQ_SIZE, RVA_GSR_DESC, 0,
      RpcFillStatReport, RpcDeliverShared, 1, RpcCaptureStatReport },
    /* the quest module's definition load. the client's own
       getDefinitions route and descriptor parse the answer, and
       EA's surviving converter builds the module's map from it */
    { "getQuestDefinitions", "/client.quest.ClientQuest/getDefinitions",
      18, 0, RVA_GSR_CTOR, RAW_REQ_SIZE, RVA_QDEF_DESC, 0,
      RpcFillQuestDefs, RpcDeliverShared, 1, RpcCaptureQuestDefs },
    /* the player's quest progress, through the client's own
       listProgressable route and descriptor */
    { "getPlayerQuests", "/client.quest.ClientQuest/listProgressable",
      19, 0, RVA_GSR_CTOR, RAW_REQ_SIZE, RVA_QPROG_DESC, 0,
      RpcFillQuestProgress, RpcDeliverShared, 1, RpcCaptureQuestProgress },
    /* the quest writes: hand authored bodies, an empty answer */
    { "updateQuestsProgress",
      "/server.quest.ServerQuest/updateQuestsProgress",
      20, 0, RVA_GSR_CTOR, RAW_REQ_SIZE, RVA_GSR_DESC, 0,
      RpcFillQuestUpdate, RpcDeliverShared, 1, RpcCaptureQuestUpdate },
    /* questComplete is answered with the changed entries in the
       listProgressable shape, converted the way the load is */
    { "questComplete", "/server.quest.ServerQuest/questComplete",
      21, 0, RVA_GSR_CTOR, RAW_REQ_SIZE, RVA_QPROG_DESC, 0,
      RpcFillQuestUpdate, RpcDeliverShared, 1, RpcCaptureQuestComplete },
    /* the players' card loadouts, through the client's own
       getLoadouts route and PlayerCardDataConverter */
    { "getPlayerCardLoadouts", "/client.inventory.ClientInventory/getLoadouts",
      13, 0, RVA_GSR_CTOR, RAW_REQ_SIZE, RVA_CARD_DESC, 0,
      RpcFillCardLoadout, RpcDeliverShared, 1, RpcCaptureCardLoadout },
    /* the hosted player's inventory, which the unlock system reads
       to mark rank and quest items unlocked at deploy */
    { "getPlayerInventory",
      "/client.inventory.ClientInventory/getPlayerInventory",
      12, 0, RVA_GSR_CTOR, RAW_REQ_SIZE, RVA_INV_DESC, 0,
      RpcFillInventory, RpcDeliverShared, 1, RpcCaptureInventory },
    /* the per-player inventory stream's read; no gateway slot
       reaches it, the stream's tick sends it */
    { "inventoryNotifications",
      "/client.inventory.ClientInventory/getInventoryNotifications",
      99, 0, RVA_GSR_CTOR, RAW_REQ_SIZE, RVA_INVNOTIF_DESC, 0,
      RpcFillInvNotif, RpcDeliverInvStream, 1, NULL },
};
#define RPC_NMETHODS ((int)(sizeof RPC_METHODS / sizeof RPC_METHODS[0]))

/* slots in this mask answer with the shaped placeholder even
   though a row exists, for one-row A/B runs without a rebuild */
static uint32_t g_rpcSkipMask;
static const RpcMethod *RpcMethodForSlot(int slot) {
    if (slot >= 0 && slot < 32 && (g_rpcSkipMask >> slot) & 1u) return NULL;
    for (int i = 0; i < RPC_NMETHODS; i++)
        if (RPC_METHODS[i].slot == slot) return &RPC_METHODS[i];
    return NULL;
}

static const RpcMethod *RpcMethodByName(const char *name) {
    for (int i = 0; i < RPC_NMETHODS; i++)
        if (strcmp(RPC_METHODS[i].name, name) == 0) return &RPC_METHODS[i];
    return NULL;
}

/* game thread: every queued row goes out through the one
   service object, since hub and network are shared by all */
static void RpcDrainPending(void) {
    while (g_rpcQHead != g_rpcQTail) {
        RpcPending *p = &g_rpcQueue[g_rpcQHead % RPC_QUEUE];
        uint64_t svc = RpcFindService();
        if (!svc) {
            PLog("rpc: no service, dropping %s", p->method->name);
            RpcAbandonPromise(p->prom);
        } else if (!RpcSend(svc, p->method, &p->args, p->prom)) {
            RpcAbandonPromise(p->prom);
        }
        RpcArgsFree(&p->args);
        InterlockedIncrement(&g_rpcQHead);
    }
}
