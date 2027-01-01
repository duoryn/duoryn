# Machine code of the runtime's block operations, in Intel syntax.
# scripts/machine.py assembles this file and writes src/machine.duo.
#
# Rules: every routine starts with a line "name: parameters -> result" and pops
# its parameters before anything else, the last one first, but not into R11. The
# result is in RAX. All registers except RBX, RBP, RSP and R12-R15 are free. No
# routine reads outside the 4 KiB pages that hold its input.

.intel_syntax noprefix

# __moveCode: to, from, count
# Copies a block to a place that may overlap it. Up to 64 bytes are read before the first
# one is written. More go in steps with aligned stores, upwards or downwards as the overlap
# asks for it, and the ends that these steps leave over have been read before as well.
# The word at 268500976 is 1 when the processor and the system know registers of 32 bytes,
# 2 when they do not, and 0 before the first long block asks.
        pop     rcx
        pop     rsi
        pop     rdi
        cmp     rcx, 16
        ja      3f
        cmp     ecx, 8
        jb      1f
        mov     rax, [rsi]
        mov     rdx, [rsi+rcx-8]
        mov     [rdi], rax
        mov     [rdi+rcx-8], rdx
        jmp     9f
1:      cmp     ecx, 4
        jb      2f
        mov     eax, [rsi]
        mov     edx, [rsi+rcx-4]
        mov     [rdi], eax
        mov     [rdi+rcx-4], edx
        jmp     9f
2:      test    ecx, ecx
        je      9f
        mov     edx, ecx
        shr     edx, 1
        movzx   eax, byte ptr [rsi]
        movzx   r8d, byte ptr [rsi+rdx]
        movzx   r9d, byte ptr [rsi+rcx-1]
        mov     [rdi], al
        mov     [rdi+rdx], r8b
        mov     [rdi+rcx-1], r9b
        jmp     9f
3:      movdqu  xmm0, [rsi]
        movdqu  xmm1, [rsi+rcx-16]
        cmp     rcx, 32
        ja      4f
        movdqu  [rdi], xmm0
        movdqu  [rdi+rcx-16], xmm1
        jmp     9f
4:      movdqu  xmm2, [rsi+16]
        movdqu  xmm3, [rsi+rcx-32]
        lea     r8, [rdi+rcx]
        cmp     rcx, 64
        ja      5f
        movdqu  [rdi], xmm0
        movdqu  [rdi+16], xmm2
        movdqu  [r8-32], xmm3
        movdqu  [r8-16], xmm1
        jmp     9f
5:      mov     rax, rdi
        sub     rax, rsi
        sub     rsi, rdi
        cmp     rcx, 512
        jae     30f

        # From here on RSI is the distance from a place to its source, and R8 the end.
        cmp     rax, rcx
        jb      20f
10:     movdqa  xmm4, xmm0
        movdqu  xmm2, [r8+rsi-48]
        movdqu  xmm0, [r8+rsi-64]
        mov     rdx, rdi
        and     rdx, -16
        add     rdx, 16
        sub     r8, 64
        cmp     rdx, r8
        jae     12f
11:     movdqu  xmm5, [rdx+rsi]
        movdqu  xmm6, [rdx+rsi+16]
        movdqu  xmm7, [rdx+rsi+32]
        movdqu  xmm8, [rdx+rsi+48]
        movdqa  [rdx], xmm5
        movdqa  [rdx+16], xmm6
        movdqa  [rdx+32], xmm7
        movdqa  [rdx+48], xmm8
        add     rdx, 64
        cmp     rdx, r8
        jb      11b
12:     movdqu  [r8], xmm0
        movdqu  [r8+16], xmm2
        movdqu  [r8+32], xmm3
        movdqu  [r8+48], xmm1
        movdqu  [rdi], xmm4
        jmp     9f

20:     movdqu  xmm3, [rdi+rsi+32]
        movdqu  xmm4, [rdi+rsi+48]
        lea     rdx, [r8-1]
        and     rdx, -16
        lea     rax, [rdi+64]
        cmp     rdx, rax
        jbe     22f
21:     movdqu  xmm5, [rdx+rsi-16]
        movdqu  xmm6, [rdx+rsi-32]
        movdqu  xmm7, [rdx+rsi-48]
        movdqu  xmm8, [rdx+rsi-64]
        movdqa  [rdx-16], xmm5
        movdqa  [rdx-32], xmm6
        movdqa  [rdx-48], xmm7
        movdqa  [rdx-64], xmm8
        sub     rdx, 64
        cmp     rdx, rax
        ja      21b
22:     movdqu  [rdi], xmm0
        movdqu  [rdi+16], xmm2
        movdqu  [rdi+32], xmm3
        movdqu  [rdi+48], xmm4
        movdqu  [r8-16], xmm1
        jmp     9f

30:     mov     edx, [268500976]
        cmp     edx, 1
        je      33f
        ja      32f
        push    rbx
        push    rax
        push    rcx
        mov     eax, 1
        xor     ecx, ecx
        cpuid
        mov     r9d, 2
        and     ecx, 0x18000000
        cmp     ecx, 0x18000000
        jne     31f
        xor     ecx, ecx
        xgetbv
        and     eax, 6
        cmp     eax, 6
        jne     31f
        mov     r9d, 1
31:     mov     [268500976], r9d
        pop     rcx
        pop     rax
        pop     rbx
        jmp     30b
32:     cmp     rax, rcx
        jae     10b
        jmp     20b

33:     vmovdqu ymm0, [rdi+rsi]
        vmovdqu ymm1, [r8+rsi-32]
        cmp     rax, rcx
        jb      36f
        vmovdqu ymm2, [r8+rsi-64]
        vmovdqu ymm3, [r8+rsi-96]
        vmovdqu ymm4, [r8+rsi-128]
        mov     rdx, rdi
        and     rdx, -32
        add     rdx, 32
        add     r8, -128
34:     vmovdqu ymm5, [rdx+rsi]
        vmovdqu ymm6, [rdx+rsi+32]
        vmovdqu ymm7, [rdx+rsi+64]
        vmovdqu ymm8, [rdx+rsi+96]
        vmovdqa [rdx], ymm5
        vmovdqa [rdx+32], ymm6
        vmovdqa [rdx+64], ymm7
        vmovdqa [rdx+96], ymm8
        sub     rdx, -128
        cmp     rdx, r8
        jb      34b
        vmovdqu [r8], ymm4
        vmovdqu [r8+32], ymm3
        vmovdqu [r8+64], ymm2
        vmovdqu [r8+96], ymm1
        vmovdqu [rdi], ymm0
        vzeroupper
        jmp     9f
36:     vmovdqu ymm2, [rdi+rsi+32]
        vmovdqu ymm3, [rdi+rsi+64]
        vmovdqu ymm4, [rdi+rsi+96]
        lea     rdx, [r8-1]
        and     rdx, -32
        lea     rax, [rdi+128]
37:     vmovdqu ymm5, [rdx+rsi-32]
        vmovdqu ymm6, [rdx+rsi-64]
        vmovdqu ymm7, [rdx+rsi-96]
        vmovdqu ymm8, [rdx+rsi-128]
        vmovdqa [rdx-32], ymm5
        vmovdqa [rdx-64], ymm6
        vmovdqa [rdx-96], ymm7
        vmovdqa [rdx-128], ymm8
        add     rdx, -128
        cmp     rdx, rax
        ja      37b
        vmovdqu [rdi], ymm0
        vmovdqu [rdi+32], ymm2
        vmovdqu [rdi+64], ymm3
        vmovdqu [rdi+96], ymm4
        vmovdqu [r8-32], ymm1
        vzeroupper
9:

# __fillCode: to, byte, count
        pop     rcx
        pop     rax
        pop     rdi
        movzx   eax, al
        mov     rdx, 0x0101010101010101
        imul    rax, rdx
        cmp     rcx, 16
        jae     3f
        cmp     ecx, 8
        jb      1f
        mov     [rdi], rax
        mov     [rdi+rcx-8], rax
        jmp     9f
1:      cmp     ecx, 4
        jb      2f
        mov     [rdi], eax
        mov     [rdi+rcx-4], eax
        jmp     9f
2:      test    ecx, ecx
        je      9f
        mov     edx, ecx
        shr     edx, 1
        mov     [rdi], al
        mov     [rdi+rdx], al
        mov     [rdi+rcx-1], al
        jmp     9f
3:      cmp     rcx, 768
        ja      5f
        movq    xmm0, rax
        punpcklqdq xmm0, xmm0
        lea     rdx, [rdi+rcx-16]
4:      movdqu  [rdi], xmm0
        add     rdi, 16
        cmp     rdi, rdx
        jb      4b
        movdqu  [rdx], xmm0
        jmp     9f
5:      rep stosb
9:

# __scan: address, byte, count -> index of this byte, or count
        pop     rdx
        pop     rcx
        pop     rsi
        movd    xmm0, ecx
        punpcklbw xmm0, xmm0
        punpcklwd xmm0, xmm0
        pshufd  xmm0, xmm0, 0
        xor     eax, eax
1:      lea     rcx, [rax+16]
        cmp     rcx, rdx
        ja      3f
        movdqu  xmm1, [rsi+rax]
        pcmpeqb xmm1, xmm0
        pmovmskb edi, xmm1
        test    edi, edi
        jne     2f
        mov     rax, rcx
        jmp     1b
2:      bsf     edi, edi
        add     rax, rdi
        jmp     9f
3:      movd    ecx, xmm0
4:      cmp     rax, rdx
        jae     9f
        cmp     [rsi+rax], cl
        je      9f
        inc     rax
        jmp     4b
9:

# __differ: a, b, count -> index of the first different byte, or count
        pop     rdx
        pop     rsi
        pop     rdi
        xor     eax, eax
1:      lea     rcx, [rax+16]
        cmp     rcx, rdx
        ja      2f
        movdqu  xmm0, [rdi+rax]
        movdqu  xmm1, [rsi+rax]
        pcmpeqb xmm0, xmm1
        pmovmskb ecx, xmm0
        xor     ecx, 0xffff
        jne     5f
        add     rax, 16
        jmp     1b
