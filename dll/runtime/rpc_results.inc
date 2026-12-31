/* ---- the stats wrapping invoker ----
   the rank row hands its future to the client wrapper, whose
   GetStubResponseContinuation turns response.players into
   0x38 byte rank records. the stats module wants 0x48 byte
   stat records, and the wrapper that built those is gone from
   the dedicated build, so this is that wrapper: EA's holder
   and manager (FUN_140B056C0), our continuation */
#define RVA_HOLDER_MGR 0xb056f0
typedef void (__attribute__((ms_abi)) *ContInvokeFn)(void *, void *);
typedef void (__attribute__((ms_abi)) *FutAttachFn)(void *, void *);
typedef void (__attribute__((ms_abi)) *MgrFn)(void *, void *, int);

/* runs when the promise resolves, with EA's Result<SharedPtr<
   GetStatsResponse>>: {tag, obj, ctrl, ops}. the module side
   (FUN_141B3B9A0) reads {tag, begin, end, cap, alloc}: tag 1 is
   an error it moves out, tag 0 a record vector it moves out.
   an empty vector is what the provider itself answers when it
   has no players, so that is what goes back for now */
static void __attribute__((ms_abi)) RpcStatsContinuation(uint64_t *value,
                                                         uint64_t *pholder) {
    uint64_t holder = pholder ? pholder[0] : 0;
    if (!holder || !CanReadNow((void *)holder, 0x28) || !value) return;
    ContInvokeFn invoke = (ContInvokeFn) * (uint64_t *)(holder + 0x18);
    uint64_t *result = RpcResultAlloc(6);
    if (!result) return;
    result[5] = (uint64_t)&RpcVecOps;
    if (value[0] == 1) {
        result[0] = 1;
        result[1] = value[1];
        result[5] = (uint64_t)ImgAddr(RVA_VAL_OPS_ERR);
        value[1] = 0;
        PLog("rpc: stats continuation passing the error on");
        if (invoke) invoke(result, (void *)holder);
        return;
    }
    uint64_t msg = value[1], ctrl = value[2];
    value[1] = 0;
    value[2] = 0;
    uint64_t blocks = 0;
    if (msg && CanReadNow((void *)msg, 0x80)) {
        uint64_t pb = *(uint64_t *)(msg + 0x70);
        uint64_t pe = *(uint64_t *)(msg + 0x78);
        blocks = (pe > pb) ? (pe - pb) / 16 : 0;
    }
    PLog("rpc: stats continuation: %llu playerStats block(s), handing "
         "the module an empty record vector at %p, invoke %p",
         (unsigned long long)blocks, (void *)result, (void *)invoke);
    if (invoke) invoke(result, (void *)holder);
    if (ctrl) SpRelease(ctrl);
}

/* updateRankExperience: the rank module reads one player rank
   record inline in the Result: {tag, persona, nucleus, ns, then
   the status vector at 0x20} and destroys the statuses itself.
   EA's own converter (FUN_1417FBCB0, the getRankStatus one)
   turns the backend's GetRankStatusResponse into a vector of
   those records; the first is moved out and handed over */
#define RVA_RANK_CONV     0x17fbf70
#define RVA_RANK_CONV_OPS 0x1714530
typedef void (__attribute__((ms_abi)) *RankConvFn)(void *, uint64_t *,
                                                   uint64_t *);
