/* ---- cert bypass: force _ProtoSSLVerifyCertificate to return 0 ---- */

static uint8_t *g_certPatchAt = NULL;

/* cmp byte[rbp+0x788](bAllowAnyCert), r13b ; jne <bypass> : force the
   jne to an unconditional jmp so cert verify is always bypassed */
static const uint8_t BYPASS_SIG[9] =
    { 0x44, 0x38, 0xAD, 0x88, 0x07, 0x00, 0x00, 0x0F, 0x85 };

static uint8_t *FindBytes(const uint8_t *pat, int n) {
    for (int s = 0; s < g_nsections; s++) {
        uint32_t ch = g_sections[s].chars;
        if (!(ch & IMAGE_SCN_MEM_EXECUTE) &&
            !(ch & IMAGE_SCN_CNT_CODE)) continue;
        uint8_t *base = g_sections[s].base;
        size_t sz = g_sections[s].size;
        if ((int)sz < n) continue;
        for (size_t i = 0; i + n <= sz; i++)
            if (memcmp(base + i, pat, n) == 0)
                return base + i;
    }
    return NULL;
}

/* Glacier's gate lives in the same TLS certificate handler as
   Kingston's, but its context grew: bAllowAnyCert sits at +0x1114,
   and the compiler used a short jne, whose target skips the two
   chain-verification calls. Failure of those is the only source of
   alert 46 (certificate_unknown) in the handler, so forcing the
   jump bypasses verification. Unique in the bf6 image. */
static const uint8_t GLA_BYPASS_SIG[8] =
    { 0x44, 0x38, 0xA6, 0x14, 0x11, 0x00, 0x00, 0x75 };

static int CertBypassApply(char *note, size_t notelen) {
    uint8_t *site = FindBytes(BYPASS_SIG, 9);
    const char *which = "bAllowAnyCert";
    int shortform = 0;
    /* Glacier's gate is a short jne against r12b, found only inside
       a Battlefield 6 install, leaving Kingston's path as it was */
    if (!site && TitleIsGlacier()) {
        site = FindBytes(GLA_BYPASS_SIG, 8);
        which = "Glacier bAllowAnyCert";
        shortform = 1;
    }
    if (!site) {
        snprintf(note, notelen, "bAllowAnyCert branch not found");
        return 0;
    }
    uint8_t *jcc = site + 7;              /* the conditional jump */
    DWORD old;
    if (shortform) {
        /* 75 rel8 -> eb rel8: same target, unconditional */
        if (!VirtualProtect(jcc, 1, PAGE_EXECUTE_READWRITE, &old)) {
            snprintf(note, notelen, "VirtualProtect failed at %p", (void *)jcc);
            return 0;
        }
        jcc[0] = 0xEB;
        VirtualProtect(jcc, 1, old, &old);
        FlushInstructionCache(GetCurrentProcess(), jcc, 1);
        g_certPatchAt = jcc;
        snprintf(note, notelen, "site=%p jne->jmp %s bypass",
                 (void *)jcc, which);
        return 1;
    }
    /* 0F 85 rel32 -> e9 rel32+1 ; 90: jmp is one byte shorter */
    int32_t rel;
    memcpy(&rel, jcc + 2, 4);
    rel += 1;
    uint8_t patch[6];
    patch[0] = 0xE9;
    memcpy(patch + 1, &rel, 4);
    patch[5] = 0x90;
    if (!VirtualProtect(jcc, 6, PAGE_EXECUTE_READWRITE, &old)) {
        snprintf(note, notelen, "VirtualProtect failed at %p", (void *)jcc);
        return 0;
    }
    memcpy(jcc, patch, 6);
    VirtualProtect(jcc, 6, old, &old);
    FlushInstructionCache(GetCurrentProcess(), jcc, 6);
    g_certPatchAt = jcc;
    snprintf(note, notelen, "site=%p jne->jmp %s bypass",
             (void *)jcc, which);
    return 1;
}

static void CmdCertBypass(Resp *r) {
    char note[160];
    int ok = CertBypassApply(note, sizeof(note));
    RAppend(r, "%s: %s\n", ok ? "certbypass ok" : "certbypass FAILED", note);
}
