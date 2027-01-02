/* The game's own Portal engine, ModBuilder. It lists every action and
   value by name, and runs them all the same way: fill a store with
   typed arguments, then call the function the list entry links to. */
#define RVA_MB_ENGINE      0x5f7c620  /* the live engine + 8, or 0 */
#define RVA_MB_EVENT_SLOT  0x4e36720  /* its table: an event was raised */
#define RVA_MB_EVENT       0x282c420
#define RVA_MB_STORE_NEW   0x282a430
#define RVA_MB_CHECK       0x28459c0  /* which overload fits, or -1 */
#define RVA_MB_RUN_ACTION  0x43473d0
#define RVA_MB_RUN_VALUE   0x434d2f0
#define RVA_ARENA_ALLOC    0x9233f0
#define RVA_ANY_NEW        0x2bfd290
#define RVA_ANY_COPY       0x2bfd140
#define RVA_ANY_FREE       0x2c02960

/* where a level's engine gets its rules from as it starts, which is also
   where the server looks up the texts it is asked to send */
#define RVA_MB_RULES       0x5cb8c28

#define RVA_TYPE_NUMBER    0x5fe5440  /* a 32 bit float */
#define RVA_TYPE_BOOLEAN   0x5fe5200
#define RVA_TYPE_STRING    0x5fe55e0
#define RVA_TYPE_ARRAY     0x5f7fd20
#define RVA_TYPE_ENUM      0x5f7cde8
#define RVA_TYPE_TEAM      0x5f4c238  /* a whole number */
#define RVA_TYPE_PLAYER    0x5f54b60  /* a handle that outlives them */
#define MB_HANDLE_OFFSET   8          /* where in a player it points */

#define MB_STORE_SIZE      0x40
#define MB_ENGINE_DATA     0x18
#define MB_ENGINE_ARENA    0x20
#define MB_DATA_TYPES      0x20
#define MB_DATA_VALUES     0x28
#define MB_DATA_ENUMS      0x58
#define MB_DATA_EVENTS     0x60
#define MB_DATA_ACTIONS    0x68
#define MB_LIST_ITEMS      0x20
#define MB_LIST_MERGED     0x28       /* the full list, when 0x44 is set */
#define MB_LIST_IS_MERGED  0x44
#define MB_ITEM_NAME       0x18
#define MB_TYPE_INFO       0x40
#define MB_ENUM_PARTS      0x40
#define MB_ENUM_PART_SIZE  0x20
#define MB_ITEM_FUNCTION   0x48
#define MB_CHECK_ACTION    0
#define MB_CHECK_VALUE     9
#define MB_MAX_ITEMS       4096
#define MB_MAX_ARGS        8

/* a value of any type, as the engine passes them around */
typedef struct {
    uint64_t type, data;
    uint16_t slot, kind;
    uint8_t pad[4];
} MbAny;

typedef struct { uint64_t item, list; uint32_t part, pad; } MbEnum;
typedef struct { uint64_t entry; uint32_t index; int value; } MbFunction;

typedef uint64_t (*MbAllocFn)(uint64_t size, uint64_t arena);
typedef uint64_t (*MbStoreNewFn)(uint64_t at, uint64_t arena, uint32_t n);
typedef uint64_t (*MbStoreAddFn)(uint64_t store, MbAny *value);
typedef uint64_t (*MbStoreFreeFn)(uint64_t store, uint32_t release);
typedef uint32_t (*MbCheckFn)(uint64_t engine, uint64_t store,
                              uint32_t list, uint32_t index);
typedef uint64_t (*MbActionFn)(uint64_t function, uint64_t *store,
                               uint32_t index);
typedef uint64_t (*MbValueFn)(uint64_t function, MbAny *out,
                              uint64_t *store, uint32_t index);
typedef MbAny *(*MbAnyNewFn)(MbAny *out, uint64_t type, const void *value);
typedef MbAny *(*MbAnyCopyFn)(MbAny *out, const MbAny *from);
typedef uint64_t (*MbAnyFreeFn)(uint64_t type, uint64_t data);
typedef uint64_t (*MbEventFn)(uint64_t self, uint64_t event);

/* CanRead works from a snapshot, which misses what a new match has just
   allocated. so MbKnown checks the build once, and what the engine
   points at is trusted from there on */
static uint64_t MbRead(uint64_t at) {
    return at ? *(uint64_t *)at : 0;
}

/* the player that a script's value stands for, or 0 when they have left */
static uint64_t MbPlayer(const MbAny *player) {
    uint64_t inside = MbRead(MbRead(player->data));
    return inside ? inside - MB_HANDLE_OFFSET : 0;
}

static int MbKnown(void) {
    uint64_t slot = ImgAddr(RVA_MB_EVENT_SLOT);
    return CanRead((void *)slot, 8) &&
           MbRead(slot) == ImgAddr(RVA_MB_EVENT);
}

/* the running match's engine, or 0 in a mode without one. the game
   clears the pointer as the match ends */
static uint64_t MbEngine(void) {
    uint64_t inner = MbRead(ImgAddr(RVA_MB_ENGINE));
    uint64_t data = inner ? MbRead(inner - 8 + MB_ENGINE_DATA) : 0;
    if (!data || !MbRead(data + MB_DATA_TYPES) || !MbRead(data + MB_DATA_VALUES) ||
        !MbRead(data + MB_DATA_EVENTS) || !MbRead(data + MB_DATA_ACTIONS))
        return 0;
    return inner - 8;
}

