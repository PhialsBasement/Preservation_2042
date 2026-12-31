# Shared-surface window evidence

Static snippets from BF2042_unwrapped.exe, base `140000000`. Decompilation comes from the matching Ghidra live-image project. Addresses are not live-process probes. See dedicated-trace-startup.md for conclusions and limitations.

## 0x140806170

```asm
140806170  488b0511f9d004               mov     rax, qword ptr [rip + 0x4d0f911]
140806177  488bd0                       mov     rdx, rax
14080617a  c6817901000001               mov     byte ptr [rcx + 0x179], 1
140806181  48899150010000               mov     qword ptr [rcx + 0x150], rdx
140806188  48ffc0                       inc     rax
14080618b  b201                         mov     dl, 1
14080618d  488905f4f8d004               mov     qword ptr [rip + 0x4d0f8f4], rax
140806194  e9b70e0000                   jmp     0x140807050
140806199  cc                           int3    
14080619a  cc                           int3    
14080619b  cc                           int3    
```

## 0x140806840

```asm
140806840  48895c2408                   mov     qword ptr [rsp + 8], rbx
140806845  48896c2410                   mov     qword ptr [rsp + 0x10], rbp
14080684a  4889742418                   mov     qword ptr [rsp + 0x18], rsi
14080684f  57                           push    rdi
140806850  4883ec20                     sub     rsp, 0x20
140806854  488be9                       mov     rbp, rcx
140806857  488bf2                       mov     rsi, rdx
14080685a  4883c110                     add     rcx, 0x10
14080685e  e8bd881100                   call    0x14091f120
140806863  448b06                       mov     r8d, dword ptr [rsi]
140806866  488d4d10                     lea     rcx, [rbp + 0x10]
14080686a  8b4608                       mov     eax, dword ptr [rsi + 8]
14080686d  4183e0fc                     and     r8d, 0xfffffffc
140806871  488b16                       mov     rdx, qword ptr [rsi]
140806874  412bc0                       sub     eax, r8d
140806877  448bc0                       mov     r8d, eax
14080687a  4883e2fc                     and     rdx, 0xfffffffffffffffc
14080687e  4c03c2                       add     r8, rdx
140806881  e81a521100                   call    0x14091baa0
140806886  488d8db0000000               lea     rcx, [rbp + 0xb0]
14080688d  e88e881100                   call    0x14091f120
140806892  448b86a0000000               mov     r8d, dword ptr [rsi + 0xa0]
140806899  488d8db0000000               lea     rcx, [rbp + 0xb0]
1408068a0  8b86a8000000                 mov     eax, dword ptr [rsi + 0xa8]
1408068a6  4183e0fc                     and     r8d, 0xfffffffc
1408068aa  488b96a0000000               mov     rdx, qword ptr [rsi + 0xa0]
1408068b1  412bc0                       sub     eax, r8d
1408068b4  448bc0                       mov     r8d, eax
1408068b7  4883e2fc                     and     rdx, 0xfffffffffffffffc
1408068bb  4c03c2                       add     r8, rdx
1408068be  e8dd511100                   call    0x14091baa0
1408068c3  488b8640010000               mov     rax, qword ptr [rsi + 0x140]
1408068ca  48898550010000               mov     qword ptr [rbp + 0x150], rax
1408068d1  488b8648010000               mov     rax, qword ptr [rsi + 0x148]
1408068d8  48898558010000               mov     qword ptr [rbp + 0x158], rax
1408068df  488b8650010000               mov     rax, qword ptr [rsi + 0x150]
1408068e6  48898560010000               mov     qword ptr [rbp + 0x160], rax
1408068ed  488b8658010000               mov     rax, qword ptr [rsi + 0x158]
1408068f4  48898568010000               mov     qword ptr [rbp + 0x168], rax
1408068fb  488b8660010000               mov     rax, qword ptr [rsi + 0x160]
140806902  48898570010000               mov     qword ptr [rbp + 0x170], rax
140806909  0fb68668010000               movzx   eax, byte ptr [rsi + 0x168]
140806910  888578010000                 mov     byte ptr [rbp + 0x178], al
140806916  0fb68669010000               movzx   eax, byte ptr [rsi + 0x169]
14080691d  888579010000                 mov     byte ptr [rbp + 0x179], al
140806923  48c7855001000000000000       mov     qword ptr [rbp + 0x150], 0
14080692e  e8fd36ba00                   call    0x1413aa030
140806933  4533c9                       xor     r9d, r9d
140806936  4c8bc5                       mov     r8, rbp
140806939  ba07800000                   mov     edx, 0x8007
14080693e  8bc8                         mov     ecx, eax
140806940  488b5c2430                   mov     rbx, qword ptr [rsp + 0x30]
140806945  488b6c2438                   mov     rbp, qword ptr [rsp + 0x38]
14080694a  488b742440                   mov     rsi, qword ptr [rsp + 0x40]
14080694f  4883c420                     add     rsp, 0x20
140806953  5f                           pop     rdi
140806954  48ff255df3e503               jmp     qword ptr [rip + 0x3e5f35d]
```

