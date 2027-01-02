/* The Mods folder: with BF2042_MODS=1, a file the game opens for
   reading under Data\ is taken from Mods\Data\ when it is there.

   The hooks sit on ntdll's calls for opening a file, asking whether
   one exists, and finding it in its folder. The game finds a file to
   learn its size. Every other way ends in one of these. Their stubs are
   position independent, so a copy makes the real call. The hooks are
   therefore never lifted, and another thread cannot slip past. */

#include <winternl.h>

#define MODS_STUB_LEN 32
#define MODS_PATH_MAX 1024
#define MODS_FILE_OPEN 1
#define MODS_WRITING (GENERIC_WRITE | GENERIC_ALL | FILE_WRITE_DATA | \
                      FILE_APPEND_DATA | DELETE)

typedef NTSTATUS (NTAPI *NtCreateFile_t)(PHANDLE, ACCESS_MASK,
    POBJECT_ATTRIBUTES, PIO_STATUS_BLOCK, PLARGE_INTEGER, ULONG, ULONG,
    ULONG, ULONG, PVOID, ULONG);

static NtCreateFile_t g_realCreateFile;

static WCHAR mods_lower(WCHAR c) {
    return c >= L'A' && c <= L'Z' ? (WCHAR)(c + 32) : c;
}

/* where the last \Data\ starts, or -1 */
static int mods_data_at(const WCHAR *path, int len) {
    static const WCHAR want[] = L"\\data\\";
    const int size = 6;
    for (int at = len - size; at >= 0; at--) {
        int i = 0;
        while (i < size && mods_lower(path[at + i]) == want[i]) i++;
        if (i == size) return at;
    }
    return -1;
}

/* the same path under Mods; 0 when it is not a data file */
static int mods_path(const WCHAR *path, int len, WCHAR *out, int max) {
    static const WCHAR folder[] = L"\\Mods";
    const int size = 5;
    int at = mods_data_at(path, len);
    if (at < 0 || len + size > max) return 0;
    if (at >= size) {
        int i = 0;
        while (i < size &&
               mods_lower(path[at - size + i]) == mods_lower(folder[i])) i++;
        if (i == size) return 0;    /* already in Mods */
    }
    memcpy(out, path, at * sizeof(WCHAR));
    memcpy(out + at, folder, size * sizeof(WCHAR));
    memcpy(out + at + size, path + at, (len - at) * sizeof(WCHAR));
    return len + size;
}

static void mods_log(const WCHAR *path, int len) {
    char line[MODS_PATH_MAX + 16];
    int at = mods_data_at(path, len), n = 6;
    memcpy(line, "mods: ", 6);
    for (int i = at + 1; i < len && n < (int)sizeof line - 1; i++)
        line[n++] = path[i] < 128 ? (char)path[i] : '?';
    line[n] = 0;
    rlog(line);
}

/* what the call is about, moved into Mods; 0 when it stays put */
static int mods_move(const OBJECT_ATTRIBUTES *what, OBJECT_ATTRIBUTES *moved,
                     UNICODE_STRING *name, WCHAR *path) {
    if (!what || !what->ObjectName || what->RootDirectory) return 0;
    int len = mods_path(what->ObjectName->Buffer,
                        what->ObjectName->Length / (int)sizeof(WCHAR),
                        path, MODS_PATH_MAX);
    if (!len) return 0;
    name->Buffer = path;
    name->Length = name->MaximumLength = (USHORT)(len * sizeof(WCHAR));
    *moved = *what;
    moved->ObjectName = name;
    return len;
}

static NTSTATUS NTAPI d_NtCreateFile(PHANDLE file, ACCESS_MASK access,
        POBJECT_ATTRIBUTES what, PIO_STATUS_BLOCK io, PLARGE_INTEGER size,
        ULONG attributes, ULONG share, ULONG disposition, ULONG options,
        PVOID ea, ULONG ea_len) {
    WCHAR path[MODS_PATH_MAX];
    UNICODE_STRING name;
    OBJECT_ATTRIBUTES moved;
    int len = 0;
    if (disposition == MODS_FILE_OPEN && !(access & MODS_WRITING))
        len = mods_move(what, &moved, &name, path);
    if (len) {
        NTSTATUS got = g_realCreateFile(file, access, &moved, io, size,
            attributes, share, disposition, options, ea, ea_len);
        if (got >= 0) {
            mods_log(path, len);
            return got;
        }
    }
    return g_realCreateFile(file, access, what, io, size, attributes, share,
                            disposition, options, ea, ea_len);
}

