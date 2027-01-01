/* How many bots "bots fill" asks for, in a made up game image. */
#include "../bf2042_repl.c"
#include <assert.h>

#define IMAGE_SIZE 0x6100000

static uint8_t g_spawn[0x40], g_settings[0x100];
static uint64_t g_manager[0x20], g_buckets[3], g_nodes[2][3];
static uint64_t g_world[0x40];
static uint8_t g_players[0x800];

static void MakeGame(const char *mode, int seats) {
    if (!g_imageBase)
        g_imageBase = VirtualAlloc(NULL, IMAGE_SIZE,
                                   MEM_COMMIT | MEM_RESERVE, PAGE_READWRITE);
    assert(g_imageBase);
    /* the settings manager: one bucket holding both objects */
    uint64_t keys[2] = { ImgAddr(RVA_AISPAWN_SETTINGS),
                         ImgAddr(RVA_GAMESETTINGS) };
    uint64_t objects[2] = { (uint64_t)g_spawn, (uint64_t)g_settings };
    for (int i = 0; i < 2; i++) {
        g_nodes[i][0] = keys[i];
        g_nodes[i][1] = objects[i];
        g_nodes[i][2] = i ? 0 : (uint64_t)g_nodes[1];
    }
    g_buckets[0] = (uint64_t)g_nodes[0];
    g_buckets[1] = 0;
    *(uint64_t *)((uint8_t *)g_manager + 0xc8) = (uint64_t)g_buckets;
    *(uint32_t *)((uint8_t *)g_manager + 0xd0) = 1;
    *(uint64_t *)ImgAddr(RVA_SETTINGS_MGR) = (uint64_t)g_manager;
    *(const char **)(g_settings + GS_LAYERINCL) = mode;
    /* and a server with that many seats */
    *(uint64_t *)((uint8_t *)g_world + WORLD_PLAYERMGR2) =
        (uint64_t)g_players;
    *(int32_t *)(g_players + PM_MAXPLAYERS) = seats;
    *(uint64_t *)ImgAddr(RVA_SERVER_ENGINE) = (uint64_t)g_world;
}

static void Want(Resp *r, const char *line, int bots) {
    r->len = 0;
    CmdBots(r, line);
    int team1 = *(int32_t *)(g_spawn + AISPAWN_TEAM1);
    int team2 = *(int32_t *)(g_spawn + AISPAWN_TEAM2);
    if (team1 != bots || team2 != bots || g_botWant != bots) {
        printf("FAIL %s: %d and %d, wanted %d\n%s\n", line, team1, team2,
               bots, r->buf);
        exit(1);
    }
}

int main(void) {
    Resp r;
    RInit(&r);
    MakeGame("GameMode=Breakthrough", 128);
    /* alone it goes by what the mode has without an Arena */
    Want(&r, "bots fill", 30);
    /* told how large the teams are, it keeps six seats for people */
    Want(&r, "bots fill 62", 61);
    Want(&r, "bots fill 30", 30);
    Want(&r, "bots fill 0", 30);
    Want(&r, "bots fill 900", 30);
    Want(&r, "bots 12", 12);
    MakeGame("GameMode=Breakthrough", 64);
    Want(&r, "bots fill 62", 29);
    MakeGame("GameMode=Rush", 128);
    Want(&r, "bots fill 30", 30);
    r.len = 0;
    CmdBots(&r, "bots");
    assert(strstr(r.buf, "hold=30") && strstr(r.buf, "fill=30"));
    puts("PASS: bots fill goes by the team size it is given");
    return 0;
}
