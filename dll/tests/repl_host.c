#include <windows.h>
#include <stdio.h>

int main(int argc, char **argv) {
    if (argc != 2) return 2;
    if (!LoadLibraryA(argv[1])) {
        fprintf(stderr, "LoadLibrary failed: %lu\n", GetLastError());
        return 1;
    }
    /* The driver owns this test process and terminates it after the checks. */
    Sleep(120000);
    return 0;
}