typedef NTSTATUS (NTAPI *NtQueryFile_t)(POBJECT_ATTRIBUTES, PVOID);
static NtQueryFile_t g_realQueryFile, g_realQueryFullFile;

static NTSTATUS mods_query(NtQueryFile_t real, POBJECT_ATTRIBUTES what,
                           PVOID out) {
    WCHAR path[MODS_PATH_MAX];
    UNICODE_STRING name;
    OBJECT_ATTRIBUTES moved;
    if (mods_move(what, &moved, &name, path)) {
        NTSTATUS got = real(&moved, out);
        if (got >= 0) return got;
    }
    return real(what, out);
}

static NTSTATUS NTAPI d_NtQueryAttributesFile(POBJECT_ATTRIBUTES what,
                                              PVOID out) {
    return mods_query(g_realQueryFile, what, out);
}

static NTSTATUS NTAPI d_NtQueryFullAttributesFile(POBJECT_ATTRIBUTES what,
                                                  PVOID out) {
    return mods_query(g_realQueryFullFile, what, out);
}

typedef NTSTATUS (NTAPI *NtQueryDirectory_t)(HANDLE, HANDLE, PVOID, PVOID,
    PIO_STATUS_BLOCK, PVOID, ULONG, ULONG, BOOLEAN, PUNICODE_STRING, BOOLEAN);
typedef NTSTATUS (NTAPI *NtQueryDirectoryEx_t)(HANDLE, HANDLE, PVOID, PVOID,
    PIO_STATUS_BLOCK, PVOID, ULONG, ULONG, ULONG, PUNICODE_STRING);
typedef NTSTATUS (NTAPI *NtQueryName_t)(HANDLE, ULONG, PVOID, ULONG, PULONG);

static NtQueryDirectory_t g_realQueryDirectory;
static NtQueryDirectoryEx_t g_realQueryDirectoryEx;    /* NULL in Wine */
static NtQueryName_t g_queryName;

#define MODS_RESTART_SCAN 1    /* SL_RESTART_SCAN */
#define MODS_FOUND_MAX 1024    /* bytes, one found file and its name */

#define MODS_NAME_INFORMATION 1
#define MODS_LIST_FOLDER (FILE_LIST_DIRECTORY | SYNCHRONIZE)
#define MODS_FOLDER_OPTIONS 0x21    /* a folder, read synchronously */

/* the same folder under Mods, or NULL when there is none */
static HANDLE mods_folder(HANDLE folder) {
    struct { UNICODE_STRING name; WCHAR text[MODS_PATH_MAX]; } was;
    WCHAR path[MODS_PATH_MAX];
    ULONG got = 0;
    HANDLE out = NULL;
    IO_STATUS_BLOCK io;
    /* one letter is kept free for the closing backslash */
    if (g_queryName(folder, MODS_NAME_INFORMATION, &was,
                    sizeof was - sizeof(WCHAR), &got) < 0 || !was.name.Buffer)
        return NULL;
    int len = was.name.Length / (int)sizeof(WCHAR);
    if (!len || len + 1 >= MODS_PATH_MAX) return NULL;
    if (was.name.Buffer[len - 1] != L'\\') was.name.Buffer[len++] = L'\\';
    len = mods_path(was.name.Buffer, len, path, MODS_PATH_MAX);
    if (!len) return NULL;
    UNICODE_STRING name = {(USHORT)(len * sizeof(WCHAR)),
                           (USHORT)(len * sizeof(WCHAR)), path};
    OBJECT_ATTRIBUTES what;
    memset(&what, 0, sizeof what);
    what.Length = sizeof what;
    what.ObjectName = &name;
    what.Attributes = OBJ_CASE_INSENSITIVE;
    if (g_realCreateFile(&out, MODS_LIST_FOLDER, &what, &io, NULL, 0,
                         FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                         MODS_FILE_OPEN, MODS_FOLDER_OPTIONS, NULL, 0) < 0)
        return NULL;
    return out;
}

/* only a search for one file by name; listing a folder shows Data */
static int mods_is_name(const UNICODE_STRING *mask) {
    if (!mask || !mask->Length) return 0;
    for (int i = 0; i < mask->Length / (int)sizeof(WCHAR); i++)
        if (mask->Buffer[i] < 128 && strchr("*?<>\"", mask->Buffer[i]))
            return 0;
    return 1;
}

