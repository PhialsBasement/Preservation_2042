/* scratch memory to build arguments in */
static void CmdAlloc(Resp *r, const char *line) {
    char ss[32]={0};
    sscanf(line, "%*s %31s", ss);
    uint64_t n = ss[0] ? ParseHex(ss) : 0x1000;
    if (n < 8 || n > 0x100000) { RAppend(r, "size 8..100000\n"); return; }
    void *p = VirtualAlloc(NULL, (SIZE_T)n, MEM_COMMIT | MEM_RESERVE,
                           PAGE_READWRITE);
    if (!p) { RAppend(r, "alloc failed %lu\n", GetLastError()); return; }
    memset(p, 0, (size_t)n);
    RAppend(r, "alloc %llx bytes at %p\n", (unsigned long long)n, p);
}