2:      lea     rcx, [rax+8]
        cmp     rcx, rdx
        ja      3f
        mov     rcx, [rdi+rax]
        xor     rcx, [rsi+rax]
        jne     4f
        add     rax, 8
3:      cmp     rax, rdx
        jae     9f
        movzx   ecx, byte ptr [rdi+rax]
        cmp     cl, [rsi+rax]
        jne     9f
        inc     rax
        jmp     3b
4:      bsf     rcx, rcx
        shr     ecx, 3
        add     rax, rcx
        jmp     9f
5:      bsf     ecx, ecx
        add     rax, rcx
9:

# __checksumCode: from, count -> the bytes as digits of a number to the base 257, modulo 2^31 - 1
# Starts with 17. Sixteen bytes are one step: each one times its power of 257.
# The remainder needs no division, since 2^31 counts as 1.
        pop     rcx
        pop     rsi
        mov     eax, 17
        sub     rcx, 16
        jb      2f
1:      imul    rax, rax, 282034563
        movzx   edx, byte ptr [rsi]
        imul    rdx, rdx, 1079017218
        add     rax, rdx
        movzx   edx, byte ptr [rsi+1]
        imul    rdx, rdx, 330081243
        add     rax, rdx
        movzx   edx, byte ptr [rsi+2]
        imul    rdx, rdx, 1346595130
        add     rax, rdx
        movzx   edx, byte ptr [rsi+3]
        imul    rdx, rdx, 1150007217
        add     rax, rdx
        movzx   edx, byte ptr [rsi+4]
        imul    rdx, rdx, 1090750511
        add     rax, rdx
        movzx   edx, byte ptr [rsi+5]
        imul    rdx, rdx, 1775709275
        add     rax, rdx
        movzx   edx, byte ptr [rsi+6]
        imul    rdx, rdx, 483199522
        add     rax, rdx
        movzx   edx, byte ptr [rsi+7]
        imul    rdx, rdx, 1213495441
        add     rax, rdx
        movzx   edx, byte ptr [rsi+8]
        imul    rdx, rdx, 623063367
        add     rax, rdx
        movzx   edx, byte ptr [rsi+9]
        imul    rdx, rdx, 336663071
        add     rax, rdx
        movzx   edx, byte ptr [rsi+10]
        imul    rdx, rdx, 168429323
        add     rax, rdx
        movzx   edx, byte ptr [rsi+11]
        imul    rdx, rdx, 67503107
        add     rax, rdx
        movzx   edx, byte ptr [rsi+12]
        imul    rdx, rdx, 16974593
        add     rax, rdx
        movzx   edx, byte ptr [rsi+13]
        imul    rdx, rdx, 66049
        add     rax, rdx
        movzx   edx, byte ptr [rsi+14]
        imul    rdx, rdx, 257
        add     rax, rdx
        movzx   edx, byte ptr [rsi+15]
        add     rax, rdx
        mov     rdx, rax
        shr     rdx, 31
        and     eax, 0x7fffffff
        add     rax, rdx
        mov     rdx, rax
        shr     rdx, 31
        and     eax, 0x7fffffff
        add     rax, rdx
        add     rsi, 16
        sub     rcx, 16
        jae     1b
2:      add     rcx, 16
        je      4f
3:      imul    rax, rax, 257
        movzx   edx, byte ptr [rsi]
        add     rax, rdx
        mov     rdx, rax
        shr     rdx, 31
        and     eax, 0x7fffffff
        add     rax, rdx
        inc     rsi
        dec     rcx
        jne     3b
4:      lea     rdx, [rax-0x7fffffff]
        cmp     rax, 0x7fffffff
        cmovae  rax, rdx

# __plain: from, end -> address of the first quote, backslash or control byte, or end
        pop     rdx
        pop     rax
        mov     ecx, 0x22222222
        movd    xmm8, ecx
        pshufd  xmm8, xmm8, 0
        mov     ecx, 0x5c5c5c5c
        movd    xmm9, ecx
        pshufd  xmm9, xmm9, 0
        mov     ecx, 0x1f1f1f1f
        movd    xmm10, ecx
        pshufd  xmm10, xmm10, 0
1:      mov     rdi, rdx
        sub     rdi, rax
        jbe     9f
        cmp     rdi, 16
        jae     2f
        mov     ecx, eax
        and     ecx, 0xfff
        cmp     ecx, 0xff0
        ja      4f
2:      movdqu  xmm0, [rax]
        movdqa  xmm1, xmm0
        pcmpeqb xmm1, xmm8
        movdqa  xmm2, xmm0
        pcmpeqb xmm2, xmm9
        por     xmm1, xmm2
        movdqa  xmm2, xmm0
        pminub  xmm2, xmm10
        pcmpeqb xmm2, xmm0
        por     xmm1, xmm2
        pmovmskb ecx, xmm1
        cmp     rdi, 16
        jae     3f
        bts     ecx, edi
3:      test    ecx, ecx
        jne     5f
        add     rax, 16
        jmp     1b
4:      movzx   ecx, byte ptr [rax]
        cmp     cl, 0x20
        jb      9f
        cmp     cl, 0x22
        je      9f
        cmp     cl, 0x5c
        je      9f
        inc     rax
        cmp     rax, rdx
        jb      4b
        jmp     9f
5:      bsf     ecx, ecx
        add     rax, rcx
9:

# __hashCode: from, count, seed -> 31 bits
# Folds 16 bytes at a time through a 128-bit product, as wyhash does.
        pop     r10
        pop     rcx
        pop     rsi
        mov     r8, 0xa0761d6478bd642f
        mov     r9, 0xe7037ed1a0b428db
        mov     r11, rcx
        xor     r10, r8
1:      cmp     rcx, 16
        jbe     2f
        mov     rax, [rsi]
        xor     rax, r9
        mov     rdx, [rsi+8]
        xor     rdx, r10
        mul     rdx
        xor     rax, rdx
        mov     r10, rax
        add     rsi, 16
        sub     rcx, 16
        jmp     1b
2:      xor     eax, eax
        xor     edx, edx
        cmp     ecx, 8
        jb      3f
        mov     rax, [rsi]
        mov     rdx, [rsi+rcx-8]
        jmp     5f
3:      cmp     ecx, 4
        jb      4f
        mov     eax, [rsi]
        mov     edx, [rsi+rcx-4]
        jmp     5f
4:      test    ecx, ecx
        je      5f
        movzx   eax, byte ptr [rsi]
        movzx   edi, byte ptr [rsi+rcx-1]
        shl     eax, 8
        or      eax, edi
        shr     ecx, 1
        movzx   edx, byte ptr [rsi+rcx]
5:      xor     rax, r9
        xor     rdx, r10
        mul     rdx
        xor     rax, rdx
        xor     r11, r9
        mul     r11
        xor     rax, rdx
        shr     rax, 33
9:

# __dot64: a, b, count -> the sum of the products of two rows of Floats
# Two pairs at a time, and the lower sum before the upper one, so the result is
# that of a plain loop.
        pop     rdx
        pop     rdi
        pop     rsi
        pxor    xmm0, xmm0
        xor     ecx, ecx
        cmp     rdx, 2
        jb      2f
        sub     rdx, 2
1:      movupd  xmm1, [rsi+rcx*8]
        movupd  xmm2, [rdi+rcx*8]
        mulpd   xmm1, xmm2
        addsd   xmm0, xmm1
        unpckhpd xmm1, xmm1
        addsd   xmm0, xmm1
        add     rcx, 2
        cmp     rcx, rdx
        jbe     1b
        add     rdx, 2
2:      cmp     rcx, rdx
        jae     3f
        movsd   xmm1, [rsi+rcx*8]
        mulsd   xmm1, [rdi+rcx*8]
        addsd   xmm0, xmm1
3:      movq    rax, xmm0

# __dot32: a, b, count -> the same for numbers of 4 bytes
# Eight sums side by side, each of every eighth product, which are added at the end:
# the processor does not have to wait for one addition before it begins the next.
# With a count below zero they are -count numbers of 1 byte with a sign, a multiple of 8 and at most
# 65536 of them, and the result is a whole number.
        pop     rdx
        pop     rdi
        pop     rsi
        pxor    xmm0, xmm0
        pxor    xmm1, xmm1
        pxor    xmm8, xmm8
        pxor    xmm9, xmm9
        xor     ecx, ecx
        test    rdx, rdx
        js      5f
        sub     rdx, 8
        jb      2f
1:      cvtps2pd xmm2, [rsi+rcx*4]
        cvtps2pd xmm10, [rdi+rcx*4]
        mulpd   xmm2, xmm10
        addpd   xmm0, xmm2
        cvtps2pd xmm2, [rsi+rcx*4+8]
        cvtps2pd xmm10, [rdi+rcx*4+8]
        mulpd   xmm2, xmm10
        addpd   xmm1, xmm2
        cvtps2pd xmm2, [rsi+rcx*4+16]
        cvtps2pd xmm10, [rdi+rcx*4+16]
        mulpd   xmm2, xmm10
        addpd   xmm8, xmm2
        cvtps2pd xmm2, [rsi+rcx*4+24]
        cvtps2pd xmm10, [rdi+rcx*4+24]
        mulpd   xmm2, xmm10
        addpd   xmm9, xmm2
        add     rcx, 8
        cmp     rcx, rdx
        jbe     1b
2:      add     rdx, 8
        addpd   xmm0, xmm1
        addpd   xmm8, xmm9
        addpd   xmm0, xmm8
        movapd  xmm1, xmm0
        unpckhpd xmm1, xmm1
        addsd   xmm0, xmm1
3:      cmp     rcx, rdx
        jae     4f
        cvtss2sd xmm1, [rsi+rcx*4]
        cvtss2sd xmm2, [rdi+rcx*4]
        mulsd   xmm1, xmm2
        addsd   xmm0, xmm1
        inc     rcx
        jmp     3b
4:      movq    rax, xmm0
        jmp     9f