/* the engine's arrays keep their length just before the first item */
static uint32_t MbCount(uint64_t items) {
    if (!items) return 0;
    uint32_t n = *(uint32_t *)(items - 4) & 0x7fffffff;
    return n <= MB_MAX_ITEMS ? n : 0;
}

static uint64_t MbItems(uint64_t list) {
    if (!list) return 0;
    if (*(uint8_t *)(list + MB_LIST_IS_MERGED))
        list = MbRead(list + MB_LIST_MERGED);
    return MbRead(list + MB_LIST_ITEMS);
}

static uint64_t MbList(uint64_t engine, uint32_t which) {
    return engine ? MbItems(MbRead(MbRead(engine + MB_ENGINE_DATA) + which))
                  : 0;
}

static const char *MbName(uint64_t item) {
    const char *name = item ? (const char *)MbRead(item + MB_ITEM_NAME) : NULL;
    return name ? name : "";
}

static uint64_t MbFind(uint64_t items, const char *name, uint32_t *index) {
    uint32_t n = MbCount(items);
    for (uint32_t i = 0; i < n; i++) {
        uint64_t item = MbRead(items + i * 8ull);
        if (strcmp(MbName(item), name)) continue;
        if (index) *index = i;
        return item;
    }
    return 0;
}

/* the built-ins, such as Wait and If, are another class with no
   function of their own. Lua has those already */
static int MbFindIn(uint64_t engine, const char *name, MbFunction *out) {
    uint64_t items = MbList(engine, out->value ? MB_DATA_VALUES
                                               : MB_DATA_ACTIONS);
    uint64_t known = MbFind(items, out->value ? "CreateVector" : "Kill", NULL);
    out->entry = MbFind(items, name, &out->index);
    return out->entry && MbRead(out->entry) == MbRead(known) &&
           MbRead(out->entry + MB_ITEM_FUNCTION);
}

static int MbFindFunction(uint64_t engine, const char *name, MbFunction *out) {
    out->value = 0;
    if (MbFindIn(engine, name, out)) return 1;
    out->value = 1;
    return MbFindIn(engine, name, out);
}

static void MbFree(MbAny *any) {
    if (any->type)
        ((MbAnyFreeFn)ImgAddr(RVA_ANY_FREE))(any->type, any->data);
    memset(any, 0, sizeof *any);
}

static void MbNew(MbAny *out, uint32_t type, const void *value) {
    memset(out, 0, sizeof *out);
    ((MbAnyNewFn)ImgAddr(RVA_ANY_NEW))(out, ImgAddr(type), value);
}

static void MbCopy(MbAny *out, const MbAny *from) {
    memset(out, 0, sizeof *out);
    ((MbAnyCopyFn)ImgAddr(RVA_ANY_COPY))(out, from);
}

/* items of an array value, which the caller only borrows */
static uint32_t MbArray(const MbAny *array, MbAny **items) {
    uint64_t list = MbRead(array->data);
    uint64_t at = list ? MbRead(list + 0x18) : 0;
    *items = (MbAny *)at;
    return MbCount(at);
}

typedef uint64_t (*MbSetRulesFn)(uint64_t rules, const void *text);

/* game thread: the rules of the next level, or none. 0 when the game has
   not made their place yet */
static int MbSetRules(const char *text, uint32_t len) {
    /* the engine's own string: a long one, or an empty short one, whose
       last byte says how much of it is free */
    struct { const char *text; uint32_t len, room; uint64_t heap; } full =
        {text, len, len | 0x80000000u, 0};
    static const struct { char text[16]; uint64_t heap; } none =
        {{[15] = 15}, 0};
    uint64_t rules = MbRead(ImgAddr(RVA_MB_RULES));
    if (!rules) return 0;
    ((MbSetRulesFn)(*(uint64_t **)rules)[2])(
        rules, len > 15 ? (const void *)&full : (const void *)&none);
    return 1;
}

/* runs one action or value in the server's context. returns 0, and
   touches nothing, when the arguments fit none of its overloads */
static int MbCall(uint64_t engine, const MbFunction *fn, MbAny *args,
                  int count, MbAny *out) {
    ScoreContextFn enter = (ScoreContextFn)ImgAddr(RVA_SCORE_CONTEXT);
    uint64_t arena = MbRead(engine + MB_ENGINE_ARENA);
    uint64_t server = MbRead(ImgAddr(RVA_SERVER_ENGINE));
    memset(out, 0, sizeof *out);
    if (!arena || !server) return 0;
    uint64_t whole = ((MbAllocFn)ImgAddr(RVA_ARENA_ALLOC))(MB_STORE_SIZE,
                                                           arena);
    if (!whole) return 0;
    uint64_t was = enter(server + SCORE_CONTEXT);
    ((MbStoreNewFn)ImgAddr(RVA_MB_STORE_NEW))(whole, arena, 0);
    uint64_t store = whole + 8, *table = *(uint64_t **)store;
    for (int i = 0; i < count; i++)
        ((MbStoreAddFn)table[5])(store, &args[i]);
    int fits = ((MbCheckFn)ImgAddr(RVA_MB_CHECK))(
        engine, store, fn->value ? MB_CHECK_VALUE : MB_CHECK_ACTION,
        fn->index) != UINT32_MAX;
    uint64_t function = fn->entry + MB_ITEM_FUNCTION;
    if (fits && fn->value)
        ((MbValueFn)ImgAddr(RVA_MB_RUN_VALUE))(function, out, &store,
                                               fn->index);
    else if (fits)
        ((MbActionFn)ImgAddr(RVA_MB_RUN_ACTION))(function, &store, fn->index);
    ((MbStoreFreeFn)table[0])(store, 1);
    enter(was);
    return fits;
}
