/* Resolve the already-constructed client Hub without a player login.
 * Native owner: OnlineRoot global -> OnlineManager's service map ->
 * Blaze service +0x98. See data/headless-login-live-trace.md.
 * Read snapshots rather than walking unchecked or cached heap pointers:
 * startup can publish the owner before its children are ready.
 */
static int DsReadNative(uint64_t address, void *out, SIZE_T size) {
    SIZE_T got = 0;
    if (!address || size > UINTPTR_MAX - address) return 0;
    return ReadProcessMemory(GetCurrentProcess(), (const void *)address,
                             out, size, &got) && got == size;
}

static uint64_t DsDiscoverClientHub(void) {
    uint64_t owner, vt, node, service = 0, hub;
    if (!DsReadNative(ImgAddr(0x5bdd6b0), &owner, sizeof owner) ||
        !DsReadNative(owner, &vt, sizeof vt) ||
        vt != ImgAddr(0x47b0b48)) return 0; /* excludes smaller offline stub */
    if (!DsReadNative(owner + 0x380, &node, sizeof node)) return 0;
    const uint64_t key = ImgAddr(0x5fb69a0);
    /* Native map uses child[0] for larger keys, child[1] for smaller.
     * Bound traversal in case a partially updated map contains a cycle. */
    for (int depth = 0; node && node != owner + 0x370 && depth < 64; depth++) {
        uint64_t entry[6];
        if (!DsReadNative(node, entry, sizeof entry)) return 0;
        if (entry[4] == key) { service = entry[5]; break; }
        node = entry[entry[4] < key ? 0 : 1];
    }
    if (!service || !DsReadNative(service, &vt, sizeof vt) ||
        vt != ImgAddr(0x47f5c10) ||
        !DsReadNative(service + 0x98, &hub, sizeof hub)) return 0;

    uint8_t snapshot[0xc90];
    if (!DsReadNative(hub, snapshot, sizeof snapshot)) return 0;
    uint64_t primary, secondary, marker, api, cm;
    uint32_t client_type;
    memcpy(&primary, snapshot, 8);
    memcpy(&secondary, snapshot + 8, 8);
    memcpy(&marker, snapshot + 0xbd8, 8);
    memcpy(&client_type, snapshot + 0x534, 4);
    memcpy(&api, snapshot + 0x60, 8);
    memcpy(&cm, snapshot + 0x768, 8);
    if (primary != ImgAddr(0x4846a48) || secondary != ImgAddr(0x4846a70) ||
        marker != ImgAddr(0x4846cd0) || client_type != 0) return 0;

    /* The dedicated bootstrap copies API parameters and adapter config.
     * Wait for those to exist, and verify their Hub ownership. */
    uint64_t api_fields[0x80 / 8], cm_fields[3];
    uint8_t adapter[0x2a0];
    if (!DsReadNative(api, api_fields, sizeof api_fields) ||
        api_fields[1] != hub ||
        !DsReadNative(api_fields[0x38 / 8], adapter, sizeof adapter) ||
        !DsReadNative(cm, cm_fields, sizeof cm_fields) ||
        cm_fields[2] != hub) return 0;
    return hub;
}