5:      neg     rdx
6:      movsd   xmm2, qword ptr [rsi+rcx]
        movsd   xmm3, qword ptr [rdi+rcx]
        pxor    xmm1, xmm1
        pxor    xmm8, xmm8
        pcmpgtb xmm1, xmm2
        pcmpgtb xmm8, xmm3
        punpcklbw xmm2, xmm1
        punpcklbw xmm3, xmm8
        pmaddwd xmm2, xmm3
        paddd   xmm0, xmm2
        add     rcx, 8
        cmp     rcx, rdx
        jb      6b
        pshufd  xmm1, xmm0, 0x4e
        paddd   xmm0, xmm1
        pshufd  xmm1, xmm0, 0xb1
        paddd   xmm0, xmm1
        movd    eax, xmm0
        cdqe
9:

# __ascii: from, end -> address of the first byte above 127, or end
        pop     rdx
        pop     rax
1:      lea     rcx, [rax+16]
        cmp     rcx, rdx
        ja      2f
        movdqu  xmm0, [rax]
        pmovmskb ecx, xmm0
        test    ecx, ecx
        jne     3f
        add     rax, 16
        jmp     1b
2:      cmp     rax, rdx
        jae     9f
        cmp     byte ptr [rax], 0
        jl      9f
        inc     rax
        jmp     2b
3:      bsf     ecx, ecx
        add     rax, rcx
9:

# __bump: counter, change
# Adds to a counter and keeps its highest value in the next word.
        pop     rdx
        pop     rcx
        add     rdx, [rcx]
        mov     [rcx], rdx
        cmp     rdx, [rcx+8]
        jle     9f
        mov     [rcx+8], rdx
9:

# __probe: cells, mask, tag, start -> the next cell that is 0 or has the tag above bit 32
        pop     rax
        pop     rdx
        pop     rcx
        pop     rsi
1:      and     rax, rcx
        mov     rdi, [rsi+rax*8]
        test    rdi, rdi
        je      9f
        shr     rdi, 32
        cmp     rdi, rdx
        je      9f
        inc     rax
        jmp     1b
9:

# __lesserCode: a, b, high -> the smaller Float, or the larger one when high is 1
# NaN wins over every number, and -0.0 counts as smaller than 0.0.
        pop     rsi
        pop     rcx
        pop     rax
        movq    xmm0, rax
        movq    xmm1, rcx
        ucomisd xmm0, xmm1
        jp      3f
        je      1f
        seta    dl
        movzx   edx, dl
        cmp     edx, esi
        je      9f
        mov     rax, rcx
        jmp     9f
1:      test    esi, esi
        jne     2f
        or      rax, rcx
        jmp     9f
2:      and     rax, rcx
        jmp     9f
3:      addsd   xmm0, xmm1
        movq    rax, xmm0
9:

# __wholeCode: value, kind -> the whole Float below (0), above (1) or nearest (2)
# Kind 2 rounds a half away from zero. A result of zero keeps the sign.
        pop     rcx
        pop     rax
        movq    xmm0, rax
        mov     rdx, rax
        shl     rdx, 1
        shr     rdx, 1
        mov     rsi, 0x4330000000000000
        cmp     rdx, rsi
        jae     9f
        cvttsd2si rdx, xmm0
        pxor    xmm1, xmm1
        cvtsi2sd xmm1, rdx
        cmp     ecx, 1
        je      1f
        ja      2f
        ucomisd xmm1, xmm0
        jbe     4f
        dec     rdx
        jmp     3f
1:      ucomisd xmm0, xmm1
        jbe     4f
        inc     rdx
        jmp     3f
2:      movaps  xmm2, xmm0
        subsd   xmm2, xmm1
        movq    rsi, xmm2
        shl     rsi, 1
        shr     rsi, 1
        mov     rdi, 0x3fe0000000000000
        cmp     rsi, rdi
        jb      4f
        mov     rsi, rax
        sar     rsi, 63
        or      rsi, 1
        add     rdx, rsi
3:      cvtsi2sd xmm1, rdx
4:      movq    rdx, xmm1
        shr     rax, 63
        shl     rax, 63
        or      rax, rdx
9:

# __start: text -> the address of its bytes, for a text in one piece
        pop     rcx
        mov     rax, [rcx+16]
        test    rax, rax
        jne     9f
        lea     rax, [rcx+24]
9:

# __equal: a, b -> 1 or 0 for two texts of the same length, or -1 when one lies in pieces
        pop     rsi
        pop     rdi
        mov     rdx, [rdi]
        mov     rax, [rdi+16]
        lea     rcx, [rdi+24]
        test    rax, rax
        js      7f
        cmove   rax, rcx
        mov     r8, [rsi+16]
        lea     rcx, [rsi+24]
        test    r8, r8
        js      7f
        cmove   r8, rcx
        cmp     rdx, 16
        jae     4f
        cmp     rdx, 8
        jae     3f
        cmp     rdx, 4
        jae     2f
        test    rdx, rdx
        je      8f
        movzx   ecx, byte ptr [rax]
        cmp     cl, [r8]
        jne     6f
        movzx   ecx, byte ptr [rax+rdx-1]
        cmp     cl, [r8+rdx-1]
        jne     6f
        shr     rdx, 1
        movzx   ecx, byte ptr [rax+rdx]
        cmp     cl, [r8+rdx]
        jne     6f
        jmp     8f
2:      mov     ecx, [rax]
        cmp     ecx, [r8]
        jne     6f
        mov     ecx, [rax+rdx-4]
        cmp     ecx, [r8+rdx-4]
        jne     6f
        jmp     8f
3:      mov     rcx, [rax]
        cmp     rcx, [r8]
        jne     6f
        mov     rcx, [rax+rdx-8]
        cmp     rcx, [r8+rdx-8]
        jne     6f
        jmp     8f
4:      xor     ecx, ecx
        sub     rdx, 16
5:      movdqu  xmm0, [rax+rcx]
        movdqu  xmm1, [r8+rcx]
        pcmpeqb xmm0, xmm1
        pmovmskb r9d, xmm0
        cmp     r9d, 0xffff
        jne     6f
        cmp     rcx, rdx
        jae     8f
        add     rcx, 16
        cmp     rcx, rdx
        cmova   rcx, rdx
        jmp     5b
6:      xor     eax, eax
        jmp     9f
7:      mov     rax, -1
        jmp     9f
8:      mov     eax, 1
9:

# __findText: cells, mask, tag, items, key, count -> the position of this text, or -1 minus the free cell
# A text starts with its length. Its address stands in the third word, or is 0
# when the bytes follow in the fourth. Keys never lie in several pieces.
        pop     r8
        pop     rdi
        pop     r9
        pop     rdx
        pop     rcx
        pop     rsi
        mov     r10, rdx
1:      and     r10, rcx
        mov     rax, [rsi+r10*8]
        test    rax, rax
        je      8f
        mov     r11, rax
        shr     r11, 32
        cmp     r11, rdx
        je      3f
2:      inc     r10
        jmp     1b
3:      mov     eax, eax
        mov     r11, [r9+rax*8-8]
        cmp     [r11], r8
        jne     2b
        push    rcx
        push    rsi
        mov     rsi, [r11+16]
        test    rsi, rsi
        jne     4f
        lea     rsi, [r11+24]
4:      xor     r11d, r11d
        cmp     r8, 8
        jb      6f
5:      mov     rcx, [rsi+r11]
        cmp     rcx, [rdi+r11]
        jne     7f
        add     r11, 8
        lea     rcx, [r11+8]
        cmp     rcx, r8
        jbe     5b
        mov     rcx, [rsi+r8-8]
        cmp     rcx, [rdi+r8-8]
        je      10f
        jmp     7f
6:      cmp     r8d, 4
        jb      11f
        mov     ecx, [rsi]
        cmp     ecx, [rdi]
        jne     7f
        mov     ecx, [rsi+r8-4]
        cmp     ecx, [rdi+r8-4]
        je      10f
        jmp     7f
11:     test    r8d, r8d
        je      10f
        movzx   ecx, byte ptr [rsi]
        cmp     cl, [rdi]
        jne     7f
        movzx   ecx, byte ptr [rsi+r8-1]
        cmp     cl, [rdi+r8-1]
        jne     7f
        mov     r11, r8
        shr     r11, 1
        movzx   ecx, byte ptr [rsi+r11]
        cmp     cl, [rdi+r11]
        je      10f
7:      pop     rsi
        pop     rcx
        jmp     2b
8:      mov     rax, r10
        not     rax
        jmp     9f
10:     add     rsp, 16
        dec     rax
9:

# __reindex: old cells, count, new cells, new mask
        pop     rcx
        pop     rdx
        pop     rdi
        pop     rsi
1:      test    rdi, rdi
        je      9f
        dec     rdi
        mov     rax, [rsi+rdi*8]
        test    rax, rax
        je      1b
        mov     r8, rax
        shr     r8, 32
2:      and     r8, rcx
        cmp     qword ptr [rdx+r8*8], 0
        je      3f
        inc     r8
        jmp     2b
3:      mov     [rdx+r8*8], rax
        jmp     1b
9:

# __sortWords: data, room of the same size, count -> where the sorted words are
# Stable. Few items take an insertion sort. Otherwise one byte at a time moves
# all items between the two blocks, and bytes that never differ are skipped.
        pop     rdx
        pop     rdi
        pop     rsi
        push    rbx
        cmp     rdx, 48
        ja      4f
        mov     ecx, 1
1:      cmp     rcx, rdx
        jae     9f
        mov     rax, rcx
        shl     rax, 3
        mov     r8, [rsi+rax]
2:      test    rax, rax
        je      3f
        mov     r10, [rsi+rax-8]
        cmp     r10, r8
        jbe     3f
        mov     [rsi+rax], r10
        sub     rax, 8
        jmp     2b
3:      mov     [rsi+rax], r8
        inc     rcx
        jmp     1b
4:      sub     rsp, 16384
        mov     r8, rdi
        mov     rdi, rsp
        mov     ecx, 2048
        xor     eax, eax
        rep stosq
        mov     rdi, r8
        mov     rcx, rdx
        shl     rcx, 3
        add     rcx, rsi
        mov     rax, rsi
