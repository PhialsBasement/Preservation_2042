/* Headless hosting retains the working client/service bootstrap, but never
 * connects its local player. Enable=0 alone suppresses BFUISystem while the
 * menu connection still replicates DiceUI entities that require it.
 *
 * Install at dinput8 import time, before application settings/init. Do not
 * select app.isServer: its game-init virtual is a stub in this retail build.
 * RVA_CONNECT_CALL / RVA_IDLE_BAIL match hostlocal's existing noconnect mode.
 */
typedef struct {
    size_t rva;
    SIZE_T length;
    unsigned char original[12];
    unsigned char replacement[12];
} HeadlessPatch;

static const HeadlessPatch HEADLESS_PATCHES[] = {
    /* Enter the engine's settings-time Render.Enable=0 block. */
    { 0x35edd0, 6,
      {0x0f,0x84,0xd9,0x00,0x00,0x00},
      {0x90,0x90,0x90,0x90,0x90,0x90} },
    /* After that store, restore the settings-manager RCX and continue the
     * normal client settings branch at35eeaf, not serverInstancePath. */
    { 0x35ee04, 12,
      {0x45,0x33,0xc0,0x33,0xd2,0x48,0x8d,0x0d,0x10,0xf8,0x3a,0x04},
      {0x48,0x8b,0x0d,0x35,0x63,0xa0,0x05,0xe9,0x9f,0x00,0x00,0x00} },
    /* Do not connect the local client to the initial menu server. The
     * creator and its level-load kick precede this call and remain intact. */
    { 0x259ab74, 5,
      {0xe8,0x77,0x46,0xfc,0xff},
      {0x90,0x90,0x90,0x90,0x90} },
    /* Retain state6 with an idle link, as hostlocal noconnect already does. */
    { 0x259e5e2, 6,
      {0x0f,0x85,0xf8,0x00,0x00,0x00},
      {0xe9,0xf9,0x00,0x00,0x00,0x90} },
    /* Native synthetic window; its +0x20 create inserts the window object
     * in the engine map without CreateWindowExW. */
    { 0x10cd9255, 4,
      {0xa6,0x2c,0x08,0x7d}, {0x5f,0xf8,0xa9,0xc3} },
    /* SharedSurface's usual initializer only copies the descriptor. Use the
     * layout-compatible Win32 initializer that ALSO posts message0x8007;
     * the existing main-thread pump then calls SharedSurface's own create.
     * These preferred-image pointers are rebased by HeadlessResolve below. */
    { 0x47738b8, 8,
      {0x90,0x69,0x80,0x40,0x01,0x00,0x00,0x00},
      {0x70,0x68,0x80,0x40,0x01,0x00,0x00,0x00} },
    /* Terrain module +0xa0 hands Enable to 150d618c0; with
     * Enable=0 it installs a no-op terrain system and no
     * terrain collision. Pass it 1: movzx ecx,[rdx] -> mov cl,1 */
    { 0x31ff966, 3,
      {0x0f,0xb6,0x0a}, {0xb1,0x01,0x90} },
    /* Terrain depends on system 0xb8a40747 (ResourceRef),
     * which render module +0xa0 builds only with Enable=1.
     * Give that one call 1; the next site reloads [rbx]. */
    { 0x11aa562d, 3,
      {0x0f,0xb6,0x0b}, {0xb1,0x01,0x90} },
    /* Build terrain layers as a server (S=1): CPU heightfield
     * only, TerrainManager job, full node load at level load.
     * Client layers stream only around camera views. */
    { 0x31ffc7f, 4,
      {0x0f,0xb6,0x4e,0x10}, {0xb1,0x01,0x90,0x90} },
    /* Terrain registry module's S flag feeds the CPU
     * heightfield factories and [0x1460e8ba1], which marks
     * nodes for the server's full load. Force S=1. */
    { 0x11111b5a, 4,
      {0x0f,0xb6,0x49,0x18}, {0xb1,0x01,0x90,0x90} },
};

