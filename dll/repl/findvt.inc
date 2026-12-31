
/* find live objects by their vtable, so a provider built before
   the hook was armed can still be recovered */
static void CmdFindVt(Resp *r, const char *line) {
    char as[64] = {0}, ms[16] = {0};
    sscanf(line, "%*s %63s %15s", as, ms);
    if (!as[0]) {
        RAppend(r, "usage: findvt <vtable> [max]\n");
        return;
    }
    uint64_t want = ParseAddr(as);
    int max = ms[0] ? (int)strtol(ms, NULL, 10) : 12;
    int found = 0;
    MEMORY_BASIC_INFORMATION mbi;
    uint8_t *p = 0;
    while (VirtualQuery(p, &mbi, sizeof mbi) == sizeof mbi) {
        uint8_t *next = (uint8_t *)mbi.BaseAddress + mbi.RegionSize;
        int usable = (mbi.State == MEM_COMMIT) &&
                     (mbi.Protect == PAGE_READWRITE ||
                      mbi.Protect == PAGE_EXECUTE_READWRITE) &&
                     mbi.RegionSize <= 0x40000000;
        if (usable) {
            uint64_t *scan = (uint64_t *)mbi.BaseAddress;
            size_t count = mbi.RegionSize / 8;
            for (size_t i = 0; i < count && found < max; i++) {
                if (scan[i] != want) continue;
                RAppend(r, "  %p\n", (void *)&scan[i]);
                found++;
            }
        }
        if (found >= max || next <= p) break;
        p = next;
    }
    RAppend(r, "%d object(s) with vtable %p\n", found, (void *)want);
}
