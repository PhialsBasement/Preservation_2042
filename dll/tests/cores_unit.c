#include <assert.h>
#include <stdio.h>
#include "../bf2042_cores.h"

int main(void) {
    /* eight cores, whose second threads are numbered 8 to 15 */
    DWORD_PTR split[8], paired[8];
    for (int i = 0; i < 8; i++) {
        split[i] = (DWORD_PTR)0x101 << i;
        paired[i] = (DWORD_PTR)3 << (2 * i);
    }
    assert(CoresChoose(0xffff, split, 8, 8) == 0x0f0f);
    assert(CoresChoose(0xffff, split, 8, 4) == 0x0303);
    assert(CoresChoose(0xffff, split, 8, 3) == 0x0103);
    assert(CoresChoose(0xffff, paired, 8, 8) == 0x00ff);
    /* CPUs outside the allowed set are never handed out */
    assert(CoresChoose(0xfff0, split, 8, 4) == 0x0f00);
    /* no layout known, and more asked for than there is */
    assert(CoresChoose(0xffff, split, 0, 4) == 0x000f);
    assert(CoresChoose(0x00ff, split, 8, 64) == 0x00ff);

    DWORD_PTR cores[CORES_MAX], mine, system;
    int count = CoresRead(cores);
    assert(GetProcessAffinityMask(GetCurrentProcess(), &mine, &system));
    printf("core picker checks passed; here %d cores, 8 wanted gives %llx "
           "of %llx\n", count,
           (unsigned long long)CoresForServer(system, 8),
           (unsigned long long)system);
    return 0;
}