static void HeadlessResolve(unsigned char *base, HeadlessPatch *patches) {
    memcpy(patches, HEADLESS_PATCHES, sizeof HEADLESS_PATCHES);
    uintptr_t old_init = (uintptr_t)base + 0x806990;
    uintptr_t new_init = (uintptr_t)base + 0x806870;
    memcpy(patches[5].original, &old_init, 8);
    memcpy(patches[5].replacement, &new_init, 8);
}

/* Returns1 on success,0 on mismatch/protection failure. Check the whole set
 * before writing; make every needed page writable before the first change.
 * Caller runs during process attach, before engine execution at these sites.
 */
static int HeadlessApply(unsigned char *base, SIZE_T image_size) {
    enum { count = sizeof HEADLESS_PATCHES / sizeof HEADLESS_PATCHES[0] };
    HeadlessPatch patches[count];
    HeadlessResolve(base, patches);
    DWORD protection[count];
    unsigned char changed[count] = {0};
    for (int i = 0; i < count; i++) {
        const HeadlessPatch *p = &patches[i];
        if (p->rva > image_size || p->length > image_size - p->rva)
            return 0;
        MEMORY_BASIC_INFORMATION region;
        if (!VirtualQuery(base + p->rva, &region, sizeof region) ||
            region.State != MEM_COMMIT ||
            (region.Protect & (PAGE_GUARD | PAGE_NOACCESS)) ||
            p->length > region.RegionSize -
                (SIZE_T)(base + p->rva - (unsigned char *)region.BaseAddress))
            return 0;
        if (!memcmp(base + p->rva, p->replacement, p->length)) continue;
        if (memcmp(base + p->rva, p->original, p->length)) return 0;
        changed[i] = 1;
    }
    int i;
    for (i = 0; i < count; i++) {
        const HeadlessPatch *p = &patches[i];
        if (changed[i] && !VirtualProtect(base + p->rva, p->length,
                                          PAGE_EXECUTE_READWRITE,
                                          &protection[i]))
            break;
    }
    int ready = i == count;
    if (ready) {
        for (int j = 0; j < count; j++) {
            const HeadlessPatch *p = &patches[j];
            if (changed[j]) memcpy(base + p->rva, p->replacement, p->length);
        }
    }
    /* Reverse order matters when two patches share a protection page. */
    while (i-- > 0) {
        const HeadlessPatch *p = &patches[i];
        DWORD ignored;
        if (!changed[i]) continue;
        if (ready)
            FlushInstructionCache(GetCurrentProcess(), base + p->rva, p->length);
        VirtualProtect(base + p->rva, p->length, protection[i], &ignored);
    }
    return ready;
}

static int HeadlessRequested(void) {
    char parent[32];
    if (!CfgOn("BF2042_HEADLESS")) return 0;
    return CfgOn("BF2042_SERVER_ONLY") ||
           (CfgGet("BF2042_SERVER_OF", parent, sizeof parent) > 0 && parent[0]);
}

static void install_headless(void) {
    if (!HeadlessRequested()) return;
    unsigned char *base = (unsigned char *)GetModuleHandleA(NULL);
    if (!base) return;
    const IMAGE_DOS_HEADER *dos = (const IMAGE_DOS_HEADER *)base;
    if (dos->e_magic != IMAGE_DOS_SIGNATURE) return;
    const IMAGE_NT_HEADERS *nt = (const IMAGE_NT_HEADERS *)(base + dos->e_lfanew);
    if (nt->Signature != IMAGE_NT_SIGNATURE) return;
    if (!HeadlessApply(base, nt->OptionalHeader.SizeOfImage)) {
        rlog("headless: required code did not match or was not writable; no new patches applied");
        return;
    }
    g_headlessActive = 1;
    rlog("headless: early render disable, full terrain system, local-client noconnect and synthetic window installed; live hosting validation required");
}
