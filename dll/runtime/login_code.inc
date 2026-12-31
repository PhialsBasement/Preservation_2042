/* ---- logging in to a private server without EA's app ---- */

/* The game asks the EA app for a one time code twice, once for
 * Blaze and once for the gRPC services, and gives up when it gets
 * none. Each answer arrives at one of these. */
#define RVA_CODE_FOR_BLAZE 0x2a93f70
#define RVA_CODE_FOR_GRPC  0x15e7120
#define CODE_STOLEN        5

/* who asked, whether it worked, the code, then what is passed on */
typedef uint64_t (__attribute__((ms_abi)) *LoginCodeFn)(
    uint64_t who, uint32_t worked, const char *code, uint64_t client,
    uint64_t fifth, uint64_t sixth);

static char g_loginCode[48];
static LoginCodeFn g_codeForBlaze, g_codeForGrpc;

/* A real code never leaves for somebody's private server, and the
 * backend takes any. Both logins carry the same one, which is how
 * it knows they are the same player. */
static uint64_t __attribute__((ms_abi)) LoginCodeBlaze(
    uint64_t who, uint32_t worked, const char *code, uint64_t client,
    uint64_t fifth, uint64_t sixth) {
    (void)code;
    PLog("login: Blaze code, the EA app %s", worked ? "had one" : "had none");
    return g_codeForBlaze(who, 1, g_loginCode, client, fifth, sixth);
}

static uint64_t __attribute__((ms_abi)) LoginCodeGrpc(
    uint64_t who, uint32_t worked, const char *code, uint64_t client,
    uint64_t fifth, uint64_t sixth) {
    (void)code;
    PLog("login: gRPC code, the EA app %s", worked ? "had one" : "had none");
    return g_codeForGrpc(who, 1, g_loginCode, client, fifth, sixth);
}

static void LoginCodeJump(uint8_t *at, uint64_t to) {
    memcpy(at, "\xff\x25\0\0\0\0", 6);
    memcpy(at + 6, &to, 8);
}

static void LoginCodeRel(uint8_t *out, uint64_t from, uint64_t to) {
    int32_t rel = (int32_t)((int64_t)to - (int64_t)(from + CODE_STOLEN));
    out[0] = 0xe9;
    memcpy(out + 1, &rel, 4);
}

/* mov [rsp+10h], rbx opens both, and runs the same anywhere */
static int LoginCodeHook(uint64_t site, LoginCodeFn mine, LoginCodeFn *real) {
    static const uint8_t opening[CODE_STOLEN] = {0x48, 0x89, 0x5c, 0x24, 0x10};
    uint8_t jump[CODE_STOLEN];
    DWORD old;
    if (!CanRead((void *)site, CODE_STOLEN) ||
        memcmp((void *)site, opening, CODE_STOLEN)) return 0;
    uint8_t *stub = AllocNear(site);
    if (!stub) return 0;
    memcpy(stub, opening, CODE_STOLEN);
    LoginCodeJump(stub + CODE_STOLEN, site + CODE_STOLEN);
    LoginCodeJump(stub + 32, (uint64_t)(void *)mine);
    *real = (LoginCodeFn)(void *)stub;
    LoginCodeRel(jump, site, (uint64_t)(stub + 32));
    if (!VirtualProtect((void *)site, CODE_STOLEN, PAGE_EXECUTE_READWRITE,
                        &old)) return 0;
    memcpy((void *)site, jump, CODE_STOLEN);
    VirtualProtect((void *)site, CODE_STOLEN, old, &old);
    FlushInstructionCache(GetCurrentProcess(), (void *)site, CODE_STOLEN);
    return 1;
}

static int LoginCodeMake(void) {
    typedef BOOLEAN (WINAPI *RandomFn)(void *, ULONG);
    uint8_t bytes[16];
    HMODULE lib = LoadLibraryA("advapi32.dll");
    RandomFn fill = lib ? (RandomFn)(void *)GetProcAddress(
        lib, "SystemFunction036") : NULL;
    if (!fill || !fill(bytes, sizeof bytes)) return 0;
    int at = snprintf(g_loginCode, sizeof g_loginCode, "private-");
    for (int i = 0; i < 16; i++)
        at += snprintf(g_loginCode + at, sizeof g_loginCode - at, "%02x",
                       bytes[i]);
    return 1;
}

/* only for a player pointed at a private server */
static void LoginCodeInstall(void) {
    if (!CfgOn("BF2042_REDIRECT")) return;
    if (!LoginCodeMake()) {
        PLog("login: no random bytes, the EA app's code is used");
        return;
    }
    RefreshRanges();
    int blaze = LoginCodeHook(ImgAddr(RVA_CODE_FOR_BLAZE), LoginCodeBlaze,
                              &g_codeForBlaze);
    int grpc = LoginCodeHook(ImgAddr(RVA_CODE_FOR_GRPC), LoginCodeGrpc,
                             &g_codeForGrpc);
    PLog("login: own code for Blaze %s, for gRPC %s",
         blaze ? "on" : "FAILED, unexpected code",
         grpc ? "on" : "FAILED, unexpected code");
}