5:      mov     r8, [rax]
        movzx   r9d, r8b
        inc     qword ptr [rsp+r9*8+0]
        shr     r8, 8
        movzx   r9d, r8b
        inc     qword ptr [rsp+r9*8+2048]
        shr     r8, 8
        movzx   r9d, r8b
        inc     qword ptr [rsp+r9*8+4096]
        shr     r8, 8
        movzx   r9d, r8b
        inc     qword ptr [rsp+r9*8+6144]
        shr     r8, 8
        movzx   r9d, r8b
        inc     qword ptr [rsp+r9*8+8192]
        shr     r8, 8
        movzx   r9d, r8b
        inc     qword ptr [rsp+r9*8+10240]
        shr     r8, 8
        movzx   r9d, r8b
        inc     qword ptr [rsp+r9*8+12288]
        shr     r8, 8
        movzx   r9d, r8b
        inc     qword ptr [rsp+r9*8+14336]
        add     rax, 8
        cmp     rax, rcx
        jb      5b
        xor     ecx, ecx
        mov     rbx, rsp
6:      mov     rax, [rsi]
        shr     rax, cl
        movzx   eax, al
        cmp     [rbx+rax*8], rdx
        je      8f
        xor     r8d, r8d
        mov     r9, rdi
7:      mov     r10, [rbx+r8*8]
        mov     [rbx+r8*8], r9
        shl     r10, 3
        add     r9, r10
        inc     r8d
        cmp     r8d, 256
        jb      7b
        mov     r8, rsi
        mov     r9, rdx
        shl     r9, 3
        add     r9, rsi
0:      mov     rax, [r8]
        mov     r10, rax
        shr     r10, cl
        movzx   r10d, r10b
        mov     r11, [rbx+r10*8]
        mov     [r11], rax
        add     r11, 8
        mov     [rbx+r10*8], r11
        add     r8, 8
        cmp     r8, r9
        jb      0b
        xchg    rsi, rdi
8:      add     rbx, 2048
        add     ecx, 8
        cmp     ecx, 64
        jb      6b
        add     rsp, 16384
9:      pop     rbx
        mov     rax, rsi

# __sortPairs: data, room of the same size, count -> where the sorted pairs of word and value are
# Stable. Few items take an insertion sort. Otherwise one byte at a time moves
# all items between the two blocks, and bytes that never differ are skipped.
        pop     rdx
        pop     rdi
        pop     rsi
        push    rbx
        cmp     rdx, 48
        ja      4f
        mov     ecx, 1
1:      cmp     rcx, rdx
        jae     9f
        mov     rax, rcx
        shl     rax, 4
        mov     r8, [rsi+rax]
        mov     r9, [rsi+rax+8]
2:      test    rax, rax
        je      3f
        mov     r10, [rsi+rax-16]
        cmp     r10, r8
        jbe     3f
        mov     [rsi+rax], r10
        mov     r10, [rsi+rax-8]
        mov     [rsi+rax+8], r10
        sub     rax, 16
        jmp     2b
3:      mov     [rsi+rax], r8
        mov     [rsi+rax+8], r9
        inc     rcx
        jmp     1b
4:      sub     rsp, 16384
        mov     r8, rdi
        mov     rdi, rsp
        mov     ecx, 2048
        xor     eax, eax
        rep stosq
        mov     rdi, r8
        mov     rcx, rdx
        shl     rcx, 4
        add     rcx, rsi
        mov     rax, rsi
5:      mov     r8, [rax]
        movzx   r9d, r8b
        inc     qword ptr [rsp+r9*8+0]
        shr     r8, 8
        movzx   r9d, r8b
        inc     qword ptr [rsp+r9*8+2048]
        shr     r8, 8
        movzx   r9d, r8b
        inc     qword ptr [rsp+r9*8+4096]
        shr     r8, 8
        movzx   r9d, r8b
        inc     qword ptr [rsp+r9*8+6144]
        shr     r8, 8
        movzx   r9d, r8b
        inc     qword ptr [rsp+r9*8+8192]
        shr     r8, 8
        movzx   r9d, r8b
        inc     qword ptr [rsp+r9*8+10240]
        shr     r8, 8
        movzx   r9d, r8b
        inc     qword ptr [rsp+r9*8+12288]
        shr     r8, 8
        movzx   r9d, r8b
        inc     qword ptr [rsp+r9*8+14336]
        add     rax, 16
        cmp     rax, rcx
        jb      5b
        xor     ecx, ecx
        mov     rbx, rsp
6:      mov     rax, [rsi]
        shr     rax, cl
        movzx   eax, al
        cmp     [rbx+rax*8], rdx
        je      8f
        xor     r8d, r8d
        mov     r9, rdi
7:      mov     r10, [rbx+r8*8]
        mov     [rbx+r8*8], r9
        shl     r10, 4
        add     r9, r10
        inc     r8d
        cmp     r8d, 256
        jb      7b
        mov     r8, rsi
        mov     r9, rdx
        shl     r9, 4
        add     r9, rsi
0:      mov     rax, [r8]
        mov     r10, rax
        shr     r10, cl
        movzx   r10d, r10b
        mov     r11, [rbx+r10*8]
        mov     [r11], rax
        mov     rax, [r8+8]
        mov     [r11+8], rax
        add     r11, 16
        mov     [rbx+r10*8], r11
        add     r8, 16
        cmp     r8, r9
        jb      0b
        xchg    rsi, rdi
8:      add     rbx, 2048
        add     ecx, 8
        cmp     ecx, 64
        jb      6b
        add     rsp, 16384
9:      pop     rbx
        mov     rax, rsi

# __sortKeys: from, step, count, to, kind
# Keys whose unsigned order is the order of the values. Kind 0 is Int, 1 Float
# and 2 turns such a key back into a Float. Every NaN has the largest key. A
# step of 16 also writes positions, and there both zeros have the same key.
        pop     r8
        pop     rdi
        pop     rcx
        pop     rdx
        pop     rsi
        mov     r9, 0x8000000000000000
        xor     r10d, r10d
1:      cmp     r10, rcx
        jae     9f
        mov     rax, [rsi+r10*8]
        test    r8, r8
        je      3f
        cmp     r8d, 1
        jne     6f
        movq    xmm0, rax
        ucomisd xmm0, xmm0
        jnp     5f
        mov     rax, 0x7ff8000000000000
5:      cmp     rax, r9
        jne     7f
        cmp     edx, 16
        jne     7f
        xor     eax, eax
7:      mov     r11, rax
        jmp     2f
6:      mov     r11, rax
        not     r11
2:      sar     r11, 63
        shr     r11, 1
        xor     rax, r11
3:      xor     rax, r9
        mov     [rdi], rax
        cmp     edx, 16
        jne     4f
        mov     [rdi+8], r10
4:      add     rdi, rdx
        inc     r10
        jmp     1b
9:

# __gather: pairs, count, from, to
# Collect the words whose positions follow the keys of sorted pairs.
        pop     rdi
        pop     rsi
        pop     rcx
        pop     rdx
        xor     r8d, r8d
1:      cmp     r8, rcx
        jae     9f
        mov     rax, [rdx+8]
        mov     rax, [rsi+rax*8]
        mov     [rdi+r8*8], rax
        add     rdx, 16
        inc     r8
        jmp     1b
9:

# __front: address, count -> up to 8 bytes as a big-endian number, padded with zeros
        pop     rcx
        pop     rsi
        cmp     rcx, 8
        jl      1f
        mov     rax, [rsi]
        bswap   rax
        jmp     9f
1:      xor     eax, eax
        test    rcx, rcx
        jle     9f
        mov     edx, 8
        sub     edx, ecx
2:      movzx   edi, byte ptr [rsi]
        shl     rax, 8
        or      rax, rdi
        inc     rsi
        dec     ecx
        jne     2b
        mov     ecx, edx
        shl     ecx, 3
        shl     rax, cl
9:

# __search: text, count, part, size -> offset of the first match, or -1
# The size is at least 1. Sixteen places at a time, only those where the
# first and the last byte fit are compared in full. That can take as long as
# the product of both sizes when many places begin like the part. So the search
# gives up after too many bytes compared in vain for the way it has come. The
# result is then -2 minus the place where __seek goes on.
        pop     r8
        pop     rdx
        pop     rcx
        pop     rsi
        push    rbx
        push    r12
        xor     r12d, r12d
        sub     rcx, r8
        jl      8f
        movzx   eax, byte ptr [rdx]
        movd    xmm8, eax
        punpcklbw xmm8, xmm8
        punpcklwd xmm8, xmm8
        pshufd  xmm8, xmm8, 0
        movzx   eax, byte ptr [rdx+r8-1]
        movd    xmm9, eax
        punpcklbw xmm9, xmm9
        punpcklwd xmm9, xmm9
        pshufd  xmm9, xmm9, 0
        xor     eax, eax
1:      lea     r10, [rax+15]
        cmp     r10, rcx
        ja      6f
        lea     r10, [rsi+rax]
        movdqu  xmm0, [r10]
        pcmpeqb xmm0, xmm8
        movdqu  xmm1, [r10+r8-1]
        pcmpeqb xmm1, xmm9
        pand    xmm0, xmm1
        pmovmskb r9d, xmm0
2:      test    r9d, r9d
        je      5f
        bsf     r10d, r9d
        lea     r11, [rax+r10]
        lea     r10d, [r9-1]
        and     r9d, r10d
        lea     r10, [rsi+r11]
        xor     edi, edi
3:      lea     rbx, [rdi+8]
        cmp     rbx, r8
        ja      4f
        mov     rbx, [r10+rdi]
        cmp     rbx, [rdx+rdi]
        jne     0f
        add     rdi, 8
        jmp     3b
4:      cmp     rdi, r8
        jae     9f
        movzx   ebx, byte ptr [r10+rdi]
        cmp     bl, [rdx+rdi]
        jne     0f
        inc     rdi
        jmp     4b
