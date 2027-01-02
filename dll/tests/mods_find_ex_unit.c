/* Wine has no NtQueryDirectoryFileEx, which Windows 10 uses to find files.
   Here it is played by Wine's older call, and the detour is called directly.
   Prints how many files a search for one name finds, and the first's size. */
#include <windows.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>

static void rlog(const char *line) { (void)line; }
static int CfgOn(const char *name) { (void)name; return 1; }
static void write_jmp(void *at, void *to) { (void)at; (void)to; }

#include "../shim/mods.inc"

#define RETURN_SINGLE_ENTRY 2    /* SL_RETURN_SINGLE_ENTRY */
#define BOTH_INFORMATION 3       /* FileBothDirectoryInformation */
#define SIZE_AT 40               /* EndOfFile in that structure */

static NTSTATUS NTAPI play_ex(HANDLE folder, HANDLE event, PVOID apc,
        PVOID context, PIO_STATUS_BLOCK io, PVOID out, ULONG size, ULONG kind,
        ULONG flags, PUNICODE_STRING mask) {
    return g_realQueryDirectory(folder, event, apc, context, io, out, size,
        kind, (flags & RETURN_SINGLE_ENTRY) != 0, mask,
        (flags & MODS_RESTART_SCAN) != 0);
}

int wmain(int argc, WCHAR **argv) {
    if (argc != 3) return 1;
    HMODULE ntdll = GetModuleHandleA("ntdll.dll");
    g_realCreateFile =
        (NtCreateFile_t)(void *)GetProcAddress(ntdll, "NtCreateFile");
    g_realQueryDirectory = (NtQueryDirectory_t)(void *)GetProcAddress(
        ntdll, "NtQueryDirectoryFile");
    g_queryName =
        (NtQueryName_t)(void *)GetProcAddress(ntdll, "NtQueryObject");
    g_realQueryDirectoryEx = play_ex;

    HANDLE folder = CreateFileW(argv[1], FILE_LIST_DIRECTORY | SYNCHRONIZE,
        FILE_SHARE_READ | FILE_SHARE_WRITE, NULL, OPEN_EXISTING,
        FILE_FLAG_BACKUP_SEMANTICS, NULL);
    if (folder == INVALID_HANDLE_VALUE) return 2;
    UNICODE_STRING name = {(USHORT)(wcslen(argv[2]) * sizeof(WCHAR)),
                           (USHORT)(wcslen(argv[2]) * sizeof(WCHAR)), argv[2]};
    LONGLONG found[MODS_FOUND_MAX / sizeof(LONGLONG)];
    LONGLONG first_size = 0;
    IO_STATUS_BLOCK io;
    int count = 0;
    /* FindFirstFile names the file, FindNextFile does not */
    while (d_NtQueryDirectoryFileEx(folder, NULL, NULL, NULL, &io, found,
            sizeof found, BOTH_INFORMATION, RETURN_SINGLE_ENTRY,
            count ? NULL : &name) >= 0) {
        if (!count++) first_size = found[SIZE_AT / sizeof(LONGLONG)];
    }
    printf("%d found, first %lld bytes\n", count, first_size);
    (void)install_mods;
    return 0;
}
