static void CmdBase(Resp *r) {
    RAppend(r, "image base: %p\n", g_imageBase);
}

static void CmdSections(Resp *r) {
    RAppend(r, "%-10s %-18s %-12s %s\n",
            "name", "base", "size", "flags");
    for (int i = 0; i < g_nsections; i++) {
        Section *s = &g_sections[i];
        RAppend(r, "%-10s %p  0x%08zx   0x%08x",
                s->name, s->base, s->size, s->chars);
        if (s->chars & IMAGE_SCN_MEM_EXECUTE) RAppend(r, " X");
        if (s->chars & IMAGE_SCN_MEM_READ)    RAppend(r, " R");
        if (s->chars & IMAGE_SCN_MEM_WRITE)   RAppend(r, " W");
        RAppend(r, "\n");
    }
}

static void CmdModules(Resp *r) {
    HANDLE snap = CreateToolhelp32Snapshot(TH32CS_SNAPMODULE, 0);
    if (snap == INVALID_HANDLE_VALUE) {
        RAppend(r, "snapshot failed %lu\n", GetLastError());
        return;
    }
    MODULEENTRY32 me;
    me.dwSize = sizeof(me);
    int n = 0;
    if (Module32First(snap, &me)) {
        do {
            RAppend(r, "  %p  0x%08lx  %s\n",
                    me.modBaseAddr,
                    (unsigned long)me.modBaseSize,
                    me.szModule);
            n++;
        } while (Module32Next(snap, &me));
    }
    CloseHandle(snap);
    RAppend(r, "%d modules\n", n);
}

static void CmdScan(Resp *r, const char *needle) {
    size_t nlen = strlen(needle);
    if (nlen == 0) { RAppend(r, "usage: scan <string>\n"); return; }
    int found = 0;
    for (int s = 0; s < g_nsections; s++) {
        uint8_t *base = g_sections[s].base;
        size_t   sz   = g_sections[s].size;
        for (size_t i = 0; i + nlen <= sz; i++) {
            if (memcmp(base + i, needle, nlen) == 0) {
                char preview[80];
                size_t plen = 72;
                if (i + plen > sz) plen = sz - i;
                memcpy(preview, base + i, plen);
                preview[plen] = 0;
                for (size_t j = 0; j < plen; j++)
                    if (preview[j] < 32 || preview[j] > 126)
                        preview[j] = '.';
                RAppend(r, "  %p  %.8s+0x%zx  \"%s\"\n",
                        base + i, g_sections[s].name, i, preview);
                found++;
                if (found >= 50) {
                    RAppend(r, "  (truncated at 50)\n");
                    return;
                }
            }
        }
    }
    RAppend(r, "found %d matches\n", found);
}

/* scan committed ranges inside a window for raw bytes */
static void ScanWindow(Resp *r, uintptr_t wlo, uintptr_t whi,
                       const uint8_t *pat, int n) {
    int found = 0;
    if (whi <= wlo || n <= 0) { RAppend(r, "invalid scan range\n"); return; }
    AcquireSRWLockShared(&g_rangeLock);
    for (int k = 0; k < g_nranges; k++) {
        uintptr_t lo = g_ranges[k].lo, hi = g_ranges[k].hi;
        if (hi <= wlo || lo >= whi) continue;
        if (lo < wlo) lo = wlo;
        if (hi > whi) hi = whi;
        if ((size_t)(hi - lo) < (size_t)n) continue;
        for (uintptr_t a = lo; a + (uintptr_t)n <= hi; a++) {
            if (memcmp((void *)a, pat, n) == 0) {
                RAppend(r, "  %p\n", (void *)a);
                found++;
                if (found >= 60) {
                    RAppend(r, "  (truncated at 60)\n");
                    ReleaseSRWLockShared(&g_rangeLock);
                    return;
                }
            }
        }
    }
    ReleaseSRWLockShared(&g_rangeLock);
    RAppend(r, "found %d\n", found);
}

static void CmdScanR(Resp *r, const char *line) {
    char as[64] = {0}, ls[64] = {0};
    sscanf(line, "%*s %63s %63s", as, ls);
    const char *rest = line;
    for (int f = 0; f < 3 && *rest; f++) {
        while (*rest == ' ') rest++;
        while (*rest && *rest != ' ') rest++;
    }
    while (*rest == ' ') rest++;
    if (!as[0] || !ls[0] || !*rest) {
        RAppend(r, "usage: scanr <addr> <len> <string>\n");
        return;
    }
    uintptr_t base = (uintptr_t)ParseAddr(as);
    size_t len = (size_t)ParseHex(ls);
    ScanWindow(r, base, base + len, (const uint8_t *)rest, (int)strlen(rest));
}