0:      add     r12, rdi
        lea     rbx, [r11*8+1024]
        cmp     r12, rbx
        jbe     2b
        not     r11
        dec     r11
        jmp     9f
5:      add     rax, 16
        jmp     1b
        # The last places come one at a time, as the last bit of a mask.
6:      cmp     rax, rcx
        ja      8f
        sub     rax, 15
        mov     r9d, 0x8000
        jmp     2b
8:      mov     r11, -1
9:      mov     rax, r11
        pop     r12
        pop     rbx

# __letters: from, count, to, first
# Copy and swap the case of the 26 letters that begin with the first one.
# Sixteen at a time. Moved by a constant, these letters are the smallest signed bytes.
        pop     r8
        pop     rdi
        pop     rcx
        pop     rsi
        xor     edx, edx
        cmp     rcx, 16
        jb      2f
        mov     eax, 128
        sub     eax, r8d
        movd    xmm3, eax
        punpcklbw xmm3, xmm3
        punpcklwd xmm3, xmm3
        pshufd  xmm3, xmm3, 0
        mov     eax, 0x9a9a9a9a
        movd    xmm4, eax
        pshufd  xmm4, xmm4, 0
        mov     eax, 0x20202020
        movd    xmm5, eax
        pshufd  xmm5, xmm5, 0
        lea     r9, [rcx-16]
1:      movdqu  xmm0, [rsi+rdx]
        movdqa  xmm1, xmm0
        paddb   xmm1, xmm3
        movdqa  xmm2, xmm4
        pcmpgtb xmm2, xmm1
        pand    xmm2, xmm5
        pxor    xmm0, xmm2
        movdqu  [rdi+rdx], xmm0
        cmp     rdx, r9
        jae     9f
        add     rdx, 16
        cmp     rdx, r9
        cmova   rdx, r9
        jmp     1b
2:      cmp     rdx, rcx
        jae     9f
        movzx   eax, byte ptr [rsi+rdx]
        mov     r9d, eax
        sub     r9d, r8d
        cmp     r9d, 26
        jae     3f
        xor     eax, 32
3:      mov     [rdi+rdx], al
        inc     rdx
        jmp     2b
9:

# __writeInt: value, to -> where its decimal digits end. Needs 24 bytes of room.
# Up to eight digits are worked out in one register and stored at once.
        pop     rdi
        pop     rax
        test    rax, rax
        jns     1f
        mov     byte ptr [rdi], 45
        inc     rdi
        neg     rax
1:      cmp     rax, 100
        jae     3f
        cmp     eax, 10
        jae     2f
        add     eax, 48
        mov     [rdi], al
        lea     rax, [rdi+1]
        jmp     9f
2:      imul    ecx, eax, 103
        shr     ecx, 10
        imul    edx, ecx, 10
        sub     eax, edx
        shl     eax, 8
        lea     eax, [rax+rcx+0x3030]
        mov     [rdi], ax
        lea     rax, [rdi+2]
        jmp     9f
# Three or four digits: two numbers of two, then four of one, as below.
3:      cmp     rax, 10000
        jae     3f
        imul    ecx, eax, 5243
        shr     ecx, 19
        imul    edx, ecx, 100
        sub     eax, edx
        shl     eax, 16
        or      eax, ecx
        imul    edx, eax, 103
        shr     edx, 10
        and     edx, 0xf000f
        imul    edx, edx, 2559
        shl     eax, 8
        sub     eax, edx
        bsf     rcx, rax
        and     ecx, 8
        add     eax, 0x30303030
        shr     eax, cl
        mov     [rdi], eax
        shr     ecx, 3
        lea     rax, [rdi+4]
        sub     rax, rcx
        jmp     9f
# Eight digits each: the first ones stay in RAX, the ones behind them wait in R10 and
# R9, and ESI counts those. R11 lets only the first ones lose their zeros.
# R9 and R10 begin at 0 because the portable edition follows every path to their use.
3:      xor     esi, esi
        xor     r9d, r9d
        xor     r10d, r10d
        mov     r11d, 56
        cmp     rax, 100000000
        jb      4f
        mov     r8, 0xabcc77118461cefd
        mov     r9, rax
        mul     r8
        shr     rdx, 26
        imul    rcx, rdx, 100000000
        sub     r9, rcx
        mov     rax, rdx
        inc     esi
        cmp     rax, 100000000
        jb      4f
        mov     r10, rax
        mul     r8
        shr     rdx, 26
        imul    rcx, rdx, 100000000
        sub     r10, rcx
        mov     rax, rdx
        inc     esi
# Two numbers of four digits, then four of two, then eight of one. The first digit
# stands in the lowest byte.
4:      imul    rdx, rax, 109951163
        shr     rdx, 40
        imul    rcx, rdx, 10000
        sub     rax, rcx
        shl     rax, 32
        or      rax, rdx
        imul    rdx, rax, 10486
        shr     rdx, 20
        mov     rcx, 0x7f0000007f
        and     rdx, rcx
        imul    rdx, rdx, 6553599
        shl     rax, 16
        sub     rax, rdx
        imul    rdx, rax, 103
        shr     rdx, 10
        mov     rcx, 0xf000f000f000f
        and     rdx, rcx
        imul    rdx, rdx, 2559
        shl     rax, 8
        sub     rax, rdx
        bsf     rcx, rax
        and     ecx, r11d
        mov     rdx, 0x3030303030303030
        add     rax, rdx
        shr     rax, cl
        mov     [rdi], rax
        shr     ecx, 3
        sub     rdi, rcx
        add     rdi, 8
        xor     r11d, r11d
        dec     esi
        js      5f
        mov     rax, r9
        je      4b
        mov     rax, r10
        jmp     4b
5:      mov     rax, rdi
9:

# __copyPlain: from, end, to -> how many bytes came before a quote, backslash, control byte or the end
# All of them are copied, and up to 15 bytes behind them change as well.
        pop     rdi
        pop     rcx
        pop     rsi
        mov     r8, rsi
        mov     eax, 0x22222222
        movd    xmm8, eax
        pshufd  xmm8, xmm8, 0
        mov     eax, 0x5c5c5c5c
        movd    xmm9, eax
        pshufd  xmm9, xmm9, 0
        mov     eax, 0x1f1f1f1f
        movd    xmm10, eax
        pshufd  xmm10, xmm10, 0
1:      mov     r9, rcx
        sub     r9, rsi
        jle     8f
        cmp     r9, 16
        jae     2f
        mov     eax, esi
        and     eax, 4095
        cmp     eax, 4080
        ja      5f
2:      movdqu  xmm0, [rsi]
        movdqu  [rdi], xmm0
        movdqa  xmm1, xmm0
        pcmpeqb xmm1, xmm8
        movdqa  xmm2, xmm0
        pcmpeqb xmm2, xmm9
        por     xmm1, xmm2
        movdqa  xmm2, xmm0
        pminub  xmm2, xmm10
        pcmpeqb xmm2, xmm0
        por     xmm1, xmm2
        pmovmskb eax, xmm1
        test    eax, eax
        jne     3f
        add     rsi, 16
        add     rdi, 16
        cmp     r9, 16
        jae     1b
        mov     rsi, rcx
        jmp     8f
3:      bsf     eax, eax
        cmp     rax, r9
        cmova   rax, r9
        add     rsi, rax
        jmp     8f
5:      movzx   eax, byte ptr [rsi]
        cmp     eax, 0x22
        je      8f
        cmp     eax, 0x5c
        je      8f
        cmp     eax, 0x20
        jb      8f
        mov     [rdi], al
        inc     rsi
        inc     rdi
        cmp     rsi, rcx
        jb      5b
8:      mov     rax, rsi
        sub     rax, r8

# __readInt: from, end, cell -> where the JSON number ends, 0 for no Int, -1 outside 64 bits
        pop     r8
        pop     rcx
        pop     rsi
        xor     r9d, r9d
        cmp     rsi, rcx
        jae     7f
        cmp     byte ptr [rsi], 45
        jne     1f
        inc     r9d
        inc     rsi
1:      mov     r10, rsi
        xor     eax, eax
2:      cmp     rsi, rcx
        jae     3f
        movzx   edx, byte ptr [rsi]
        sub     edx, 48
        cmp     edx, 9
        ja      3f
        lea     rax, [rax+rax*4]
        lea     rax, [rdx+rax*2]
        inc     rsi
        jmp     2b
3:      mov     rdx, rsi
        sub     rdx, r10
        je      7f
        cmp     rdx, 1
        je      4f
        cmp     byte ptr [r10], 48
        je      7f
4:      cmp     rsi, rcx
        jae     5f
        movzx   r10d, byte ptr [rsi]
        cmp     r10d, 46
        je      7f
        or      r10d, 32
        cmp     r10d, 101
        je      7f
5:      cmp     rdx, 19
        ja      8f
        test    r9d, r9d
        jne     6f
        test    rax, rax
        js      8f
        jmp     0f
6:      neg     rax
        je      0f
        jns     8f
0:      mov     [r8], rax
        mov     rax, rsi
        jmp     9f
7:      xor     eax, eax
        jmp     9f
8:      mov     rax, -1
9:

# __tenBits: power from -342 to 324, cell -> the cell, which gets the 128 leading bits of this power of ten, low word first
# Cut off, so 10^0 to 10^55 are exact. scripts/machine.py computes the table:
# 5^0 to 5^26, then 192 bits of every 27th power of ten from 10^-351 on. It also
# proves that these are enough for all 128 bits. The table stands in the code
# like a text, with a long jump over it and its address in RAX.
        pop     r8
        pop     rcx
        .byte   0xe9
        .long   2f - 1f
1:      tens
2:      lea     rax, [rip+1b]
        mov     rsi, rax
        lea     eax, [rcx+351]
        imul    ecx, eax, 2428
        shr     ecx, 16
        imul    edx, ecx, 27
        sub     eax, edx
        lea     ecx, [rcx+rcx*2]
        mov     r10, [rsi+rax*8]
        lea     rsi, [rsi+rcx*8+216]
        mov     rax, r10
        mul     qword ptr [rsi]
        mov     r9, rdx
        mov     rax, r10
        mul     qword ptr [rsi+8]
        add     r9, rax
        adc     rdx, 0
        mov     rdi, rdx
        mov     rax, r10
        mul     qword ptr [rsi+16]
        add     rdi, rax
        adc     rdx, 0
        test    rdx, rdx
        js      1f
        shld    rdx, rdi, 1
        shld    rdi, r9, 1