## 0x140806960

```asm
140806960  48895c2408                   mov     qword ptr [rsp + 8], rbx
140806965  48896c2410                   mov     qword ptr [rsp + 0x10], rbp
14080696a  4889742418                   mov     qword ptr [rsp + 0x18], rsi
14080696f  57                           push    rdi
140806970  4883ec20                     sub     rsp, 0x20
140806974  488be9                       mov     rbp, rcx
140806977  488bf2                       mov     rsi, rdx
14080697a  4883c110                     add     rcx, 0x10
14080697e  e89d871100                   call    0x14091f120
140806983  448b06                       mov     r8d, dword ptr [rsi]
140806986  488d4d10                     lea     rcx, [rbp + 0x10]
14080698a  8b4608                       mov     eax, dword ptr [rsi + 8]
14080698d  4183e0fc                     and     r8d, 0xfffffffc
140806991  488b16                       mov     rdx, qword ptr [rsi]
140806994  412bc0                       sub     eax, r8d
140806997  448bc0                       mov     r8d, eax
14080699a  4883e2fc                     and     rdx, 0xfffffffffffffffc
14080699e  4c03c2                       add     r8, rdx
1408069a1  e8fa501100                   call    0x14091baa0
1408069a6  488d8db0000000               lea     rcx, [rbp + 0xb0]
1408069ad  e86e871100                   call    0x14091f120
1408069b2  448b86a0000000               mov     r8d, dword ptr [rsi + 0xa0]
1408069b9  488d8db0000000               lea     rcx, [rbp + 0xb0]
1408069c0  8b86a8000000                 mov     eax, dword ptr [rsi + 0xa8]
1408069c6  4183e0fc                     and     r8d, 0xfffffffc
1408069ca  488b96a0000000               mov     rdx, qword ptr [rsi + 0xa0]
1408069d1  412bc0                       sub     eax, r8d
1408069d4  448bc0                       mov     r8d, eax
1408069d7  4883e2fc                     and     rdx, 0xfffffffffffffffc
1408069db  4c03c2                       add     r8, rdx
1408069de  e8bd501100                   call    0x14091baa0
1408069e3  488b8640010000               mov     rax, qword ptr [rsi + 0x140]
1408069ea  488b5c2430                   mov     rbx, qword ptr [rsp + 0x30]
1408069ef  48898550010000               mov     qword ptr [rbp + 0x150], rax
1408069f6  488b8648010000               mov     rax, qword ptr [rsi + 0x148]
1408069fd  48898558010000               mov     qword ptr [rbp + 0x158], rax
140806a04  488b8650010000               mov     rax, qword ptr [rsi + 0x150]
140806a0b  48898560010000               mov     qword ptr [rbp + 0x160], rax
140806a12  488b8658010000               mov     rax, qword ptr [rsi + 0x158]
140806a19  48898568010000               mov     qword ptr [rbp + 0x168], rax
140806a20  488b8660010000               mov     rax, qword ptr [rsi + 0x160]
140806a27  48898570010000               mov     qword ptr [rbp + 0x170], rax
140806a2e  0fb68668010000               movzx   eax, byte ptr [rsi + 0x168]
140806a35  888578010000                 mov     byte ptr [rbp + 0x178], al
140806a3b  0fb68669010000               movzx   eax, byte ptr [rsi + 0x169]
140806a42  488b742440                   mov     rsi, qword ptr [rsp + 0x40]
140806a47  888579010000                 mov     byte ptr [rbp + 0x179], al
140806a4d  48c7855001000000000000       mov     qword ptr [rbp + 0x150], 0
140806a58  488b6c2438                   mov     rbp, qword ptr [rsp + 0x38]
140806a5d  4883c420                     add     rsp, 0x20
140806a61  5f                           pop     rdi
140806a62  c3                           ret     
```