static void CmdScanHex(Resp *r, const char *hexs) {
    uint8_t pat[64];
    int n = ParsePattern(hexs, pat, 64);
    if (n == 0) { RAppend(r, "usage: scanhex <hexbytes>\n"); return; }
    RAppend(r, "searching %d bytes...\n", n);
    int found = 0;
    for (int s = 0; s < g_nsections; s++) {
        uint8_t *base = g_sections[s].base;
        size_t sz = g_sections[s].size;
        if (sz < (size_t)n) continue;
        for (size_t i = 0; i + n <= sz; i++) {
            if (memcmp(base + i, pat, n) != 0) continue;
            RAppend(r, "  %p  %.8s+0x%zx\n",
                    base + i, g_sections[s].name, i);
            found++;
            if (found >= 40) goto done_sh;
        }
    }
done_sh:
    RAppend(r, "found %d\n", found);
}

static void CmdScanHexR(Resp *r, const char *line) {
    char as[64] = {0}, ls[64] = {0};
    int offset = 0;
    sscanf(line, "%*s %63s %63s %n", as, ls, &offset);
    const char *hs = line + offset;
    if (!offset || !*hs) {
        RAppend(r, "usage: scanhexr <addr> <len> <hexbytes>\n");
        return;
    }
    uint8_t pat[64];
    int n = ParsePattern(hs, pat, 64);
    if (n == 0) { RAppend(r, "bad hex\n"); return; }
    uintptr_t base = (uintptr_t)ParseAddr(as);
    size_t len = (size_t)ParseHex(ls);
    RAppend(r, "searching %d bytes in %p..%p\n",
            n, (void *)base, (void *)(base + len));
    ScanWindow(r, base, base + len, pat, n);
}

static uint8_t g_patchOrig[64];
static uint8_t *g_patchAt = NULL;
static int g_patchLen = 0;

static void CmdPatch(Resp *r, const char *line) {
    char as[64] = {0};
    int offset = 0;
    sscanf(line, "%*s %63s %n", as, &offset);
    const char *hs = line + offset;
    if (!offset || !*hs) {
        RAppend(r, "usage: patch <addr> <hexbytes>\n");
        return;
    }
    uint8_t *addr = (uint8_t *)ParseAddr(as);
    uint8_t buf[64];
    int n = ParsePattern(hs, buf, 64);
    if (n == 0) { RAppend(r, "bad hex\n"); return; }

    DWORD old;
    if (!VirtualProtect(addr, n, PAGE_EXECUTE_READWRITE, &old)) {
        RAppend(r, "VirtualProtect failed %lu\n", GetLastError());
        return;
    }
    memcpy(g_patchOrig, addr, n);
    g_patchAt = addr;
    g_patchLen = n;
    memcpy(addr, buf, n);
    VirtualProtect(addr, n, old, &old);
    FlushInstructionCache(GetCurrentProcess(), addr, n);
    RAppend(r, "patched %d bytes at %p\n", n, addr);
}

static void CmdUnpatch(Resp *r) {
    if (!g_patchAt) { RAppend(r, "nothing patched\n"); return; }
    DWORD old;
    if (!VirtualProtect(g_patchAt, g_patchLen, PAGE_EXECUTE_READWRITE, &old)) {
        RAppend(r, "restore failed %lu\n", GetLastError()); return;
    }
    memcpy(g_patchAt, g_patchOrig, g_patchLen);
    VirtualProtect(g_patchAt, g_patchLen, old, &old);
    FlushInstructionCache(GetCurrentProcess(), g_patchAt, g_patchLen);
    RAppend(r, "restored %d bytes at %p\n", g_patchLen, g_patchAt);
    g_patchAt = NULL;
}

static void CmdXref(Resp *r, const char *addrStr) {
    uint8_t *target = (uint8_t *)ParseAddr(addrStr);
    RAppend(r, "scanning for LEA refs to %p...\n", target);
    int found = 0;
    for (int s = 0; s < g_nsections; s++) {
        uint32_t ch = g_sections[s].chars;
        if (!(ch & IMAGE_SCN_MEM_EXECUTE) &&
            !(ch & IMAGE_SCN_CNT_CODE)) continue;
        uint8_t *base = g_sections[s].base;
        size_t   sz   = g_sections[s].size;
        if (sz < 7) continue;
        for (size_t i = 0; i <= sz - 7; i++) {
            uint8_t b0 = base[i];
            if (b0 != 0x48 && b0 != 0x4c) continue;
            if (base[i+1] != 0x8d) continue;
            uint8_t modrm = base[i+2];
            if ((modrm & 0xc7) != 0x05) continue;
            int32_t disp;
            memcpy(&disp, base + i + 3, 4);
            uint8_t *ref = base + i + 7 + disp;
            if (ref == target) {
                int reg = (modrm >> 3) & 7;
                if (b0 == 0x4c) reg += 8;
                static const char *rnames[] = {
                    "rax","rcx","rdx","rbx","rsp","rbp","rsi","rdi",
                    "r8","r9","r10","r11","r12","r13","r14","r15"
                };
                RAppend(r, "  LEA %s, [rip+0x%x] at %p "
                        "(%.8s+0x%zx)\n",
                        rnames[reg], (unsigned)disp,
                        base + i, g_sections[s].name, i);
                found++;
                if (found >= 30) goto done;
            }
        }
    }
done:
    RAppend(r, "found %d refs\n", found);
}

static void CmdRead(Resp *r, uint8_t *addr, int len) {
    if (len <= 0) { RAppend(r, "length must be positive\n"); return; }
    if (len > 4096) len = 4096;
    if (!CanRead(addr, len)) {
        RAppend(r, "cannot read %d bytes at %p (unmapped)\n", len, addr);
        return;
    }
    RAppend(r, "dumping %d bytes at %p:\n", len, addr);
    for (int row = 0; row < len; row += 16) {
        RAppend(r, "  %p: ", addr + row);
        char ascii[17];
        int cols = (len - row < 16) ? len - row : 16;
        for (int c = 0; c < cols; c++) {
            uint8_t b = addr[row + c];
            RAppend(r, "%02x ", b);
            ascii[c] = (b >= 32 && b <= 126) ? (char)b : '.';
        }
        ascii[cols] = 0;
        for (int c = cols; c < 16; c++) RAppend(r, "   ");
        RAppend(r, " %s\n", ascii);
    }
}

static void CmdReadStr(Resp *r, uint8_t *addr) {
    if (!CanRead(addr, 1)) {
        RAppend(r, "cannot read at %p (unmapped)\n", addr);
        return;
    }
    char buf[1024];
    int i = 0;
    while (i < 1023 && CanRead(addr + i, 1) && addr[i] != 0) {
        buf[i] = addr[i];
        i++;
    }
    buf[i] = 0;
    RAppend(r, "%p: \"%s\" (%d bytes)\n", addr, buf, i);
}

static void CmdDis(Resp *r, uint8_t *addr, int len) {
    if (len <= 0) { RAppend(r, "length must be positive\n"); return; }
    if (len > 512) len = 512;
    if (!CanRead(addr, len)) {
        RAppend(r, "cannot read %d bytes at %p (unmapped)\n", len, addr);
        return;
    }
    RAppend(r, "%d bytes at %p for disassembly:\n", len, addr);
    for (int row = 0; row < len; row += 16) {
        int cols = (len - row < 16) ? len - row : 16;
        RAppend(r, "%p: ", addr + row);
        for (int c = 0; c < cols; c++)
            RAppend(r, "%02x ", addr[row + c]);
        RAppend(r, "\n");
    }
}

static void CmdStrings(Resp *r, uint8_t *addr, size_t len) {
    if (len > 0x1000000) len = 0x1000000;
    if (!CanRead(addr, 1)) {
        RAppend(r, "cannot read at %p (unmapped)\n", addr);
        return;
    }
    int found = 0;
    size_t i = 0;
    while (i < len && found < 200) {
        if (!CanRead(addr + i, 1)) { i++; continue; }
        if (addr[i] >= 32 && addr[i] <= 126) {
            size_t start = i;
            while (i < len && CanRead(addr + i, 1) &&
                   addr[i] >= 32 && addr[i] <= 126) i++;
            size_t slen = i - start;
            if (slen >= 4) {
                char tmp[256];
                size_t cpy = slen > 255 ? 255 : slen;
                memcpy(tmp, addr + start, cpy);
                tmp[cpy] = 0;
                RAppend(r, "  %p: \"%s\"\n", addr + start, tmp);
                found++;
            }
        } else {
            i++;
        }
    }
    RAppend(r, "found %d strings\n", found);
}