1:      mov     [r8], rdi
        mov     [r8+8], rdx
        mov     rax, r8

# __shortest: bits of a positive Float, place of the last digit that can matter, cell with the leading bits of 10^-place -> the shortest digits that read back as the same number
# The cell gets the place of the last digit. This is Schubfach by Raffaello
# Giulietti: the number and the middles between it and its neighbours times 4
# and the power of ten, each with a last bit that stands for all that follows.
        pop     r8
        pop     rsi
        pop     rax
.macro  scale number
        mov     rax, \number
        mul     r9
        mov     rcx, rdx
        mov     rax, \number
        mul     r10
        add     rax, rcx
        adc     rdx, 0
        cmp     rax, 1
        seta    al
        movzx   eax, al
        or      rax, rdx
        mov     \number, rax
.endm
        push    rbx
        push    r12
        push    r13
        mov     r9, [r8]
        mov     r10, [r8+8]
        lea     edx, [rsi+55]
        mov     ecx, 55
        cmp     ecx, edx
        adc     r9, 0
        adc     r10, 0
        mov     rcx, rax
        shr     rcx, 52
        mov     rdx, 0xfffffffffffff
        and     rax, rdx
        xor     ebx, ebx
        test    ecx, ecx
        je      1f
        bts     rax, 52
        dec     ecx
        je      1f
        test    rdx, rax
        sete    bl
1:      imul    rdx, rsi, -1741647
        sar     rdx, 19
        lea     ecx, [rcx+rdx-1073]
        mov     r11d, eax
        and     r11d, 1
        shl     rax, 2
        lea     r12, [rax+2]
        lea     r13, [rax+rbx-2]
        mov     rdi, rax
        shl     rdi, cl
        shl     r12, cl
        shl     r13, cl
        scale   rdi
        scale   r12
        scale   r13
        sub     r12, r11
        add     r13, r11
        mov     r11, rdi
        shr     r11, 2
        cmp     r11, 10
        jb      3f
        mov     rax, r11
        mov     rdx, 0xcccccccccccccccd
        mul     rdx
        shr     rdx, 3
        lea     rax, [rdx+rdx*4]
        shl     rax, 3
        cmp     r13, rax
        setbe   cl
        add     rax, 40
        cmp     rax, r12
        setbe   al
        cmp     al, cl
        je      3f
        movzx   eax, al
        add     rax, rdx
        inc     rsi
7:        mov     rdx, 0xc767074b22e90e21
        imul    rdx, rax
        ror     rdx, 8
        mov     rcx, 0x2af31dc461
        cmp     rdx, rcx
        ja      1f
        mov     rax, rdx
        add     rsi, 8
        jmp     7b
1:        mov     rdx, 0xd288ce703afb7e91
        imul    rdx, rax
        ror     rdx, 4
        mov     rcx, 0x68db8bac710cb
        cmp     rdx, rcx
        ja      1f
        mov     rax, rdx
        add     rsi, 4
1:        mov     rdx, 0x8f5c28f5c28f5c29
        imul    rdx, rax
        ror     rdx, 2
        mov     rcx, 0x28f5c28f5c28f5c
        cmp     rdx, rcx
        ja      1f
        mov     rax, rdx
        add     rsi, 2
1:        mov     rdx, 0xcccccccccccccccd
        imul    rdx, rax
        ror     rdx, 1
        mov     rcx, 0x1999999999999999
        cmp     rdx, rcx
        ja      1f
        mov     rax, rdx
        add     rsi, 1
1:      jmp     9f
3:      lea     rax, [r11*4]
        cmp     r13, rax
        setbe   cl
        lea     rdx, [rax+4]
        cmp     rdx, r12
        setbe   dl
        cmp     dl, cl
        je      4f
        movzx   eax, dl
        add     rax, r11
        jmp     9f
4:      add     rax, 2
        mov     edx, r11d
        and     edx, 1
        add     rdx, rdi
        cmp     rdx, rax
        seta    al
        movzx   eax, al
        add     rax, r11
        cmp     rax, 10
        jne     9f
        mov     eax, 1
        inc     rsi
9:      mov     [r8], rsi
        pop     r13
        pop     r12
        pop     rbx

# __scaled: digits, power of ten from -342 to 308, cell with its leading bits -> bits of the nearest Float
# The digits are from 1 to 2^63. This is the method of Daniel Lemire with all
# 128 bits. Only powers from -4 to 23 allow a half, and it goes to the even
# neighbour. Too large numbers become infinite.
        pop     r8
        pop     r9
        pop     rax
        bsr     rcx, rax
        xor     ecx, 63
        shl     rax, cl
        mov     r10d, ecx
        mov     rsi, rax
        mov     r11, [r8]
        lea     edx, [r9+27]
        cmp     edx, 27
        adc     r11, 0
        mul     r11
        mov     rdi, rdx
        mov     rax, rsi
        mul     qword ptr [r8+8]
        add     rdi, rax
        adc     rdx, 0
        mov     rcx, rdx
        shr     rcx, 63
        imul    r11, r9, 217706
        sar     r11, 16
        lea     r11, [r11+rcx+1085]
        sub     r11, r10
        add     ecx, 9
        test    r11, r11
        jns     1f
        sub     rcx, r11
        xor     r11d, r11d
        cmp     rcx, 64
        jae     4f
1:      mov     rax, rdx
        shr     rax, cl
        lea     r10d, [r9+4]
        cmp     r10d, 27
        ja      2f
        test    rdi, rdi
        jne     2f
        mov     rsi, rax
        shl     rsi, cl
        cmp     rsi, rdx
        jne     2f
        mov     esi, eax
        and     esi, 3
        cmp     esi, 1
        jne     2f
        dec     rax
2:      inc     rax
        shr     rax, 1
        cmp     r11, 2046
        jae     3f
        shl     r11, 52
        add     rax, r11
        jmp     9f
3:      mov     rax, 0x7ff0000000000000
        jmp     9f
4:      xor     eax, eax
9:

# __freeSlot: size -> a free block of that size, or 0
        pop     rax
        cmp     rax, 1024
        ja      3f
        add     rax, 7
        shr     rax, 3
        movzx   eax, byte ptr ds:[rax+268500992]
2:      shl     eax, 4
        mov     rdx, [rax+268501368]
        test    rdx, rdx
        je      8f
        mov     rax, [rdx+24]
        test    rax, rax
        je      9f
        mov     rcx, [rax]
        mov     [rdx+24], rcx
        inc     qword ptr [rdx+16]
        inc     qword ptr ds:[268437536]
        jmp     9f
3:      cmp     rax, 15296
        ja      8f
        add     rax, 63
        shr     rax, 6
        movzx   eax, byte ptr ds:[rax+268501128]
        jmp     2b
8:      xor     eax, eax
9:

# __giveSlot: block -> 1 when its area is empty or was full
        pop     rdi
        mov     rax, rdi
        mov     rdx, rdi
        and     rax, -65536
        shr     rdx, 10
        and     edx, 4032
        add     rax, rdx
        mov     rdx, [rax+24]
        mov     [rdi], rdx
        mov     [rax+24], rdi
        xor     edx, edx
        xor     ecx, ecx
        dec     qword ptr [rax+16]
        sete    dl
        cmp     qword ptr [rax+8], 0
        sete    cl
        or      edx, ecx
        mov     eax, edx

# __dropQuick: value -> 0 done, 1 dispose of a group, 2 another kind, 3 its area needs attention
# A record without owned fields and a list of plain numbers or rows go at once when
# they have a small block of memory. The kinds of such lists end with the same 32 bits.
        pop     rdi
        mov     rax, [rdi+8]
        test    rax, rax
        je      8f
        dec     rax
        mov     [rdi+8], rax
        jne     8f
        mov     rax, [rdi+16]
        lea     rdx, [rdi+32]
        cmp     rax, rdx
        jne     2f
        cmp     qword ptr [rdi+24], 0
        jne     5f
        mov     rax, [rdi]
        sub     ds:[268435464], rax
        mov     eax, 32
1:      sub     ds:[268437520], rax
        mov     rax, rdi
        mov     rdx, rdi
        and     rax, -65536
        shr     rdx, 10
        and     edx, 4032
        add     rax, rdx
        mov     rdx, [rax+24]
        mov     [rdi], rdx
        mov     [rax+24], rdi
        xor     edx, edx
        xor     ecx, ecx
        dec     qword ptr [rax+16]
        sete    dl
        cmp     qword ptr [rax+8], 0
        sete    cl
        or      edx, ecx
        lea     eax, [rdx+rdx*2]
        jmp     9f
2:      cmp     rax, -1
        jne     3f
        cmp     qword ptr [rdi+24], 0
        jne     4f
        mov     rax, [rdi]
        cmp     rax, 64
        ja      4f
        lea     rax, [rax*8+32]
        jmp     1b
3:      cmp     rax, -5
        je      4f
        cmp     eax, -2
        jne     5f
        test    rax, rax
        jns     5f
        mov     rax, [rdi+24]
        cmp     rax, 1908
        ja      4f
        shl     rax, 3
        sub     ds:[268437552], rax
        mov     eax, 32
        jmp     1b
4:      mov     eax, 1
        jmp     9f
5:      mov     eax, 2
        jmp     9f
8:      xor     eax, eax
9:

# __disposeRun: group, cell -> the group to go on with, or 0
# Follows the children of dead groups with an explicit stack: the counter of a
# waiting parent holds the parent above it. It stops when the cell asks for
# something rare: 1 look after the area in the next word, 2 drop the value
# there, 3 free the block there with the size in the word after it, 4 look for more
# fields of this large record. The items of a list may stand anywhere, so it asks for
# those of the next steps in time.
        pop     r8
        pop     rsi
        mov     qword ptr [r8], 0