static void __attribute__((ms_abi)) RpcRankUpdateContinuation(
        uint64_t *value, uint64_t *pholder) {
    uint64_t holder = pholder ? pholder[0] : 0;
    if (!holder || !CanReadNow((void *)holder, 0x28) || !value) return;
    ContInvokeFn invoke = (ContInvokeFn) * (uint64_t *)(holder + 0x18);
    if (value[0] == 1) {
        uint64_t *result = RpcResultAlloc(6);
        if (!result) return;
        result[0] = 1;
        result[1] = value[1];
        result[5] = (uint64_t)ImgAddr(RVA_VAL_OPS_ERR);
        value[1] = 0;
        PLog("rpc: rank update continuation passing the error on");
        if (invoke) invoke(result, (void *)holder);
        return;
    }
    uint64_t msg = value[1], ctrl = value[2];
    value[1] = 0;
    value[2] = 0;
    /* Result<vector<record>>: {tag, begin, end, cap, alloc, ops},
       the module keys it by the player captured in its own
       continuation. each 0x80 record: 1 at 0, rank type functor
       storage 0x08..0x20 with its manager at 0x20 (none here),
       level 0x28, acknowledged 0x30, level xp 0x38, total xp
       0x40, xp to next 0x48 with has at 0x50, reward byte 0x58.
       a level above the loaded one makes the module tell the
       client, which is the level up shown mid round */
    uint64_t *out = RpcResultAlloc(6);
    if (!out) return;
    out[5] = (uint64_t)&RpcVecOps;
    uint64_t nrec = 0;
    uint64_t sb = 0, se = 0;
    if (msg && CanReadNow((void *)msg, 0x80)) {
        uint64_t pb = *(uint64_t *)(msg + 0x70);
        uint64_t pe = *(uint64_t *)(msg + 0x78);
        uint64_t prs = (pe >= pb + 16) ? *(uint64_t *)pb : 0;
        if (prs && CanReadNow((void *)prs, 0x90)) {
            sb = *(uint64_t *)(prs + 0x80);
            se = *(uint64_t *)(prs + 0x88);
            nrec = (se > sb) ? (se - sb) / 16 : 0;
        }
    }
    if (nrec > 8) nrec = 8;
    uint64_t arena = 0;
    uint64_t *recs = nrec ? (uint64_t *)((GAllocFn)ImgAddr(RVA_GALLOC))(
                               &arena, nrec * 0x80, 8, 0, 0)
                          : NULL;
    uint64_t made = 0;
    for (uint64_t k = 0; recs && k < nrec; k++) {
        uint64_t st = *(uint64_t *)(sb + k * 16);
        if (!st || !CanReadNow((void *)st, 0xd8)) continue;
        uint64_t *r = recs + made * 16;
        memset(r, 0, 0x80);
        r[0] = 1;
        r[5] = *(uint64_t *)(st + 0x80);
        r[6] = *(uint64_t *)(st + 0x88);
        r[7] = *(uint64_t *)(st + 0x90);
        r[8] = *(uint64_t *)(st + 0x98);
        uint64_t next = *(uint64_t *)(st + 0xa0);
        if (next && CanReadNow((void *)next, 0x78)) {
            r[9] = *(uint64_t *)(next + 0x70);
            ((uint8_t *)r)[0x50] = 1;
        }
        ((uint8_t *)r)[0x58] = *(uint8_t *)(st + 0xb0);
        PLog("rpc: rank update record %llu: level %llu ack %llu "
             "level xp %llu total %llu next %llu",
             (unsigned long long)made, (unsigned long long)r[5],
             (unsigned long long)r[6], (unsigned long long)r[7],
             (unsigned long long)r[8], (unsigned long long)r[9]);
        made++;
    }
    if (recs) {
        out[1] = (uint64_t)recs;
        out[2] = (uint64_t)(recs + made * 16);
        out[3] = (uint64_t)(recs + nrec * 16);
        out[4] = arena;
    }
    PLog("rpc: rank update continuation: %llu record(s) handed to the "
         "module", (unsigned long long)made);
    if (invoke) invoke(out, (void *)holder);
    if (ctrl) SpRelease(ctrl);
}

/* quest definitions: EA's FUN_141798100 turns the parsed
   GetDefinitionsResponse into the module's {hash_map, vector}
   value of 0x50 bytes. the Result is {tag, that value, ops at
   0x58}, the ops being the ones the offline loader uses too */
/* the client getDefinitions typed handler descriptor, the
   response to map converter FUN_141798100 (orphaned by the
   stripped gateway, intact), and the ops of its 0x50 value */
#define RVA_QDEF_DESC 0x4fa79b8
#define RVA_QDEF_CONV 0x17983c0
#define RVA_QDEF_OPS  0x1711640
/* the client listProgressable typed handler descriptor and the
   Result ops the offline player quest loader FUN_141A312E0
   frames its 0x88 value with. the converter from the parsed
   response into that value is filled in once located */