## 0x140806cd0

```asm
140806cd0  4053                         push    rbx
140806cd2  4883ec20                     sub     rsp, 0x20
140806cd6  488bd9                       mov     rbx, rcx
140806cd9  e802e2ffff                   call    0x140804ee0
140806cde  488d058bcbf603               lea     rax, [rip + 0x3f6cb8b]
140806ce5  48c7838001000000000000       mov     qword ptr [rbx + 0x180], 0
140806cf0  488903                       mov     qword ptr [rbx], rax
140806cf3  488bc3                       mov     rax, rbx
140806cf6  4883c420                     add     rsp, 0x20
140806cfa  5b                           pop     rbx
140806cfb  c3                           ret     
```

## 0x1489a7c00

```asm
1489a7c00  833d39deb6fc00               cmp     dword ptr [rip - 0x34921c7], 0
1489a7c07  7503                         jne     0x1489a7c0c
1489a7c09  31c0                         xor     eax, eax
1489a7c0b  c3                           ret     
1489a7c0c  488b0515deb6fc               mov     rax, qword ptr [rip - 0x34921eb]
1489a7c13  488b4028                     mov     rax, qword ptr [rax + 0x28]
1489a7c17  c3                           ret     
```

SharedSurface vtable `+48` original qword:

```text
0x1447738b8 6069804001000000 -> 0x140806960
```

## Decompiled 140804fe0

```c

longlong * FUN_140804fe0(longlong *param_1,ulonglong *param_2)

{
  bool bVar1;
  longlong *plVar2;
  longlong *plVar3;
  ulonglong uVar4;
  longlong *plVar5;
  undefined8 uVar6;
  char acStackX_8 [8];
  
  plVar5 = param_1;
  if ((longlong *)param_1[2] != (longlong *)0x0) {
    plVar3 = (longlong *)param_1[2];
    do {
      if ((ulonglong)plVar3[4] < *param_2) {
        plVar2 = (longlong *)*plVar3;
      }
      else {
        plVar2 = (longlong *)plVar3[1];
        plVar5 = plVar3;
      }
      plVar3 = plVar2;
    } while (plVar2 != (longlong *)0x0);
  }
  if ((plVar5 != param_1) && ((ulonglong)plVar5[4] <= *param_2)) goto LAB_14080511a;
  plVar3 = (longlong *)*param_1;
  if ((plVar5 == plVar3) || (plVar5 == param_1)) {
    if (((int)param_1[4] != 0) && (uVar4 = *param_2, plVar5 = plVar3, (ulonglong)plVar3[4] < uVar4))
    {
LAB_140805078:
      bVar1 = false;
      goto LAB_14080507a;
    }
LAB_140805096:
    plVar5 = (longlong *)FUN_140805540(param_1,acStackX_8,param_2);
    if (acStackX_8[0] == '\0') goto LAB_14080511a;
    if ((plVar5 == param_1) || (*param_2 < (ulonglong)plVar5[4])) {
LAB_1408050c6:
      uVar6 = 0;
      plVar3 = plVar5;
    }
    else {
      uVar6 = 1;
      plVar3 = plVar5;
    }
  }
  else {
    plVar3 = (longlong *)FUN_1420a77b0();
    uVar4 = *param_2;
    if ((uVar4 <= (ulonglong)plVar5[4]) || ((ulonglong)plVar3[4] <= uVar4)) goto LAB_140805096;
    if (*plVar5 == 0) goto LAB_140805078;
    bVar1 = true;
    plVar5 = plVar3;
LAB_14080507a:
    if (plVar5 == (longlong *)0x0) goto LAB_140805096;
    if (((bVar1) || (plVar5 == param_1)) || (uVar4 < (ulonglong)plVar5[4])) goto LAB_1408050c6;
    uVar6 = 1;
    plVar3 = plVar5;
  }
  plVar5 = (longlong *)FUN_1420a7cc0(param_1 + 5,0x30,8,0,0);
  plVar5[4] = *param_2;
  plVar5[5] = 0;
  FUN_1420a7800(plVar5,plVar3,param_1,uVar6);
  *(int *)(param_1 + 4) = (int)param_1[4] + 1;
LAB_14080511a:
  return plVar5 + 5;
}

```