static NTSTATUS NTAPI d_NtQueryDirectoryFile(HANDLE folder, HANDLE event,
        PVOID apc, PVOID context, PIO_STATUS_BLOCK io, PVOID out, ULONG size,
        ULONG kind, BOOLEAN single, PUNICODE_STRING mask, BOOLEAN restart) {
    HANDLE moved = mods_is_name(mask) ? mods_folder(folder) : NULL;
    if (moved) {
        NTSTATUS got = g_realQueryDirectory(moved, NULL, NULL, NULL, io, out,
                                            size, kind, single, mask, TRUE);
        CloseHandle(moved);
        if (got >= 0) return got;
    }
    return g_realQueryDirectory(folder, event, apc, context, io, out, size,
                                kind, single, mask, restart);
}

/* The search goes on in the game's own folder, which has to know the name
   too, or the next match would be any file there. */
static void mods_start_search(HANDLE folder, ULONG kind, ULONG flags,
                              PUNICODE_STRING mask) {
    LONGLONG unused[MODS_FOUND_MAX / sizeof(LONGLONG)];
    IO_STATUS_BLOCK io;
    g_realQueryDirectoryEx(folder, NULL, NULL, NULL, &io, unused,
                           sizeof unused, kind, flags, mask);
}

/* FindFirstFile on Windows 10 and later ends here */
static NTSTATUS NTAPI d_NtQueryDirectoryFileEx(HANDLE folder, HANDLE event,
        PVOID apc, PVOID context, PIO_STATUS_BLOCK io, PVOID out, ULONG size,
        ULONG kind, ULONG flags, PUNICODE_STRING mask) {
    HANDLE moved = mods_is_name(mask) ? mods_folder(folder) : NULL;
    if (moved) {
        NTSTATUS got = g_realQueryDirectoryEx(moved, NULL, NULL, NULL, io, out,
            size, kind, flags | MODS_RESTART_SCAN, mask);
        CloseHandle(moved);
        if (got >= 0) {
            mods_start_search(folder, kind, flags, mask);
            return got;
        }
    }
    return g_realQueryDirectoryEx(folder, event, apc, context, io, out, size,
                                  kind, flags, mask);
}

/* mov r10,rcx; mov eax,N; test byte [7ffe0308],1; jne +3; syscall; ret */
static int mods_stub_is_known(const unsigned char *at) {
    static const unsigned char head[] = {0x4C, 0x8B, 0xD1, 0xB8};
    static const unsigned char tail[] = {0xF6, 0x04, 0x25, 0x08, 0x03, 0xFE,
        0x7F, 0x01, 0x75, 0x03, 0x0F, 0x05, 0xC3};
    return memcmp(at, head, sizeof head) == 0 &&
           memcmp(at + 8, tail, sizeof tail) == 0;
}

/* A copy of one ntdll call that makes the real call, or NULL. */
static void *mods_copy(const char *call) {
    char line[96];
    unsigned char *target = (unsigned char *)(void *)GetProcAddress(
        GetModuleHandleA("ntdll.dll"), call);
    if (!target || !mods_stub_is_known(target)) {
        wsprintfA(line, "mods: %s is not the code expected", call);
        rlog(line);
        return NULL;
    }
    void *copy = VirtualAlloc(NULL, MODS_STUB_LEN, MEM_COMMIT | MEM_RESERVE,
                              PAGE_READWRITE);
    DWORD old;
    if (!copy) return NULL;
    memcpy(copy, target, MODS_STUB_LEN);
    if (!VirtualProtect(copy, MODS_STUB_LEN, PAGE_EXECUTE_READ, &old))
        return NULL;
    return copy;
}

static void mods_arm(const char *call, void *detour) {
    write_jmp((void *)GetProcAddress(GetModuleHandleA("ntdll.dll"), call),
              detour);
}

/* The game signs its tables, and quits over one that was changed. The
   answer of that check, "setns dil", becomes "mov dil,1; nop". */
#define RVA_TABLE_SIGNED 0x2ed6233

static int mods_accept_tables(void) {
    static const unsigned char original[] = {0x40, 0x0f, 0x99, 0xc7};
    static const unsigned char accept[] = {0x40, 0xb7, 0x01, 0x90};
    unsigned char *base = (unsigned char *)GetModuleHandleA(NULL);
    unsigned char *at = base + RVA_TABLE_SIGNED;
    MEMORY_BASIC_INFORMATION page;
    DWORD old;
    if (!base || !VirtualQuery(at, &page, sizeof page) ||
        page.State != MEM_COMMIT) return 0;
    if (memcmp(at, original, sizeof original)) return 0;
    if (!VirtualProtect(at, sizeof accept, PAGE_EXECUTE_READWRITE, &old))
        return 0;
    memcpy(at, accept, sizeof accept);
    VirtualProtect(at, sizeof accept, old, &old);
    FlushInstructionCache(GetCurrentProcess(), at, sizeof accept);
    return 1;
}