1:      test    rsi, rsi
        je      9f
        cmp     qword ptr [rsi+16], -5
        je      2f
        mov     rax, [rsi+24]
        test    rax, rax
        je      5f
        tzcnt   rcx, rax
        lea     rdx, [rax-1]
        and     rdx, rax
        mov     [rsi+24], rdx
        mov     rdi, [rsi+rcx*8+32]
        jmp     3f
2:      mov     rax, [rsi]
        test    rax, rax
        je      6f
        dec     rax
        mov     [rsi], rax
        mov     rdi, [rsi+rax*8+32]
        cmp     rax, 8
        jb      3f
        mov     rdx, [rsi+rax*8-32]
        prefetcht0 [rdx]
        prefetcht0 [rdx+64]
3:      mov     rax, [rdi+8]
        test    rax, rax
        je      1b
        dec     rax
        mov     [rdi+8], rax
        jne     1b
        mov     rax, [rdi+16]
        lea     rdx, [rdi+32]
        cmp     rax, rdx
        jne     4f
        cmp     qword ptr [rdi+24], 0
        jne     0f
        mov     rax, [rdi]
        sub     ds:[268435464], rax
        sub     qword ptr ds:[268437520], 32
        jmp     8f
4:      cmp     rax, -1
        je      4f
        cmp     rax, -5
        je      4f
        cmp     eax, -2
        jne     0f
        test    rax, rax
        js      7f
0:      mov     qword ptr [rdi+8], 1
        mov     qword ptr [r8], 2
        mov     [r8+8], rdi
        jmp     9f
4:      mov     [rdi+8], rsi
        mov     rsi, rdi
        jmp     1b
5:      mov     rax, [rsi]
        cmp     rax, 64
        ja      5f
        mov     rdi, rsi
        mov     rsi, [rdi+8]
        lea     rax, [rax*8+32]
        sub     ds:[268437520], rax
        jmp     8f
5:      mov     qword ptr [r8], 4
        jmp     9f
6:      mov     rdi, rsi
        mov     rsi, [rdi+8]
        mov     rax, [rdi+24]
        lea     rax, [rax*8+32]
        sub     ds:[268437520], rax
        jmp     6f
7:      mov     rax, [rdi+24]
        shl     rax, 3
        sub     ds:[268437552], rax
        sub     qword ptr ds:[268437520], 32
        add     rax, 32
6:      cmp     rax, 15296
        jbe     8f
        mov     qword ptr [r8], 3
        mov     [r8+8], rdi
        mov     [r8+16], rax
        jmp     9f
8:
        mov     rax, rdi
        mov     rdx, rdi
        and     rax, -65536
        shr     rdx, 10
        and     edx, 4032
        add     rax, rdx
        mov     rdx, [rax+24]
        mov     [rdi], rdx
        mov     [rax+24], rdi
        xor     edx, edx
        xor     ecx, ecx
        dec     qword ptr [rax+16]
        sete    dl
        cmp     qword ptr [rax+8], 0
        sete    cl
        or      edx, ecx
        test    edx, edx
        je      1b
        mov     qword ptr [r8], 1
        mov     [r8+8], rax
9:      mov     rax, rsi

# __joinQuick: a, b -> 0 when text b follows the bytes of a in the block of a, 1 when b still needs its release, 2 for all other cases
# The usual case of out += part: only one place uses a, and there is room.
        pop     rsi
        pop     rdi
        mov     eax, 2
        cmp     qword ptr [rdi+8], 1
        jne     9f
        cmp     qword ptr [rdi+24], 0
        jne     9f
        mov     r8, [rdi+16]
        test    r8, r8
        jle     9f
        mov     rcx, [rsi]
        cmp     rcx, 256
        ja      9f
        mov     r9, [rdi]
        lea     r10, [r9+rcx]
        lea     rdx, [rdi+32]
        cmp     r8, rdx
        je      6f
        mov     r11, [rdx]
        jmp     1f
6:      mov     r11, rdi
        mov     rdx, rdi
        and     r11, -65536
        shr     rdx, 10
        and     edx, 4032
        mov     r11, [r11+rdx+40]
        mov     r11, [r11+8]
        mov     edx, 2016
        sub     r11, 32
        cmp     r11, rdx
        cmova   r11, rdx
1:      cmp     r10, r11
        jg      9f
        cmp     r10, 1073741824
        ja      9f
        mov     rdx, [rsi+16]
        lea     r11, [rsi+24]
        test    rdx, rdx
        js      9f
        cmove   rdx, r11
        mov     [rdi], r10
        add     ds:[268435480], rcx
        add     ds:[268437568], r9
        mov     rax, ds:[268435464]
        add     rax, rcx
        mov     ds:[268435464], rax
        cmp     rax, ds:[268435472]
        jle     2f
        mov     ds:[268435472], rax
2:      add     r8, r9
        cmp     ecx, 16
        ja      5f
        cmp     ecx, 8
        jb      3f
        mov     rax, [rdx]
        mov     r9, [rdx+rcx-8]
        mov     [r8], rax
        mov     [r8+rcx-8], r9
        jmp     7f
3:      cmp     ecx, 4
        jb      4f
        mov     eax, [rdx]
        mov     r9d, [rdx+rcx-4]
        mov     [r8], eax
        mov     [r8+rcx-4], r9d
        jmp     7f
4:      test    ecx, ecx
        je      7f
        mov     r10d, ecx
        shr     r10d, 1
        movzx   eax, byte ptr [rdx]
        movzx   r9d, byte ptr [rdx+r10]
        movzx   r11d, byte ptr [rdx+rcx-1]
        mov     [r8], al
        mov     [r8+r10], r9b
        mov     [r8+rcx-1], r11b
        jmp     7f
5:      movdqu  xmm1, [rdx+rcx-16]
        lea     r9, [r8+rcx-16]
6:      movdqu  xmm0, [rdx]
        add     rdx, 16
        movdqu  [r8], xmm0
        add     r8, 16
        cmp     r8, r9
        jb      6b
        movdqu  [r9], xmm1
7:      mov     rcx, [rsi+8]
        mov     eax, 1
        cmp     rcx, 1
        je      9f
        xor     eax, eax
        test    rcx, rcx
        je      9f
        dec     rcx
        mov     [rsi+8], rcx
9:

# __copyParts: at, count, to, cell -> how many texts are left when one needs the general way, or -1 minus this number when it only needs its release
# The last text stands at the address and the others above it. Every one that
# fits is copied and loses one user. The cell gets the next free place.
        pop     r10
        pop     r8
        pop     rax
        pop     rsi
1:      test    rax, rax
        je      9f
        mov     rdx, [rsi+rax*8-8]
        mov     rcx, [rdx]
        cmp     rcx, 256
        ja      9f
        mov     r11, [rdx+16]
        lea     rdi, [rdx+24]
        test    r11, r11
        js      9f
        cmove   r11, rdi
        dec     rax
        cmp     ecx, 16
        ja      4f
        cmp     ecx, 8
        jb      2f
        mov     rdi, [r11]
        mov     r9, [r11+rcx-8]
        mov     [r8], rdi
        mov     [r8+rcx-8], r9
        jmp     6f
2:      cmp     ecx, 4
        jb      3f
        mov     edi, [r11]
        mov     r9d, [r11+rcx-4]
        mov     [r8], edi
        mov     [r8+rcx-4], r9d
        jmp     6f
3:      test    ecx, ecx
        je      6f
        movzx   r9d, byte ptr [r11]
        mov     [r8], r9b
        movzx   r9d, byte ptr [r11+rcx-1]
        mov     [r8+rcx-1], r9b
        mov     edi, ecx
        shr     edi, 1
        movzx   r9d, byte ptr [r11+rdi]
        mov     [r8+rdi], r9b
        jmp     6f
4:      movdqu  xmm1, [r11+rcx-16]
        lea     r9, [r8+rcx-16]
        mov     rdi, r8
5:      movdqu  xmm0, [r11]
        add     r11, 16
        movdqu  [rdi], xmm0
        add     rdi, 16
        cmp     rdi, r9
        jb      5b
        movdqu  [r9], xmm1
6:      add     r8, rcx
        mov     r9, [rdx+8]
        test    r9, r9
        je      1b
        cmp     r9, 1
        je      7f
        dec     r9
        mov     [rdx+8], r9
        jmp     1b
7:      not     rax
9:      mov     [r10], r8

# __mapSeek: map, key -> where the key stands, -1 when it is missing, -2 when only the general way can tell
# Neither value is counted. The place goes to 268499944, the hash of the key to
# 268499976 and the cell for a missing one to 268499768. The hash is the one of
# __hashCode, and an Int counts as its 8 bytes.
        pop     rdi
        pop     rsi
        mov     r11, ds:[268499760]
        test    r11, r11
        je      28f
        mov     rax, [rsi+56]
        cmp     qword ptr [rax], 0
        jne     28f
        mov     r8, 0xa0761d6478bd642f
        xor     r11, r8
        mov     r10, 0xe7037ed1a0b428db
        mov     rax, [rsi+32]
        mov     r8d, 8
        cmp     qword ptr [rax+16], -5
        mov     rax, rdi
        mov     rdx, rdi
        jne     5f
        mov     r8, [rdi]
        mov     r9, [rdi+16]
        lea     rax, [rdi+24]
        test    r9, r9
        js      28f
        cmove   r9, rax
        mov     rdi, r9
        mov     rcx, r8
1:      cmp     rcx, 16
        jbe     2f
        mov     rax, [r9]
        xor     rax, r10
        mov     rdx, [r9+8]
        xor     rdx, r11
        mul     rdx
        xor     rax, rdx
        mov     r11, rax
        add     r9, 16
        sub     rcx, 16
        jmp     1b
2:      xor     eax, eax
        xor     edx, edx
        cmp     ecx, 8
        jb      3f
        mov     rax, [r9]
        mov     rdx, [r9+rcx-8]
        jmp     5f
3:      cmp     ecx, 4
        jb      4f
        mov     eax, [r9]
        mov     edx, [r9+rcx-4]
        jmp     5f