## Decompiled 140807050

```c

void FUN_140807050(longlong *param_1,char param_2)

{
  undefined8 *puVar1;
  longlong lVar2;
  longlong lStackX_8;
  
  lVar2 = param_1[0x2a];
  lStackX_8 = lVar2;
  puVar1 = (undefined8 *)FUN_140804fe0(&DAT_145515a20,&lStackX_8);
  *puVar1 = param_1;
  (**(code **)(*param_1 + 0x10))(param_1);
  if ((char)param_1[0x2f] != '\0') {
    LOCK();
    DAT_145515a80 = DAT_145515a80 + 1;
    UNLOCK();
    lVar2 = lStackX_8;
  }
  if ((DAT_145515a40 == 1) && (*(char *)((longlong)param_1 + 0x179) == '\0')) {
    thunk_FUN_14b82b810(lVar2);
  }
  puVar1 = (undefined8 *)FUN_1409233c0(0x38,DAT_145bbb0e8);
  if (puVar1 == (undefined8 *)0x0) {
    puVar1 = (undefined8 *)0x0;
  }
  else {
    FUN_14138d330(puVar1,0xa0ddb97f,0xf0405b8,0xff);
    puVar1[6] = 0;
    *puVar1 = &PTR_LAB_1447738c0;
  }
  puVar1[6] = lVar2;
  if (param_2 != '\0') {
    FUN_141390940();
    return;
  }
  FUN_141392d60(PTR_PTR_145d65148,puVar1,0);
  return;
}

```

## Decompiled 140804e20

```c

/* WARNING: Globals starting with '_' overlap smaller symbols at the same address */

undefined8 * thunk_FUN_1488efc30(undefined8 *param_1)

{
  undefined8 uVar1;
  longlong lVar2;
  ulonglong uVar3;
  
  thunk_FUN_1488f07d0();
  *param_1 = &DAT_144773800;
  param_1[0x31] = 0;
  param_1[0x32] = 0;
  uVar1 = (*_DAT_15285ab08)(0x12);
  uVar3 = 0;
  param_1[0x30] = uVar1;
  lVar2 = FUN_1413aa1d0(s_noBorder_144773930,0,0);
  DAT_149693b76 = DAT_149693b76 & uVar3;
  if (lVar2 != 0) {
    *(undefined4 *)(param_1 + 0x31) = 0x80000000;
  }
  lVar2 = FUN_1413aa1d0(s_noResize_144773940,0,0);
  if (lVar2 != 0) {
    *(uint *)(param_1 + 0x31) = *(uint *)(param_1 + 0x31) & 0xfff8ffff;
  }
  lVar2 = FUN_1413aa1d0(s_noTaskbar_144773950,0,0);
  if (lVar2 != 0) {
    *(uint *)((longlong)param_1 + 0x18c) = *(uint *)((longlong)param_1 + 0x18c) | 0x80;
  }
  lVar2 = FUN_1413aa1d0(s_alwaysOnTop_144773960,0,0);
  if (lVar2 != 0) {
    *(uint *)((longlong)param_1 + 0x18c) = *(uint *)((longlong)param_1 + 0x18c) | 8;
  }
  return param_1;
}

```
