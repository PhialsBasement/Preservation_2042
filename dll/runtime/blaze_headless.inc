/* The absent local client cannot acknowledge unload. The native server
 * waits on both acknowledgements before disposing of its old manager.
 * Run only from DsTick, on the game thread, after level loading finished.
 */
#define RVA_HEADLESS_SHUTDOWN_ACK 0x2571cb0
typedef void (*DsHeadlessAckFn)(uint64_t server);

static int DsHeadlessReadAt(uint64_t base, size_t offset, void *out,
                          size_t size) {
    if (!base || offset > UINTPTR_MAX - base) return 0;
    return DsReadNative(base + offset, out, size);
}

/* The callback is the verified native function in production; isolated
 * tests substitute a recorder operating on synthetic memory. Returns the
 * manager acknowledged, or zero when this transition is not ready. */
static uint64_t DsHeadlessShutdownAck(int headless, DsHeadlessAckFn invoke) {
    uint64_t client, creator, server, current, engine, loader;
    uint32_t state, load_state;
    uint8_t flags[0x30];
    if (!headless || !invoke) return 0;
    if (!DsReadNative(ImgAddr(RVA_CLIENT_PTR), &client, sizeof client) ||
        !DsHeadlessReadAt(client, CLIENT_STATE, &state, sizeof state) ||
        state != 5 ||
        !DsHeadlessReadAt(client, CLIENT_CREATOR, &creator, sizeof creator) ||
        !DsHeadlessReadAt(creator, 0x100, &server, sizeof server) ||
        !DsHeadlessReadAt(server, 0xc0, flags, sizeof flags)) return 0;
    memcpy(&engine, flags, sizeof engine);
    memcpy(&loader, flags + 0x28, sizeof loader);
    if (!flags[0x09] || !flags[0x22] || loader ||
        (flags[0x24] && flags[0x25])) return 0;
    if (!DsHeadlessReadAt(server, 0x70, &current, sizeof current) || !current ||
        !DsHeadlessReadAt(engine, 0x3978, &load_state, sizeof load_state) ||
        load_state != LOADER_DONE) return 0;

    /* Require the headless no-connect path to still be installed. State 5
     * alone also occurs in normal clients, which must send their own ack. */
    static const uint8_t no_connect[] = {0x90, 0x90, 0x90, 0x90, 0x90};
    static const uint8_t idle_bail[] = {0xe9, 0xf9, 0, 0, 0, 0x90};
    static const uint8_t native_ack[] = {
        0x48, 0x8b, 0x81, 0xe8, 0, 0, 0, 0x48, 0x85, 0xc0, 0x74, 0x07,
        0xc6, 0x80, 0x52, 0x01, 0, 0, 0x01, 0x66, 0xc7, 0x81, 0xe4,
        0, 0, 0, 0x01, 0x01, 0xc3,
    };
    uint8_t code[sizeof native_ack];
    if (!DsReadNative(ImgAddr(RVA_CONNECT_CALL), code, sizeof no_connect) ||
        memcmp(code, no_connect, sizeof no_connect) ||
        !DsReadNative(ImgAddr(RVA_IDLE_BAIL), code, sizeof idle_bail) ||
        memcmp(code, idle_bail, sizeof idle_bail) ||
        !DsReadNative(ImgAddr(RVA_HEADLESS_SHUTDOWN_ACK), code, sizeof code) ||
        memcmp(code, native_ack, sizeof native_ack)) return 0;

    invoke(server);
    return server;
}