#define RVA_QPROG_DESC 0x4fa78d0
#define RVA_QPROG_OPS  0x17118f0
/* FUN_141714E70(groups vector at response+0x70, value, alloc):
   the original gateway's conversion, orphaned with its caller */
#define RVA_QPROG_CONV 0x1715130
/* card loadouts: the client getLoadouts typed handler
   descriptor, the PlayerCardDataConverter driver FUN_141797B50
   (response, variant 0x30, alloc) that builds the 0x90 record
   vector with its inner ops, and the outer ops of the variant */
#define RVA_CARD_DESC      0x4fa60a8
#define RVA_CARD_CONV      0x1797e10
#define RVA_CARD_OUTER_OPS 0x1713830
/* inventory (gate 0, slot 12): the client getPlayerInventory
   descriptor, FUN_143B59620 materialising the PlayerInventory of
   a parsed response, and FUN_14179BBA0 filling the module's 0xb8
   record from it. the reply on our gateway is a vector of records
   matched to the player key, ops at word 24 */
#define RVA_INV_DESC   0x4fa5d20
#define RVA_INV_MAT    0x3b59910
#define RVA_INV_CONV   0x179be60
#define RVA_INV_RECINIT 0x17eb4e0
/* getInventoryNotifications: the typed handler descriptor for
   the response, and the stream path's converter from a parsed
   InventoryNotification to the module's 0xc0 optional delta */
#define RVA_INVNOTIF_DESC 0x4fa6178
#define RVA_INVNOTIF_CONV 0x17994c0
typedef void (__attribute__((ms_abi)) *QDefConvFn)(void *, void *, void *);
static void __attribute__((ms_abi)) RpcQuestDefsContinuation(
        uint64_t *value, uint64_t *pholder) {
    uint64_t holder = pholder ? pholder[0] : 0;
    if (!holder || !CanReadNow((void *)holder, 0x28) || !value) return;
    ContInvokeFn invoke = (ContInvokeFn) * (uint64_t *)(holder + 0x18);
    uint64_t *result = RpcResultAlloc(12);
    if (!result) return;
    result[11] = (uint64_t)ImgAddr(RVA_QDEF_OPS);
    if (value[0] == 1) {
        result[0] = 1;
        result[1] = value[1];
        value[1] = 0;
        PLog("rpc: quest definitions continuation passing the error on");
        if (invoke) invoke(result, (void *)holder);
        return;
    }
    uint64_t msg = value[1], ctrl = value[2];
    value[1] = 0;
    value[2] = 0;
    uint64_t quests = 0;
    if (msg && CanReadNow((void *)msg, 0xc0)) {
        uint64_t qb = *(uint64_t *)(msg + 0x70), qe = *(uint64_t *)(msg + 0x78);
        quests = (qe > qb) ? (qe - qb) / 16 : 0;
    }
    FgEmptyHashMap(result + 1);
    if (msg && quests)
        ((QDefConvFn)ImgAddr(RVA_QDEF_CONV))((void *)msg, result + 1, NULL);
    PLog("rpc: quest definitions: %llu in the response, map holds %u "
         "in %u bucket(s)", (unsigned long long)quests,
         ((uint32_t *)(result + 1))[5], ((uint32_t *)(result + 1))[4]);
    if (invoke) invoke(result, (void *)holder);
    if (ctrl) SpRelease(ctrl);
}

/* f[3] for the stats future, the twin of FUN_141852ED0: move
   the module's continuation into a 0x28 holder, remember the
   stub object behind it, and attach to the promise future
   through the block's inner invoker */
static void RpcWrapAttach(uint64_t *cont, uint64_t **pf, void *contFn,
                          const char *what) {
    uint64_t *block = pf ? *pf : NULL;
    if (!block || !CanReadNow(block, 0x28) || !cont) return;
    void *handle = ((GAllocHandleFn)ImgAddr(RVA_GALLOC_HANDLE))();
    uint64_t *holder = (uint64_t *)((GAllocFn)ImgAddr(RVA_GALLOC))(
        handle, 0x28, 8, 0, 0);
    if (!holder) return;
    memset(holder, 0, 0x28);
    ((FutMoveFn)ImgAddr(RVA_FUT_MOVE))(holder, cont);
    holder[4] = block[0];
    uint64_t wrapped[4] = { (uint64_t)holder, 0,
                            (uint64_t)ImgAddr(RVA_HOLDER_MGR),
                            (uint64_t)contFn };
    PLog("rpc: %s future: continuation %p attached", what, (void *)holder);
    ((FutAttachFn)block[4])(wrapped, block + 1);
    /* the future moved the holder out; if it did not, EA's
       manager drops it the same way FUN_141852ED0 does */
    if (wrapped[0])
        ((MgrFn)ImgAddr(RVA_HOLDER_MGR))(wrapped, NULL, 0);
}

static void __attribute__((ms_abi)) RpcStatsWrapInvoke(uint64_t *cont,
                                                       uint64_t **pf) {
    RpcWrapAttach(cont, pf, (void *)&RpcStatsContinuation, "stats");
}

static void __attribute__((ms_abi)) RpcRankUpdateWrapInvoke(uint64_t *cont,
                                                            uint64_t **pf) {
    RpcWrapAttach(cont, pf, (void *)&RpcRankUpdateContinuation,
                  "rank update");
}

static void __attribute__((ms_abi)) RpcQuestDefsWrapInvoke(uint64_t *cont,
                                                           uint64_t **pf) {
    RpcWrapAttach(cont, pf, (void *)&RpcQuestDefsContinuation,
                  "quest definitions");
}

/* player quest progress: Result {tag, 0x88 value, ops}. the value
   is {vector<0xa0>, flag, hash_map, hash_map}; until the converter
   is wired the maps stay in their empty sentinel form */
static void __attribute__((ms_abi)) RpcQuestProgressContinuation(
        uint64_t *value, uint64_t *pholder) {
    uint64_t holder = pholder ? pholder[0] : 0;
    if (!holder || !CanReadNow((void *)holder, 0x28) || !value) return;
    ContInvokeFn invoke = (ContInvokeFn) * (uint64_t *)(holder + 0x18);
    uint64_t *result = RpcResultAlloc(19);
    if (!result) return;
    result[18] = (uint64_t)ImgAddr(RVA_QPROG_OPS);
    if (value[0] == 1) {
        result[0] = 1;
        result[1] = value[1];
        value[1] = 0;
        PLog("rpc: quest progress continuation passing the error on");
        if (invoke) invoke(result, (void *)holder);
        return;
    }
    uint64_t msg = value[1], ctrl = value[2];
    value[1] = 0;
    value[2] = 0;
    uint64_t groups = 0;
    if (msg && CanReadNow((void *)msg, 0x90)) {
        uint64_t gb = *(uint64_t *)(msg + 0x70), ge = *(uint64_t *)(msg + 0x78);
        groups = (ge > gb) ? (ge - gb) / 16 : 0;
    }
    FgEmptyHashMap(result + 6);
    FgEmptyHashMap(result + 12);
    if (msg && groups)
        ((QDefConvFn)ImgAddr(RVA_QPROG_CONV))((void *)(msg + 0x70),
                                              result + 1, NULL);
    uint64_t eb = result[1], ee = result[2];
    PLog("rpc: quest progress: %llu category group(s) in the response, "
         "%llu entr%s handed to the module", (unsigned long long)groups,
         (unsigned long long)((ee > eb) ? (ee - eb) / 0xa0 : 0),
         ((ee - eb) / 0xa0) == 1 ? "y" : "ies");
    if (invoke) invoke(result, (void *)holder);
    if (ctrl) SpRelease(ctrl);
}

static void __attribute__((ms_abi)) RpcQuestProgressWrapInvoke(
        uint64_t *cont, uint64_t **pf) {
    RpcWrapAttach(cont, pf, (void *)&RpcQuestProgressContinuation,
                  "quest progress");
}

/* card loadouts: Result {tag, variant {tag 1, begin, end, cap,
   alloc, inner ops}, outer ops}. EA's converter fills the variant
   from the parsed GetLoadoutsResponse, records of 0x90 */
static void __attribute__((ms_abi)) RpcCardLoadoutContinuation(
        uint64_t *value, uint64_t *pholder) {
    uint64_t holder = pholder ? pholder[0] : 0;
    if (!holder || !CanReadNow((void *)holder, 0x28) || !value) return;
    ContInvokeFn invoke = (ContInvokeFn) * (uint64_t *)(holder + 0x18);
    uint64_t *result = RpcResultAlloc(8);
    if (!result) return;
    result[7] = (uint64_t)ImgAddr(RVA_CARD_OUTER_OPS);
    if (value[0] == 1) {
        result[0] = 1;
        result[1] = value[1];
        result[7] = (uint64_t)ImgAddr(RVA_VAL_OPS_ERR);
        value[1] = 0;
        PLog("rpc: card loadout continuation passing the error on");
        if (invoke) invoke(result, (void *)holder);
        return;
    }
    uint64_t msg = value[1], ctrl = value[2];
    value[1] = 0;
    value[2] = 0;
    result[1] = 1;
    result[6] = (uint64_t)&RpcVecOps;
    if (msg && CanReadNow((void *)msg, 0x80))
        ((QDefConvFn)ImgAddr(RVA_CARD_CONV))((void *)msg, result + 1, NULL);
    uint64_t rb = result[2], re = result[3];
    PLog("rpc: card loadouts: variant tag %llu, %llu record(s) handed to "
         "the module", (unsigned long long)result[1],
         (unsigned long long)((re > rb) ? (re - rb) / 0x90 : 0));
    if (invoke) invoke(result, (void *)holder);
    if (ctrl) SpRelease(ctrl);
}

static void __attribute__((ms_abi)) RpcCardLoadoutWrapInvoke(
        uint64_t *cont, uint64_t **pf) {
    RpcWrapAttach(cont, pf, (void *)&RpcCardLoadoutContinuation,
                  "card loadouts");
}

/* inventory: the module matches record words 0 and 1 against the
   player key it asked for, so the key of the last request is kept
   and written over whatever the converter put there */
static uint8_t g_invLastKey[0x18];
/* FUN_143B59620(message, out pair): the PlayerInventory of a parsed
   response as a {object, holder} pair, created on first use */
typedef uint64_t *(__attribute__((ms_abi)) *InvMatFn)(void *, uint64_t *);
typedef void (__attribute__((ms_abi)) *RecInitFn)(void *);
/* the gateway Result the module's pass through moves with
   FUN_140F07980 is the six word vector form {tag, begin, end,
   cap, alloc, ops}; the consumer walks it by player key */
static void __attribute__((ms_abi)) RpcInventoryContinuation(
        uint64_t *value, uint64_t *pholder) {
    uint64_t holder = pholder ? pholder[0] : 0;
    if (!holder || !CanReadNow((void *)holder, 0x28) || !value) return;
    ContInvokeFn invoke = (ContInvokeFn) * (uint64_t *)(holder + 0x18);
    uint64_t *result = RpcResultAlloc(6);
    if (!result) return;
    result[5] = (uint64_t)&RpcVecOps;
    if (value[0] == 1) {
        result[0] = 1;
        result[1] = value[1];
        result[5] = (uint64_t)ImgAddr(RVA_VAL_OPS_ERR);
        value[1] = 0;
        PLog("rpc: inventory continuation passing the error on");
        if (invoke) invoke(result, (void *)holder);
        return;
    }
    uint64_t msg = value[1], ctrl = value[2];
    value[1] = 0;
    value[2] = 0;
    uint64_t arena = 0;
    uint64_t *rec = (uint64_t *)((GAllocFn)ImgAddr(RVA_GALLOC))(
        &arena, 0xb8, 8, 0, 0);
    if (!rec) return;
    memset(rec, 0, 0xb8);
    ((RecInitFn)ImgAddr(RVA_INV_RECINIT))(rec);
    uint64_t pair[2] = { 0, 0 };
    if (msg && CanReadNow((void *)msg, 0x80))
        ((InvMatFn)ImgAddr(RVA_INV_MAT))((void *)msg, pair);
    if (pair[0])
        ((QDefConvFn)ImgAddr(RVA_INV_CONV))((void *)pair[0], rec, NULL);
    else
        rec[6] = 2;
    PLog("rpc: inventory: converter key %016llx %016llx kind %llu, request "
         "key %016llx %016llx %016llx",
         (unsigned long long)rec[0], (unsigned long long)rec[1],
         (unsigned long long)rec[2],
         (unsigned long long)*(uint64_t *)g_invLastKey,
         (unsigned long long)*(uint64_t *)(g_invLastKey + 8),
         (unsigned long long)*(uint64_t *)(g_invLastKey + 16));
    /* the answer names its own player. two joining at once share
       the last request, so that is only for an answer without */
    if (!rec[0]) memcpy(rec, g_invLastKey, 0x10);
    result[0] = 0;
    result[1] = (uint64_t)rec;
    result[2] = (uint64_t)rec + 0xb8;
    result[3] = result[2];
    result[4] = 0;
    uint64_t ib = rec[7], ie = rec[8];
    PLog("rpc: inventory: variant %llu, %llu item(s), handed to the module",
         (unsigned long long)rec[6],
         (unsigned long long)((ie > ib) ? (ie - ib) / 0xc0 : 0));
    if (invoke) invoke(result, (void *)holder);
    if (ctrl) SpRelease(ctrl);
}

static void __attribute__((ms_abi)) RpcInventoryWrapInvoke(
        uint64_t *cont, uint64_t **pf) {
    RpcWrapAttach(cont, pf, (void *)&RpcInventoryContinuation, "inventory");
}

/* the quest writes take a Result back and read its ops at a fixed
   word: questComplete (FUN_1417E3D20) at word 18 around the same
   0x88 value the progress load carries, so it shares that load's
   continuation; updateQuestsProgress (FUN_1409F15F0) at word 4
   around a 0x18 value, which gets its empty form */
static void __attribute__((ms_abi)) RpcOps18(int op, uint64_t *dst,
                                              uint64_t *src) {
    if (op == 1 || !dst || !src) return;
    memcpy(dst, src, 0x18);
}

static void RpcWriteReply(uint64_t *value, uint64_t *pholder, int words,
                          uint64_t ops, const char *what) {
    uint64_t holder = pholder ? pholder[0] : 0;
    if (!holder || !CanReadNow((void *)holder, 0x28) || !value) return;
    ContInvokeFn invoke = (ContInvokeFn) * (uint64_t *)(holder + 0x18);
    uint64_t *result = RpcResultAlloc(words);
    if (!result) return;
    result[words - 1] = ops;
    if (value[0] == 1) {
        result[0] = 1;
        result[1] = value[1];
        result[words - 1] = (uint64_t)ImgAddr(RVA_VAL_OPS_ERR);
        value[1] = 0;
        PLog("rpc: %s continuation passing the error on", what);
        if (invoke) invoke(result, (void *)holder);
        return;
    }
    uint64_t ctrl = value[2];
    value[1] = 0;
    value[2] = 0;
    if (words == 19) {
        FgEmptyHashMap(result + 6);
        FgEmptyHashMap(result + 12);
    }
    PLog("rpc: %s acknowledged to the module", what);
    if (invoke) invoke(result, (void *)holder);
    if (ctrl) SpRelease(ctrl);
}

static void __attribute__((ms_abi)) RpcQuestUpdateContinuation(
        uint64_t *value, uint64_t *pholder) {
    RpcWriteReply(value, pholder, 5, (uint64_t)&RpcOps18,
                  "updateQuestsProgress");
}

static void __attribute__((ms_abi)) RpcQuestUpdateWrapInvoke(
        uint64_t *cont, uint64_t **pf) {
    RpcWrapAttach(cont, pf, (void *)&RpcQuestUpdateContinuation,
                  "quest update");
}
