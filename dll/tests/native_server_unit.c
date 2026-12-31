#include <windows.h>
#include <assert.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include "../bf2042_cfg.h"

static void rlog(const char *message) { (void)message; }
static int g_headlessActive;
static int HeadlessRequested(void) { return 1; }
static void maybe_start_repl(void);
#include "../shim/native_server.inc"

#define IMAGE_SIZE 0x6000000
static unsigned char *base;
static char order[512];

static void note(const char *what) {
    strcat(order, what);
    strcat(order, " ");
}

static void maybe_start_repl(void) { note("runtime"); }

static void page(size_t rva) {
    assert(VirtualAlloc(base + (rva & ~(size_t)0xfff), 0x2000,
                        MEM_COMMIT, PAGE_EXECUTE_READWRITE));
}

/* mov rax, target ; jmp rax */
static void route(size_t rva, void *target) {
    unsigned char jump[12] = {0x48, 0xb8, 0,0,0,0,0,0,0,0, 0xff, 0xe0};
    memcpy(jump + 2, &target, 8);
    page(rva);
    memcpy(base + rva, jump, sizeof jump);
}

static void put(size_t rva, uint64_t value) {
    page(rva);
    memcpy(base + rva, &value, 8);
}

static uint64_t image(size_t rva) { return (uint64_t)(uintptr_t)base + rva; }

static uint64_t game[0x240 / 8], app[0x700 / 8], desc[8], list[2];
static uint64_t online[0x110 / 8], plain[4], plain_vt[64];
static uint64_t extra[4], extra_vt[64], game_list[2], game_modules[2];
static uint64_t modules[2], owner[4], root, context[2], settings[0x200 / 8];
static uint64_t current = 0x777;

static void begin(uint32_t phase) { assert(phase == 3); note("begin"); }
static void end(uint32_t phase, uint8_t flag) {
    assert(phase == 3 && flag == 0);
    note("end");
}
static void prepare(void) { note("prepare"); }
static void make_context(void) {
    put(NS_CONTEXT, (uint64_t)(uintptr_t)context);
    note("context");
}
static uint64_t use_context(uint64_t next) {
    uint64_t was = current;
    current = next;
    return was;
}
static void shared(uint64_t jobs, uint8_t render) {
    assert(jobs == 0x1234 && render == 0);
    note("shared");
}
static void statics(void) { note("statics"); }
static void plain_init(uint64_t module, void *render) {
    assert(module == (uint64_t)(uintptr_t)plain);
    assert(*(uint8_t *)render == 0);
    assert(current == (uint64_t)(uintptr_t)context + 8);
    note("plain.init");
}
/* a plain module's table ends early: what follows is other data */
static uint8_t past_the_table(uint64_t module, void *d, void *out) {
    (void)module; (void)d; (void)out;
    assert(!"called past a short module table");
    return 0;
}
static uint8_t extra_online(uint64_t module, void *d, void *out) {
    (void)d; (void)out;
    assert(module == (uint64_t)(uintptr_t)extra);
    note("extra.online");
    return 0;
}
static void online_init(uint64_t module, void *render) {
    (void)render;
    *(uint64_t *)(uintptr_t)(module + 0xc0) = (uint64_t)(uintptr_t)owner;
    note("online.init");
}
static uint8_t online_start(uint64_t module, void *d, void *out) {
    uint64_t *fields = d;
    assert(fields[0] == 45);
    assert(fields[1] == (uint64_t)(uintptr_t)game + 8);
    assert(fields[2] == game[0x38 / 8] && fields[3] == game[0x40 / 8]);
    owner[1] = (uint64_t)(uintptr_t)&root;
    ((uint64_t *)out)[1] = module + 0x10;
    note("online.start");
    return 1;
}
static void online_relay(uint64_t module, void *arg) {
    (void)arg;
    assert(module == (uint64_t)(uintptr_t)online);
    note("online.relay");
}
static void first(uint64_t who, void *update) {
    int64_t *times = update;
    assert(who == (uint64_t)(uintptr_t)owner);
    assert(times[2] >= 0 && times[2] <= 250000000);
    assert(current == (uint64_t)(uintptr_t)context + 8);
    note("first");
}
static void last(uint64_t who, void *update) {
    (void)update;
    assert(who == (uint64_t)(uintptr_t)owner);
    note("last");
}
static void real_tick(uint64_t who) {
    assert(who == (uint64_t)(uintptr_t)game);
    assert(current == 0x777);
    note("tick");
}

static void build_image(void) {
    for (size_t i = 0; i < sizeof NS_SITES / sizeof NS_SITES[0]; i++) {
        page(NS_SITES[i].rva);
        memcpy(base + NS_SITES[i].rva, NS_SITES[i].bytes, 8);
    }
    for (size_t i = 0; i < sizeof NS_TABLE / sizeof NS_TABLE[0]; i++)
        put(NS_TABLE[i].slot, image(NS_TABLE[i].target));
}

int main(void) {
    /* off by default, and off where headless did not install */
    SetEnvironmentVariableA("BF2042_NATIVE_SERVER", "0");
    install_native_server();
    SetEnvironmentVariableA("BF2042_NATIVE_SERVER", "1");
    install_native_server();
    assert(!g_nsBase);

    base = VirtualAlloc(NULL, IMAGE_SIZE, MEM_RESERVE, PAGE_NOACCESS);
    assert(base);
    size_t init = NS_GAME_VT + NS_SLOT_INIT, tick = NS_GAME_VT + NS_SLOT_TICK;

    /* every single difference must leave both slots alone */
    for (size_t i = 0; i < sizeof NS_SITES / sizeof NS_SITES[0]; i++) {
        build_image();
        base[NS_SITES[i].rva] ^= 1;
        assert(!NativeServerApply(base));
        assert(NsRead(image(init)) == image(NS_CLIENT_INIT));
        assert(NsRead(image(tick)) == image(NS_TICK));
    }
    for (size_t i = 0; i < sizeof NS_TABLE / sizeof NS_TABLE[0]; i++) {
        build_image();
        base[NS_TABLE[i].slot] ^= 1;
        assert(!NativeServerApply(base));
    }
    build_image();
    assert(NativeServerApply(base));
    assert(NsRead(image(init)) == (uint64_t)(uintptr_t)&NativeServerInit);
    assert(NsRead(image(tick)) == (uint64_t)(uintptr_t)&NativeServerTick);
    assert(!NativeServerApply(base)); /* a second pass finds its own work */

    route(NS_PHASE_BEGIN, begin);
    route(NS_PHASE_END, end);
    route(NS_PREPARE, prepare);
    route(NS_MAKE_CONTEXT, make_context);
    route(NS_USE_CONTEXT, use_context);
    route(NS_SHARED_STATE, shared);
    route(NS_STATICS, statics);
    route(NS_ONLINE_FIRST, first);
    route(NS_ONLINE_LAST, last);
    route(NS_TICK, real_tick);
    put(NS_RENDER_CACHE, (uint64_t)(uintptr_t)settings);
    put(NS_ONLINE_VT + NS_MOD_INIT, (uint64_t)(uintptr_t)online_init);
    put(NS_ONLINE_VT + NS_MOD_ONLINE, (uint64_t)(uintptr_t)online_start);
    put(NS_ONLINE_VT + NS_MOD_RELAY, (uint64_t)(uintptr_t)online_relay);
    FlushInstructionCache(GetCurrentProcess(), base, IMAGE_SIZE);

    plain_vt[NS_MOD_INIT / 8] = (uint64_t)(uintptr_t)plain_init;
    plain_vt[NS_MOD_ONLINE / 8] = (uint64_t)(uintptr_t)past_the_table;
    plain[0] = (uint64_t)(uintptr_t)plain_vt;
    extra_vt[NS_MOD_ONLINE / 8] = (uint64_t)(uintptr_t)extra_online;
    extra[0] = (uint64_t)(uintptr_t)extra_vt;
    online[0] = image(NS_ONLINE_VT);
    modules[0] = (uint64_t)(uintptr_t)plain;
    modules[1] = (uint64_t)(uintptr_t)online;
    list[0] = (uint64_t)(uintptr_t)modules;
    list[1] = (uint64_t)(uintptr_t)(modules + 2);
    game[NS_GAME_MODULES / 8] = (uint64_t)(uintptr_t)list;
    game_modules[0] = (uint64_t)(uintptr_t)extra;
    game_modules[1] = (uint64_t)(uintptr_t)online;
    game_list[0] = (uint64_t)(uintptr_t)game_modules;
    game_list[1] = (uint64_t)(uintptr_t)(game_modules + 2);
    game[NS_GAME_LIST / 8] = (uint64_t)(uintptr_t)game_list;
    *(uint32_t *)((uint8_t *)game + NS_GAME_RATE) = 45;
    desc[1] = (uint64_t)(uintptr_t)app;
    desc[3] = 0x1234;

    /* an unknown app is refused before anything is called */
    assert(NativeServerInit((uint64_t)(uintptr_t)game,
                            (uint64_t)(uintptr_t)desc) == 0);
    assert(!order[0]);

    app[0] = image(NS_APP_VT);
    assert(NativeServerInit((uint64_t)(uintptr_t)game,
                            (uint64_t)(uintptr_t)desc) == 1);
    assert(!strcmp(order, "runtime begin prepare context plain.init online.init "
                          "shared statics extra.online online.start "
                          "online.relay end "));
    assert(((uint8_t *)app)[NS_APP_SERVER] == 1);
    assert(game[0xf0 / 8] == 0 && game[0x80 / 8] == 0);
    assert(current == 0x777);

    order[0] = 0;
    NativeServerTick((uint64_t)(uintptr_t)game);
    assert(!strcmp(order, "first tick last "));
    assert(current == 0x777);

    owner[1] = 0; /* no online root: the simulation still runs */
    order[0] = 0;
    NativeServerTick((uint64_t)(uintptr_t)game);
    assert(!strcmp(order, "tick "));
    puts("native server checks passed: mismatches refused, start order, "
         "no client, server flag, frame order and context restored");
    return 0;
}