/* initfs, the files the game loads first, is encrypted. The program on
   disk is too, so its key can only be read from here. It is saved once
   for the tools that make mods, which check it before using it. The
   place comes from the code that uses it. */
#define RVA_KEY_LOAD 0x2ecccf7      /* lea rcx,[key] */
#define KEY_LOAD_LEN 7
#define KEY_LEN 16
#define KEY_FILE "bf2042_initfs.key"

static void save_initfs_key(void) {
    static const unsigned char lea_rcx[] = {0x48, 0x8d, 0x0d};
    static const char digits[] = "0123456789abcdef";
    unsigned char *base = (unsigned char *)GetModuleHandleA(NULL);
    unsigned char *at = base + RVA_KEY_LOAD;
    MEMORY_BASIC_INFORMATION page;
    int32_t step;
    char text[2 * KEY_LEN];
    DWORD done;
    if (!base || !VirtualQuery(at, &page, sizeof page) ||
        page.State != MEM_COMMIT || memcmp(at, lea_rcx, sizeof lea_rcx))
        return;
    memcpy(&step, at + sizeof lea_rcx, sizeof step);
    const unsigned char *key = at + KEY_LOAD_LEN + step;
    if (!VirtualQuery(key, &page, sizeof page) || page.State != MEM_COMMIT ||
        page.AllocationBase != base)
        return;
    for (int i = 0; i < KEY_LEN; i++) {
        text[2 * i] = digits[key[i] >> 4];
        text[2 * i + 1] = digits[key[i] & 15];
    }
    HANDLE file = CreateFileA(KEY_FILE, GENERIC_WRITE, 0, NULL, CREATE_NEW,
                              FILE_ATTRIBUTE_NORMAL, NULL);
    if (file == INVALID_HANDLE_VALUE) return;   /* saved before */
    WriteFile(file, text, sizeof text, &done, NULL);
    CloseHandle(file);
    rlog("mods: saved the key of initfs");
}

static void install_mods(void) {
    if (!CfgOn("BF2042_MODS")) return;
    save_initfs_key();
    /* a changed table would make the game quit, so without this the
       originals are left to load */
    if (!mods_accept_tables()) {
        rlog("mods: off, this game version checks its tables elsewhere");
        return;
    }
    g_realCreateFile = (NtCreateFile_t)mods_copy("NtCreateFile");
    g_realQueryFile = (NtQueryFile_t)mods_copy("NtQueryAttributesFile");
    g_realQueryFullFile =
        (NtQueryFile_t)mods_copy("NtQueryFullAttributesFile");
    g_realQueryDirectory =
        (NtQueryDirectory_t)mods_copy("NtQueryDirectoryFile");
    int has_ex = GetProcAddress(GetModuleHandleA("ntdll.dll"),
                                "NtQueryDirectoryFileEx") != NULL;
    if (has_ex)
        g_realQueryDirectoryEx =
            (NtQueryDirectoryEx_t)mods_copy("NtQueryDirectoryFileEx");
    g_queryName = (NtQueryName_t)(void *)GetProcAddress(
        GetModuleHandleA("ntdll.dll"), "NtQueryObject");
    /* all or none: a file that exists for one call must for the others */
    if (!g_realCreateFile || !g_realQueryFile || !g_realQueryFullFile ||
        !g_realQueryDirectory || !g_queryName ||
        (has_ex && !g_realQueryDirectoryEx)) {
        rlog("mods: off");
        return;
    }
    mods_arm("NtQueryAttributesFile", (void *)&d_NtQueryAttributesFile);
    mods_arm("NtQueryFullAttributesFile",
             (void *)&d_NtQueryFullAttributesFile);
    mods_arm("NtQueryDirectoryFile", (void *)&d_NtQueryDirectoryFile);
    if (has_ex)
        mods_arm("NtQueryDirectoryFileEx", (void *)&d_NtQueryDirectoryFileEx);
    mods_arm("NtCreateFile", (void *)&d_NtCreateFile);
    rlog("mods: on");
}
