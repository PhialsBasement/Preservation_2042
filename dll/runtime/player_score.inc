/* ---- a player's score, in modes that Portal knows nothing of ---- */

/* the game keeps what every player did in a match as numbers with a name.
   each mode has one that the scoreboard puts the squads in order by. set
   by its name, the game tells the players too */
#define RVA_STATS_OWNER    0x5bf84c8  /* of the running match, or 0 */
#define RVA_STATS_VT       0x48f9560
#define RVA_STAT_SET       0x1988c30
#define RVA_STAT_GET       0x1985b60
#define RVA_STAT_INDEX     0x1985be0
#define STAT_NONE          0xffff
#define STATS_OWNER_BOARD  0x20
#define STATS_BOARD_STATS  0xf0
#define STATS_OF_PLAYER    6          /* in its table */

/* beside what players are told, the game has a total of its own for each
   number. it adds to that and hands on the sum */
#define RVA_STATS_MODULE   0x5bd57e8  /* of the running match, or 0 */
#define MODULE_TOTALS      0x140      /* a list with a row for each player */
#define TOTALS_ROW_SIZE    0x60

typedef struct {
    int32_t total;
    uint32_t pad;
    uint16_t index;
    uint8_t rest[22];
} StatTotal;
typedef struct { StatTotal *first, *end; } StatTotals;

typedef uint64_t (*StatsOfFn)(uint64_t stats, uint32_t player);
typedef uint64_t (*StatSetFn)(uint64_t of, const char *name, int32_t value);
typedef int32_t (*StatGetFn)(uint64_t of, const char *name);
typedef uint16_t (*StatIndexFn)(uint64_t of, const char *name);

/* what the running mode calls the score, or NULL */
static const char *PlayerScoreName(void) {
    ScoreEntity any;
    if (ScoreLast(SCORE_LOST, &any)) return "inround_scoreb_value_cq";
    if (ScoreLast(SCORE_ATTACK, &any)) return "inround_scoreb_value_bt";
    return NULL;
}

/* game thread: the numbers of a player, by their place on the server */
static uint64_t PlayerStats(uint32_t player) {
    uint64_t owner = *(uint64_t *)ImgAddr(RVA_STATS_OWNER);
    uint64_t board = owner ? *(uint64_t *)(owner + STATS_OWNER_BOARD) : 0;
    uint64_t stats = board ? *(uint64_t *)(board + STATS_BOARD_STATS) : 0;
    if (!stats || *(uint64_t *)stats != ImgAddr(RVA_STATS_VT)) return 0;
    return ((StatsOfFn)(*(uint64_t **)stats)[STATS_OF_PLAYER])(stats, player);
}

/* game thread: what the game adds to from now on */
static void PlayerSetTotal(uint32_t player, uint16_t index, int32_t total) {
    uint64_t module = *(uint64_t *)ImgAddr(RVA_STATS_MODULE);
    if (!module || index == STAT_NONE) return;
    const uint64_t *rows = (const uint64_t *)(module + MODULE_TOTALS);
    uint64_t row = rows[0] + (uint64_t)player * TOTALS_ROW_SIZE;
    if (!rows[0] || row + TOTALS_ROW_SIZE > rows[1]) return;
    const StatTotals *totals = (const StatTotals *)row;
    for (StatTotal *one = totals->first; one < totals->end; one++)
        if (one->index == index) one->total = total;
}

/* game thread: a number of a player, for them, the others and the game */
static void PlayerSetStat(uint32_t player, uint64_t stats, const char *name,
                          int32_t value) {
    uint16_t index = ((StatIndexFn)ImgAddr(RVA_STAT_INDEX))(stats, name);
    PlayerSetTotal(player, index, value);
    ((StatSetFn)ImgAddr(RVA_STAT_SET))(stats, name, value);
}

/* where a player is in the server's list, or -1 */
static int PlayerPlace(uint64_t player) {
    uint64_t manager = ServerPlayerMgr();
    if (!manager || !player) return -1;
    const uint64_t *slots = *(const uint64_t **)(manager + PM_SLOTS);
    int most = *(int32_t *)(manager + PM_MAXPLAYERS);
    for (int i = 0; slots && i < most; i++)
        if (slots[i] == player) return i;
    return -1;
}