4:      test    ecx, ecx
        je      5f
        movzx   eax, byte ptr [r9]
        movzx   edx, byte ptr [r9+rcx-1]
        shl     eax, 8
        or      eax, edx
        shr     ecx, 1
        movzx   edx, byte ptr [r9+rcx]
5:      xor     rax, r10
        xor     rdx, r11
        mul     rdx
        xor     rax, rdx
        xor     r10, r8
        mul     r10
        xor     rax, rdx
        shr     rax, 33
        mov     ds:[268499976], rax
        mov     rdx, rax
        mov     r9, [rsi+32]
        mov     rsi, [rsi+48]
        mov     rcx, [rsi]
        dec     rcx
        js      28f
        mov     r10, rdx
6:      and     r10, rcx
        mov     rax, [rsi+r10*8+32]
        test    rax, rax
        je      27f
        mov     r11, rax
        shr     r11, 32
        cmp     r11, rdx
        je      7f
        inc     r10
        jmp     6b
7:      mov     eax, eax
        cmp     qword ptr [r9+16], -5
        mov     r11, [r9+rax*8+24]
        je      8f
        cmp     r11, rdi
        je      26f
        jmp     28f
8:      cmp     [r11], r8
        jne     28f
        mov     rsi, [r11+16]
        lea     r11, [r11+24]
        test    rsi, rsi
        cmove   rsi, r11
        cmp     r8, 8
        jb      20f
        lea     r9, [r8-8]
        xor     r11d, r11d
9:      mov     rcx, [rsi+r11]
        cmp     rcx, [rdi+r11]
        jne     28f
        add     r11, 8
        cmp     r11, r9
        jb      9b
        mov     rcx, [rsi+r9]
        cmp     rcx, [rdi+r9]
        jne     28f
        jmp     26f
20:     cmp     r8d, 4
        jb      21f
        mov     ecx, [rsi]
        cmp     ecx, [rdi]
        jne     28f
        mov     ecx, [rsi+r8-4]
        cmp     ecx, [rdi+r8-4]
        jne     28f
        jmp     26f
21:     test    r8d, r8d
        je      26f
        movzx   ecx, byte ptr [rsi]
        cmp     cl, [rdi]
        jne     28f
        movzx   ecx, byte ptr [rsi+r8-1]
        cmp     cl, [rdi+r8-1]
        jne     28f
        shr     r8d, 1
        movzx   ecx, byte ptr [rsi+r8]
        cmp     cl, [rdi+r8]
        jne     28f
26:     dec     rax
        mov     ds:[268499944], rax
        jmp     29f
27:     mov     ds:[268499768], r10
        mov     rax, -1
        jmp     29f
28:     mov     rax, -2
29:

# __askClock: code, clock, to -> 0 or an error
# Calls the function that the kernel maps into every process. It follows the
# C convention, which keeps RBX and wants a stack position divisible by 16.
        pop     rsi
        pop     rdi
        pop     rax
        push    rbx
        mov     rbx, rsp
        and     rsp, -16
        call    rax
        mov     rsp, rbx
        pop     rbx
        cdqe

# __callWindows: function, arguments, count -> what the function gives back
# Calls a function of Windows. Its first four arguments travel in RCX, RDX, R8 and R9 with room
# for them on the stack, and the others lie above that room. It may change XMM6 to XMM15 here,
# because the way of a system call keeps them, see src/windows.duo.
        pop     rcx
        pop     rsi
        pop     rax
        push    rbx
        mov     rbx, rsp
        lea     rdx, [rcx*8+32]
        sub     rsp, rdx
        and     rsp, -16
        mov     rdi, rsp
        rep     movsq
        mov     rcx, [rsp]
        mov     rdx, [rsp+8]
        mov     r8, [rsp+16]
        mov     r9, [rsp+24]
        call    rax
        mov     rsp, rbx
        pop     rbx

# __windowProc: cell -> the cell, which gets the address of the function that Windows calls with a message
# See core/screen.duo for the words that it uses. It keeps what a function of Windows has to keep, and
# leaves the stack like __switchStack. When the program has answered, it comes back here.
        pop     rcx
        .byte   0xe9
        .long   2f - 1f
1:      mov     rax, [267390016]
        cmp     qword ptr [267389952], 0
        je      4f
        push    rbx
        push    rbp
        push    rdi
        push    rsi
        push    r12
        push    r13
        push    r14
        push    r15
        sub     rsp, 168
        movdqu  [rsp], xmm6
        movdqu  [rsp+16], xmm7
        movdqu  [rsp+32], xmm8
        movdqu  [rsp+48], xmm9
        movdqu  [rsp+64], xmm10
        movdqu  [rsp+80], xmm11
        movdqu  [rsp+96], xmm12
        movdqu  [rsp+112], xmm13
        movdqu  [rsp+128], xmm14
        movdqu  [rsp+144], xmm15
        mov     [267389976], rcx
        mov     [267389984], rdx
        mov     [267389992], r8
        mov     [267390000], r9
        mov     qword ptr [267389952], 0
        mov     qword ptr [267390024], 1
        push    [267390000]
        push    [267389992]
        push    [267389984]
        push    [267389976]
        .byte   0x36                    # LEA of a place to which others jump, see arm64.duo
        lea     rax, [rip+3f]
        push    rax
        mov     [267389968], rsp
        mov     rsp, [267389960]
        pop     rax
        jmp     rax
3:      pop     rcx
        pop     rdx
        pop     r8
        pop     r9
        movdqu  xmm6, [rsp]
        movdqu  xmm7, [rsp+16]
        movdqu  xmm8, [rsp+32]
        movdqu  xmm9, [rsp+48]
        movdqu  xmm10, [rsp+64]
        movdqu  xmm11, [rsp+80]
        movdqu  xmm12, [rsp+96]
        movdqu  xmm13, [rsp+112]
        movdqu  xmm14, [rsp+128]
        movdqu  xmm15, [rsp+144]
        add     rsp, 168
        pop     r15
        pop     r14
        pop     r13
        pop     r12
        pop     rsi
        pop     rdi
        pop     rbp
        pop     rbx
        mov     rax, [267390016]
        cmp     qword ptr [267390032], 0
        jne     4f
        mov     rax, [267390008]
        pop     rcx
        jmp     rcx
4:      jmp     rax
2:      .byte   0x3e                    # LEA of a place that the system calls, see arm64.duo
        lea     rax, [rip+1b]
        mov     [rcx], rax
        mov     rax, rcx

# __guardCode: cell -> the cell, which gets the address of a handler for the signal SIGBUS
# The system sends it when a page of a mapped file cannot be read. When the page lies in the
# guarded part, from the address at 268501984 on with the length at 268501992, the handler
# puts zeros in its place, writes 1 to 268502000 and goes on. Otherwise it says what has
# happened, the signal gets its usual meaning and comes again. The handler stands in the
# code like a text.
        pop     rcx
        .byte   0xe9
        .long   2f - 1f
1:      mov     rdi, [rsi+16]
        and     rdi, -4096
        mov     rax, rdi
        sub     rax, [268501984]
        cmp     rax, [268501992]
        jae     3f
        mov     esi, 4096
        mov     edx, 1
        mov     r10d, 50
        mov     r8, -1
        xor     r9d, r9d
        mov     eax, 9
        syscall
        cmp     rax, rdi
        jne     3f
        mov     qword ptr [268502000], 1
        jmp     4f
3:      mov     eax, 1
        mov     edi, 2
        lea     rsi, [rip+5f]
        mov     edx, 6f - 5f
        syscall
        xor     eax, eax
        push    rax
        push    rax
        push    rax
        push    rax
        mov     edi, 7
        mov     rsi, rsp
        xor     edx, edx
        mov     r10d, 8
        mov     eax, 13
        syscall
        add     rsp, 32
4:      pop     rax
        mov     eax, 15
        syscall
        .byte   0x0f, 0x0b              # it never comes back
5:      .ascii  "duoryn: a page of shared memory could not be used: the memory or the disk of the machine is full, or the file is shorter now\n"
6:
2:      .byte   0x3e                    # LEA of a place that the system calls, see arm64.duo
        lea     rax, [rip+1b]
        mov     [rcx], rax
        mov     rax, rcx

# __switchStack: place, stack
# Leaves this stack and goes on with another one that was left in the same way. The place
# keeps where. It comes back behind this routine when somebody goes on with this stack. By then the
# others have used all registers, and the last lines say so to whoever reads what this changes.
        pop     rdx
        pop     rcx
        push    rbx
        push    rbp
        push    r12
        push    r13
        push    r14
        push    r15
        .byte   0x36                    # LEA of a place to which others jump, see arm64.duo
        lea     rax, [rip+1f]
        push    rax
        mov     [rcx], rsp
        mov     rsp, rdx
        pop     rax
        jmp     rax
1:      pop     r15
        pop     r14
        pop     r13
        pop     r12
        pop     rbp
        pop     rbx
        xor     esi, esi
        xor     edi, edi
        xor     r8d, r8d
        xor     r9d, r9d
        xor     r10d, r10d
        xor     r11d, r11d

# __splitStack: place, top -> 1 on the new stack, and 0 when somebody goes on with the old one
# The same with an empty stack below this top. The function goes on there with all its registers.
        pop     rdx
        pop     rcx
        mov     rsi, rsp
        push    rbx
        push    rbp
        push    r12
        push    r13
        push    r14
        push    r15
        .byte   0x36                    # LEA of a place to which others jump, see arm64.duo
        lea     rax, [rip+1f]
        push    rax
        mov     [rcx], rsp
        and     rdx, -16
        and     esi, 15
        lea     rsp, [rdx+rsi-16]
        mov     eax, 1
        jmp     2f
1:      pop     r15
        pop     r14
        pop     r13
        pop     r12
        pop     rbp
        pop     rbx
        xor     esi, esi
        xor     edi, edi
        xor     r8d, r8d
        xor     r9d, r9d
        xor     r10d, r10d
        xor     r11d, r11d
        xor     eax, eax
2:
