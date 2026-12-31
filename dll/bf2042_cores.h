#ifndef BF2042_CORES_H
#define BF2042_CORES_H
/* Which CPUs a server takes. Both DLLs ask here, so the server
 * and the player's game always agree on the split. */
#include <windows.h>
#include <stdint.h>

#define CORES_MAX 64

/* Whole cores first, both threads of each, until `want` is met */
static DWORD_PTR CoresChoose(DWORD_PTR allowed, const DWORD_PTR *cores,
                             int count, int want) {
    DWORD_PTR chosen = 0;
    int taken = 0;
    for (int i = 0; i < count; i++)
        for (int bit = 0; bit < 64 && taken < want; bit++) {
            DWORD_PTR one = (DWORD_PTR)1 << bit;
            if (!(cores[i] & allowed & one) || (chosen & one)) continue;
            chosen |= one;
            taken++;
        }
    /* a machine that hides its cores still gets its count */
    for (int bit = 0; bit < 64 && taken < want; bit++) {
        DWORD_PTR one = (DWORD_PTR)1 << bit;
        if (!(allowed & one) || (chosen & one)) continue;
        chosen |= one;
        taken++;
    }
    return chosen;
}

static int CoresRead(DWORD_PTR *cores) {
    SYSTEM_LOGICAL_PROCESSOR_INFORMATION info[256];
    DWORD size = sizeof info;
    int count = 0;
    if (!GetLogicalProcessorInformation(info, &size)) return 0;
    for (DWORD i = 0; i < size / sizeof info[0]; i++)
        if (info[i].Relationship == RelationProcessorCore &&
            count < CORES_MAX)
            cores[count++] = info[i].ProcessorMask;
    return count;
}

static DWORD_PTR CoresForServer(DWORD_PTR allowed, int want) {
    DWORD_PTR cores[CORES_MAX];
    return CoresChoose(allowed, cores, CoresRead(cores), want);
}

#endif
