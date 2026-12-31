# Sources of the machine code in src/ciphers.duo. scripts/ciphers.py assembles
# this file and writes the bytes, or checks them with --check.
#
# Every routine takes its arguments from the stack, the last one on top, and
# leaves a result in RAX. RBX, RBP and R12-R15 belong to the caller.
# Nothing here branches on a secret or uses one as an address.
.intel_syntax noprefix
.text

# PRIMITIVE __cpuid 11 0
# Processor features. __cpuid(leaf, out) stores EAX, EBX, ECX and EDX.
    pop rdi
    pop rax
    mov rsi, rbx
    xor ecx, ecx
    cpuid
    mov [rdi], eax
    mov [rdi + 4], ebx
    mov [rdi + 8], ecx
    mov [rdi + 12], edx
    mov rbx, rsi
# END

# PRIMITIVE __shaNew 111 0
# SHA-256 with the SHA instructions. __shaNew(state, data, blocks), the state
# is eight 32-bit words. Four rounds per step, message words in XMM3-XMM6.
    pop rdx
    pop rsi
    pop rdi
    test rdx, rdx
    jz 9f
    jmp 1f
    .balign 4
2:  .long 0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5
    .long 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174
    .long 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da
    .long 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967
    .long 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85
    .long 0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070
    .long 0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3
    .long 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2
3:  .long 0x00010203, 0x04050607, 0x08090a0b, 0x0c0d0e0f
1:  lea rcx, [rip + 2b]
    movdqu xmm8, [rip + 3b]
    movdqu xmm1, [rdi]
    movdqu xmm2, [rdi + 16]
    pshufd xmm1, xmm1, 0xb1
    pshufd xmm2, xmm2, 0x1b
    movdqa xmm7, xmm1
    palignr xmm1, xmm2, 8
    pblendw xmm2, xmm7, 0xf0
4:  movdqa xmm9, xmm1
    movdqa xmm10, xmm2
    movdqu xmm3, [rsi]
    movdqu xmm4, [rsi + 16]
    movdqu xmm5, [rsi + 32]
    movdqu xmm6, [rsi + 48]
    pshufb xmm3, xmm8
    pshufb xmm4, xmm8
    pshufb xmm5, xmm8
    pshufb xmm6, xmm8
    xor eax, eax
5:  movdqu xmm0, [rcx + rax]
    paddd xmm0, xmm3
    sha256rnds2 xmm2, xmm1
    pshufd xmm0, xmm0, 0x0e
    sha256rnds2 xmm1, xmm2
    # The words of the next sixteen rounds, four at a time.
    sha256msg1 xmm3, xmm4
    movdqa xmm7, xmm6
    palignr xmm7, xmm5, 4
    paddd xmm3, xmm7
    sha256msg2 xmm3, xmm6
    movdqa xmm7, xmm3
    movdqa xmm3, xmm4
    movdqa xmm4, xmm5
    movdqa xmm5, xmm6
    movdqa xmm6, xmm7
    add eax, 16
    cmp eax, 256
    jne 5b
    paddd xmm1, xmm9
    paddd xmm2, xmm10
    add rsi, 64
    dec rdx
    jnz 4b
    pshufd xmm1, xmm1, 0x1b
    pshufd xmm2, xmm2, 0xb1
    movdqa xmm7, xmm1
    pblendw xmm1, xmm2, 0xf0
    palignr xmm2, xmm7, 8
    movdqu [rdi], xmm1
    movdqu [rdi + 16], xmm2
9:
# END

# PRIMITIVE __shaOld 111 0
# SHA-256 with plain instructions, for other processors.
    pop rdx
    pop rsi
    pop rdi
    test rdx, rdx
    jz 9f
    push rbx
    push rbp
    push r12
    push r13
    push r14
    push r15
    sub rsp, 288
    mov [rsp + 256], rdi
    mov [rsp + 264], rsi
    mov [rsp + 272], rdx
    jmp 1f
    .balign 4
2:  .long 0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1, 0x923f82a4, 0xab1c5ed5
    .long 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3, 0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174
    .long 0xe49b69c1, 0xefbe4786, 0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da
    .long 0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147, 0x06ca6351, 0x14292967
    .long 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13, 0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85
    .long 0xa2bfe8a1, 0xa81a664b, 0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070
    .long 0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a, 0x5b9cca4f, 0x682e6ff3
    .long 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208, 0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2
1:  mov rsi, [rsp + 264]
    xor ecx, ecx
3:  mov eax, [rsi + rcx]
    bswap eax
    mov [rsp + rcx], eax
    add ecx, 4
    cmp ecx, 64
    jne 3b
4:  mov eax, [rsp + rcx - 60]
    mov ebx, eax
    mov edx, eax
    ror eax, 7
    ror ebx, 18
    shr edx, 3
    xor eax, ebx
    xor eax, edx
    mov ebx, [rsp + rcx - 8]
    mov edx, ebx
    mov ebp, ebx
    ror ebx, 17
    ror edx, 19
    shr ebp, 10
    xor ebx, edx
    xor ebx, ebp
    add eax, ebx
    add eax, [rsp + rcx - 64]
    add eax, [rsp + rcx - 28]
    mov [rsp + rcx], eax
    add ecx, 4
    cmp ecx, 256
    jne 4b
    mov rdi, [rsp + 256]
    mov r8d, [rdi]
    mov r9d, [rdi + 4]
    mov r10d, [rdi + 8]
    mov r11d, [rdi + 12]
    mov r12d, [rdi + 16]
    mov r13d, [rdi + 20]
    mov r14d, [rdi + 24]
    mov r15d, [rdi + 28]
    lea rsi, [rip + 2b]
    xor ecx, ecx
5:  add r15d, [rsi + rcx]
    add r15d, [rsp + rcx]
    mov eax, r12d
    mov ebx, r12d
    mov edx, r12d
    ror eax, 6
    ror ebx, 11
    ror edx, 25
    xor eax, ebx
    xor eax, edx
    add r15d, eax
    mov ebx, r13d
    xor ebx, r14d
    and ebx, r12d
    xor ebx, r14d
    add r15d, ebx
    mov eax, r8d
    mov ebx, r8d
    mov edx, r8d
    ror eax, 2
    ror ebx, 13
    ror edx, 22
    xor eax, ebx
    xor eax, edx
    mov ebx, r8d
    mov edx, r8d
    and ebx, r9d
    or edx, r9d
    and edx, r10d
    or ebx, edx
    add eax, ebx
    add eax, r15d
    add r15d, r11d
    # Shift the letters by one place.
    mov ebx, r15d
    mov r15d, r14d
    mov r14d, r13d
    mov r13d, r12d
    mov r12d, ebx
    mov r11d, r10d
    mov r10d, r9d
    mov r9d, r8d
    mov r8d, eax
    add ecx, 4
    cmp ecx, 256
    jne 5b
    add [rdi], r8d
    add [rdi + 4], r9d
    add [rdi + 8], r10d
    add [rdi + 12], r11d
    add [rdi + 16], r12d
    add [rdi + 20], r13d
    add [rdi + 24], r14d
    add [rdi + 28], r15d
    add qword ptr [rsp + 264], 64
    dec qword ptr [rsp + 272]
    jnz 1b
    add rsp, 288
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbp
    pop rbx
9:
# END

# PRIMITIVE __shaLong 111 0
# SHA-512 and SHA-384. The state is eight 64-bit words, a block 128 bytes.
    pop rdx
    pop rsi
    pop rdi
    test rdx, rdx
    jz 9f
    push rbx
    push rbp
    push r12
    push r13
    push r14
    push r15
    sub rsp, 672
    mov [rsp + 640], rdi
    mov [rsp + 648], rsi
    mov [rsp + 656], rdx
    jmp 1f
    .balign 8
2:  .quad 0x428a2f98d728ae22, 0x7137449123ef65cd, 0xb5c0fbcfec4d3b2f, 0xe9b5dba58189dbbc, 0x3956c25bf348b538, 0x59f111f1b605d019, 0x923f82a4af194f9b, 0xab1c5ed5da6d8118
    .quad 0xd807aa98a3030242, 0x12835b0145706fbe, 0x243185be4ee4b28c, 0x550c7dc3d5ffb4e2, 0x72be5d74f27b896f, 0x80deb1fe3b1696b1, 0x9bdc06a725c71235, 0xc19bf174cf692694
    .quad 0xe49b69c19ef14ad2, 0xefbe4786384f25e3, 0x0fc19dc68b8cd5b5, 0x240ca1cc77ac9c65, 0x2de92c6f592b0275, 0x4a7484aa6ea6e483, 0x5cb0a9dcbd41fbd4, 0x76f988da831153b5
    .quad 0x983e5152ee66dfab, 0xa831c66d2db43210, 0xb00327c898fb213f, 0xbf597fc7beef0ee4, 0xc6e00bf33da88fc2, 0xd5a79147930aa725, 0x06ca6351e003826f, 0x142929670a0e6e70
    .quad 0x27b70a8546d22ffc, 0x2e1b21385c26c926, 0x4d2c6dfc5ac42aed, 0x53380d139d95b3df, 0x650a73548baf63de, 0x766a0abb3c77b2a8, 0x81c2c92e47edaee6, 0x92722c851482353b
    .quad 0xa2bfe8a14cf10364, 0xa81a664bbc423001, 0xc24b8b70d0f89791, 0xc76c51a30654be30, 0xd192e819d6ef5218, 0xd69906245565a910, 0xf40e35855771202a, 0x106aa07032bbd1b8
    .quad 0x19a4c116b8d2d0c8, 0x1e376c085141ab53, 0x2748774cdf8eeb99, 0x34b0bcb5e19b48a8, 0x391c0cb3c5c95a63, 0x4ed8aa4ae3418acb, 0x5b9cca4f7763e373, 0x682e6ff3d6b2b8a3
    .quad 0x748f82ee5defb2fc, 0x78a5636f43172f60, 0x84c87814a1f0ab72, 0x8cc702081a6439ec, 0x90befffa23631e28, 0xa4506cebde82bde9, 0xbef9a3f7b2c67915, 0xc67178f2e372532b
    .quad 0xca273eceea26619c, 0xd186b8c721c0c207, 0xeada7dd6cde0eb1e, 0xf57d4f7fee6ed178, 0x06f067aa72176fba, 0x0a637dc5a2c898a6, 0x113f9804bef90dae, 0x1b710b35131c471b
    .quad 0x28db77f523047d84, 0x32caab7b40c72493, 0x3c9ebe0a15c9bebc, 0x431d67c49c100d4c, 0x4cc5d4becb3e42b6, 0x597f299cfc657e2a, 0x5fcb6fab3ad6faec, 0x6c44198c4a475817
1:  mov rsi, [rsp + 648]
    xor ecx, ecx
3:  mov rax, [rsi + rcx]
    bswap rax
    mov [rsp + rcx], rax
    add ecx, 8
    cmp ecx, 128
    jne 3b
4:  mov rax, [rsp + rcx - 120]
    mov rbx, rax
    mov rdx, rax
    ror rax, 1
    ror rbx, 8
    shr rdx, 7
    xor rax, rbx
    xor rax, rdx
    mov rbx, [rsp + rcx - 16]
    mov rdx, rbx
    mov rbp, rbx
    ror rbx, 19
    ror rdx, 61
    shr rbp, 6
    xor rbx, rdx
    xor rbx, rbp
    add rax, rbx
    add rax, [rsp + rcx - 128]
    add rax, [rsp + rcx - 56]
    mov [rsp + rcx], rax
    add ecx, 8
    cmp ecx, 640
    jne 4b
    mov rdi, [rsp + 640]
    mov r8, [rdi]
    mov r9, [rdi + 8]
    mov r10, [rdi + 16]
    mov r11, [rdi + 24]
    mov r12, [rdi + 32]
    mov r13, [rdi + 40]
    mov r14, [rdi + 48]
    mov r15, [rdi + 56]
    lea rsi, [rip + 2b]
    xor ecx, ecx
5:  add r15, [rsi + rcx]
    add r15, [rsp + rcx]
    mov rax, r12
    mov rbx, r12
    mov rdx, r12
    ror rax, 14
    ror rbx, 18
    ror rdx, 41
    xor rax, rbx
    xor rax, rdx
    add r15, rax
    mov rbx, r13
    xor rbx, r14
    and rbx, r12
    xor rbx, r14
    add r15, rbx
    mov rax, r8
    mov rbx, r8
    mov rdx, r8
    ror rax, 28
    ror rbx, 34
    ror rdx, 39
    xor rax, rbx
    xor rax, rdx
    mov rbx, r8
    mov rdx, r8
    and rbx, r9
    or rdx, r9
    and rdx, r10
    or rbx, rdx
    add rax, rbx
    add rax, r15
    add r15, r11
    mov rbx, r15
    mov r15, r14
    mov r14, r13
    mov r13, r12
    mov r12, rbx
    mov r11, r10
    mov r10, r9
    mov r9, r8
    mov r8, rax
    add ecx, 8
    cmp ecx, 640
    jne 5b
    add [rdi], r8
    add [rdi + 8], r9
    add [rdi + 16], r10
    add [rdi + 24], r11
    add [rdi + 32], r12
    add [rdi + 40], r13
    add [rdi + 48], r14
    add [rdi + 56], r15
    add qword ptr [rsp + 648], 128
    dec qword ptr [rsp + 656]
    jnz 1b
    add rsp, 672
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbp
    pop rbx
9:
# END

# PRIMITIVE __shaStart 11 0
# The first state of SHA-256, SHA-384 or SHA-512. __shaStart(bits, state)
    pop rdi
    pop rdx
    jmp 1f
2:  .long 0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c, 0x1f83d9ab, 0x5be0cd19
3:  .quad 0xcbbb9d5dc1059ed8, 0x629a292a367cd507, 0x9159015a3070dd17, 0x152fecd8f70e5939, 0x67332667ffc00b31, 0x8eb44a8768581511, 0xdb0c2e0d64f98fa7, 0x47b5481dbefa4fa4
4:  .quad 0x6a09e667f3bcc908, 0xbb67ae8584caa73b, 0x3c6ef372fe94f82b, 0xa54ff53a5f1d36f1, 0x510e527fade682d1, 0x9b05688c2b3e6c1f, 0x1f83d9abfb41bd6b, 0x5be0cd19137e2179
1:  lea rsi, [rip + 2b]
    mov ecx, 32
    cmp edx, 256
    je 5f
    lea rsi, [rip + 3b]
    mov ecx, 64
    cmp edx, 384
    je 5f
    lea rsi, [rip + 4b]
5:  rep movsb
# END

# PRIMITIVE __shaWords 1111 0
# __shaWords(from, to, words, size) copies words of 4 or 8 bytes and turns
# their bytes around.
    pop rdx
    pop rcx
    pop rdi
    pop rsi
    cmp edx, 8
    je 2f
1:  mov eax, [rsi]
    bswap eax
    mov [rdi], eax
    add rsi, 4
    add rdi, 4
    dec rcx
    jnz 1b
    jmp 9f
2:  mov rax, [rsi]
    bswap rax
    mov [rdi], rax
    add rsi, 8
    add rdi, 8
    dec rcx
    jnz 2b
9:
# END

# PRIMITIVE __aesKeys 111 1
# AES key schedule. __aesKeys(key, size, out) takes 16 or 32 bytes and returns
# the number of rounds. The round keys follow each other in memory.
    pop rdi
    pop rcx
    pop rsi
    movdqu xmm0, [rsi]
    movdqu [rdi], xmm0
    cmp rcx, 32
    je 1f
    .irp c, 0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40, 0x80, 0x1b, 0x36
    aeskeygenassist xmm1, xmm0, \c
    pshufd xmm1, xmm1, 0xff
    movdqa xmm2, xmm0
    pslldq xmm2, 4
    pxor xmm0, xmm2
    pslldq xmm2, 4
    pxor xmm0, xmm2
    pslldq xmm2, 4
    pxor xmm0, xmm2
    pxor xmm0, xmm1
    add rdi, 16
    movdqu [rdi], xmm0
    .endr
    mov eax, 10
    jmp 9f
1:  movdqu xmm8, [rsi + 16]
    movdqu [rdi + 16], xmm8
    add rdi, 16
    .irp c, 0x01, 0x02, 0x04, 0x08, 0x10, 0x20, 0x40
    aeskeygenassist xmm1, xmm8, \c
    pshufd xmm1, xmm1, 0xff
    movdqa xmm2, xmm0
    pslldq xmm2, 4
    pxor xmm0, xmm2
    pslldq xmm2, 4
    pxor xmm0, xmm2
    pslldq xmm2, 4
    pxor xmm0, xmm2
    pxor xmm0, xmm1
    add rdi, 16
    movdqu [rdi], xmm0
    .if \c != 0x40
    aeskeygenassist xmm1, xmm0, 0
    pshufd xmm1, xmm1, 0xaa
    movdqa xmm2, xmm8
    pslldq xmm2, 4
    pxor xmm8, xmm2
    pslldq xmm2, 4
    pxor xmm8, xmm2
    pslldq xmm2, 4
    pxor xmm8, xmm2
    pxor xmm8, xmm1
    add rdi, 16
    movdqu [rdi], xmm8
    .endif
    .endr
    mov eax, 14
9:
# END

# PRIMITIVE __aesCounter 111111 0
# AES in counter mode. __aesCounter(keys, rounds, counter, from, to, n) mixes n
# bytes with the key stream. The counter block ends with a big-endian number
# of 32 bits and moves on. The output may lie before the input.
    pop rdx
    pop rdi
    pop rsi
    pop r8
    pop rcx
    pop r9
    shl ecx, 4
    movdqu xmm9, [r8]
    mov eax, [r8 + 12]
    bswap eax
    cmp rdx, 128
    jb 3f
1:  .irp i, 0, 1, 2, 3, 4, 5, 6, 7
    lea r10d, [rax + \i]
    bswap r10d
    movdqa xmm\i, xmm9
    pinsrd xmm\i, r10d, 3
    .endr
    add eax, 8
    movdqu xmm8, [r9]
    .irp i, 0, 1, 2, 3, 4, 5, 6, 7
    pxor xmm\i, xmm8
    .endr
    mov r11d, 16
2:  movdqu xmm8, [r9 + r11]
    .irp i, 0, 1, 2, 3, 4, 5, 6, 7
    aesenc xmm\i, xmm8
    .endr
    add r11d, 16
    cmp r11d, ecx
    jne 2b
    movdqu xmm8, [r9 + r11]
    .irp i, 0, 1, 2, 3, 4, 5, 6, 7
    aesenclast xmm\i, xmm8
    .endr
    .irp i, 0, 1, 2, 3, 4, 5, 6, 7
    movdqu xmm8, [rsi + 16 * \i]
    pxor xmm\i, xmm8
    .endr
    .irp i, 0, 1, 2, 3, 4, 5, 6, 7
    movdqu [rdi + 16 * \i], xmm\i
    .endr
    add rsi, 128
    add rdi, 128
    sub rdx, 128
    cmp rdx, 128
    jae 1b
3:  test rdx, rdx
    jz 8f
4:  mov r10d, eax
    bswap r10d
    movdqa xmm0, xmm9
    pinsrd xmm0, r10d, 3
    inc eax
    movdqu xmm8, [r9]
    pxor xmm0, xmm8
    mov r11d, 16
5:  movdqu xmm8, [r9 + r11]
    aesenc xmm0, xmm8
    add r11d, 16
    cmp r11d, ecx
    jne 5b
    movdqu xmm8, [r9 + r11]
    aesenclast xmm0, xmm8
    cmp rdx, 16
    jb 6f
    movdqu xmm8, [rsi]
    pxor xmm0, xmm8
    movdqu [rdi], xmm0
    add rsi, 16
    add rdi, 16
    sub rdx, 16
    jnz 4b
    jmp 8f
6:  movq r10, xmm0
    psrldq xmm0, 8
    mov r11d, 8
7:  movzx ecx, byte ptr [rsi]
    xor cl, r10b
    mov [rdi], cl
    inc rsi
    inc rdi
    shr r10, 8
    dec r11d
    jnz 10f
    movq r10, xmm0
10: dec rdx
    jnz 7b
8:  bswap eax
    mov [r8 + 12], eax
# END

# PRIMITIVE __ghashKey 11 0
# Prepare a hash key. __ghashKey(h, table) stores the products of h with x and
# with its own first eight powers, each as 16 bytes.
    pop rdi
    pop rsi
    movdqu xmm0, [rsi]
    jmp 1f
2:  .byte 15, 14, 13, 12, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0
3:  .quad 1, 0xc200000000000000
4:  .quad 1, 0xc200000000000001
1:  movdqu xmm8, [rip + 2b]
    pshufb xmm0, xmm8
    movdqu xmm7, [rip + 3b]
    movdqu xmm6, [rip + 4b]
    pshufd xmm1, xmm0, 0xd3
    psrad xmm1, 31
    paddq xmm0, xmm0
    pand xmm1, xmm6
    pxor xmm0, xmm1
    movdqu [rdi], xmm0
    movdqa xmm5, xmm0
    mov ecx, 7
5:  # xmm5 = xmm5 * xmm0
    movdqa xmm1, xmm5
    pclmulqdq xmm1, xmm0, 0x00
    movdqa xmm2, xmm5
    pclmulqdq xmm2, xmm0, 0x01
    movdqa xmm3, xmm5
    pclmulqdq xmm3, xmm0, 0x10
    pxor xmm2, xmm3
    pclmulqdq xmm5, xmm0, 0x11
    movdqa xmm3, xmm7
    pclmulqdq xmm3, xmm1, 0x01
    pshufd xmm1, xmm1, 0x4e
    pxor xmm2, xmm1
    pxor xmm2, xmm3
    movdqa xmm3, xmm7
    pclmulqdq xmm3, xmm2, 0x01
    pshufd xmm2, xmm2, 0x4e
    pxor xmm5, xmm2
    pxor xmm5, xmm3
    add rdi, 16
    movdqu [rdi], xmm5
    dec ecx
    jnz 5b
# END

# PRIMITIVE __ghash 1111 0
# GHASH. __ghash(table, sum, data, n) adds n bytes, with zeros up to a whole
# block. Eight blocks share one reduction.
    pop rdx
    pop rsi
    pop rdi
    pop rcx
    jmp 1f
2:  .byte 15, 14, 13, 12, 11, 10, 9, 8, 7, 6, 5, 4, 3, 2, 1, 0
3:  .quad 1, 0xc200000000000000
1:  movdqu xmm8, [rip + 2b]
    movdqu xmm7, [rip + 3b]
    movdqu xmm0, [rdi]
    pshufb xmm0, xmm8
4:  mov r8d, 128
    cmp rdx, 128
    jae 5f
    test rdx, rdx
    jz 9f
    mov r8d, 16
    cmp rdx, 16
    jae 5f
    # The last bytes, padded on the stack.
    pxor xmm1, xmm1
    sub rsp, 16
    movdqu [rsp], xmm1
    xor r9d, r9d
6:  mov al, [rsi + r9]
    mov [rsp + r9], al
    inc r9
    cmp r9, rdx
    jne 6b
    movdqu xmm6, [rsp]
    add rsp, 16
    mov edx, 16
    pshufb xmm6, xmm8
    jmp 7f
5:  movdqu xmm6, [rsi]
    pshufb xmm6, xmm8
7:  pxor xmm6, xmm0
    pxor xmm1, xmm1
    pxor xmm2, xmm2
    pxor xmm3, xmm3
    mov r9d, r8d
    xor r10d, r10d
8:  movdqu xmm5, [rcx + r9 - 16]
    movdqa xmm4, xmm6
    pclmulqdq xmm4, xmm5, 0x00
    pxor xmm1, xmm4
    movdqa xmm4, xmm6
    pclmulqdq xmm4, xmm5, 0x01
    pxor xmm2, xmm4
    movdqa xmm4, xmm6
    pclmulqdq xmm4, xmm5, 0x10
    pxor xmm2, xmm4
    pclmulqdq xmm6, xmm5, 0x11
    pxor xmm3, xmm6
    add r10d, 16
    sub r9d, 16
    jz 10f
    movdqu xmm6, [rsi + r10]
    pshufb xmm6, xmm8
    jmp 8b
10: movdqa xmm4, xmm7
    pclmulqdq xmm4, xmm1, 0x01
    pshufd xmm1, xmm1, 0x4e
    pxor xmm2, xmm1
    pxor xmm2, xmm4
    movdqa xmm4, xmm7
    pclmulqdq xmm4, xmm2, 0x01
    pshufd xmm2, xmm2, 0x4e
    pxor xmm3, xmm2
    pxor xmm3, xmm4
    movdqa xmm0, xmm3
    add rsi, r8
    sub rdx, r8
    jmp 4b
9:  pshufb xmm0, xmm8
    movdqu [rdi], xmm0
# END

# PRIMITIVE __chacha 1111 0
# ChaCha20. __chacha(state, from, to, n) mixes n bytes with the key stream. The
# state is 16 words of 32 bits, and its counter in word 12 moves on.
    pop rdx
    pop rdi
    pop rsi
    pop r8
    test rdx, rdx
    jz 9f
    movdqu xmm8, [r8]
    movdqu xmm9, [r8 + 16]
    movdqu xmm10, [r8 + 32]
    movdqu xmm11, [r8 + 48]
    mov eax, 1
    movd xmm12, eax
1:  movdqa xmm0, xmm8
    movdqa xmm1, xmm9
    movdqa xmm2, xmm10
    movdqa xmm3, xmm11
    mov ecx, 20
2:  paddd xmm0, xmm1
    pxor xmm3, xmm0
    pshuflw xmm3, xmm3, 0xb1
    pshufhw xmm3, xmm3, 0xb1
    paddd xmm2, xmm3
    pxor xmm1, xmm2
    movdqa xmm4, xmm1
    pslld xmm1, 12
    psrld xmm4, 20
    por xmm1, xmm4
    paddd xmm0, xmm1
    pxor xmm3, xmm0
    movdqa xmm4, xmm3
    pslld xmm3, 8
    psrld xmm4, 24
    por xmm3, xmm4
    paddd xmm2, xmm3
    pxor xmm1, xmm2
    movdqa xmm4, xmm1
    pslld xmm1, 7
    psrld xmm4, 25
    por xmm1, xmm4
    # Turn the rows, so that columns and diagonals take turns.
    dec ecx
    test ecx, 1
    jz 3f
    pshufd xmm1, xmm1, 0x39
    pshufd xmm2, xmm2, 0x4e
    pshufd xmm3, xmm3, 0x93
    jmp 2b
3:  pshufd xmm1, xmm1, 0x93
    pshufd xmm2, xmm2, 0x4e
    pshufd xmm3, xmm3, 0x39
    test ecx, ecx
    jnz 2b
    paddd xmm0, xmm8
    paddd xmm1, xmm9
    paddd xmm2, xmm10
    paddd xmm3, xmm11
    paddd xmm11, xmm12
    cmp rdx, 64
    jb 4f
    movdqu xmm4, [rsi]
    movdqu xmm5, [rsi + 16]
    movdqu xmm6, [rsi + 32]
    movdqu xmm7, [rsi + 48]
    pxor xmm0, xmm4
    pxor xmm1, xmm5
    pxor xmm2, xmm6
    pxor xmm3, xmm7
    movdqu [rdi], xmm0
    movdqu [rdi + 16], xmm1
    movdqu [rdi + 32], xmm2
    movdqu [rdi + 48], xmm3
    add rsi, 64
    add rdi, 64
    sub rdx, 64
    jnz 1b
    jmp 8f
4:  sub rsp, 64
    movdqu [rsp], xmm0
    movdqu [rsp + 16], xmm1
    movdqu [rsp + 32], xmm2
    movdqu [rsp + 48], xmm3
    xor ecx, ecx
5:  mov al, [rsi + rcx]
    xor al, [rsp + rcx]
    mov [rdi + rcx], al
    inc rcx
    cmp rcx, rdx
    jne 5b
    pxor xmm0, xmm0
    movdqu [rsp], xmm0
    movdqu [rsp + 16], xmm0
    movdqu [rsp + 32], xmm0
    movdqu [rsp + 48], xmm0
    add rsp, 64
8:  movdqu [r8 + 48], xmm11
9:
# END

# PRIMITIVE __poly 111 0
# Poly1305 over whole blocks. __poly(state, data, n) with the state h in three
# words, r in two and s in two. Numbers below 2^130, folded with 2^130 = 5.
    pop rdx
    pop rsi
    pop rdi
    push rbx
    push rbp
    push r12
    push r13
    push r14
    push r15
    mov r15, rdx
    mov r14, [rdi]
    mov rbx, [rdi + 8]
    mov rbp, [rdi + 16]
    mov r11, [rdi + 24]
    mov r12, [rdi + 32]
    mov r13, r12
    shr r13, 2
    add r13, r12
1:  sub r15, 16
    jb 2f
    add r14, [rsi]
    adc rbx, [rsi + 8]
    adc rbp, 1
    lea rsi, [rsi + 16]
    # h times r. R13 is r1 * 5 / 4.
    mov rax, r12
    mul r14
    mov r9, rax
    mov r10, rdx
    mov rax, r11
    mul r14
    mov r14, rax
    mov r8, rdx
    mov rax, r11
    mul rbx
    add r9, rax
    adc r10, rdx
    mov rax, r13
    mul rbx
    mov rbx, rbp
    add r14, rax
    adc r8, rdx
    imul rbx, r13
    add r9, rbx
    mov rbx, r8
    adc r10, 0
    imul rbp, r11
    add rbx, r9
    mov rax, -4
    adc r10, rbp
    and rax, r10
    mov rbp, r10
    shr r10, 2
    and rbp, 3
    add rax, r10
    add r14, rax
    adc rbx, 0
    adc rbp, 0
    jmp 1b
2:  mov [rdi], r14
    mov [rdi + 8], rbx
    mov [rdi + 16], rbp
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbp
    pop rbx
# END

# PRIMITIVE __polyEnd 11 0
# The tag of Poly1305. __polyEnd(state, out) reduces h and adds s.
    pop rsi
    pop rdi
    mov r8, [rdi]
    mov r9, [rdi + 8]
    mov r10, [rdi + 16]
    mov rax, r8
    mov rdx, r9
    add rax, 5
    adc rdx, 0
    adc r10, 0
    shr r10, 2
    neg r10
    # All ones when h + 5 reaches 2^130.
    xor rax, r8
    xor rdx, r9
    and rax, r10
    and rdx, r10
    xor rax, r8
    xor rdx, r9
    add rax, [rdi + 40]
    adc rdx, [rdi + 48]
    mov [rsi], rax
    mov [rsi + 8], rdx
# END

# One word of a product: add the row of a factor to T0-Tn+1, then clear T0 with
# a multiple of the modulus. T0 is the highest word of the next row.
.macro ROW n, i, t0, t1, t2, t3, t4, t5, t6, t7
    mov rdx, [rsi + 8 * \i]
    PART \n, rdi, 0, \t0, \t1, \t2, \t3, \t4, \t5, \t6, \t7
    mov rdx, \t0
    imul rdx, [rbp + 8]
    PART \n, rbp, 16, \t0, \t1, \t2, \t3, \t4, \t5, \t6, \t7
.endm
.macro PART n, from, at, t0, t1, t2, t3, t4, t5, t6, t7
    xor eax, eax
    STEP \from, \at, \t0, \t1
    STEP \from, \at + 8, \t1, \t2
    STEP \from, \at + 16, \t2, \t3
    STEP \from, \at + 24, \t3, \t4
    .if \n == 6
    STEP \from, \at + 32, \t4, \t5
    STEP \from, \at + 40, \t5, \t6
    .endif
    mov eax, 0
    .if \n == 6
    adcx \t6, rax
    adox \t7, rax
    adcx \t7, rax
    .else
    adcx \t4, rax
    adox \t5, rax
    adcx \t5, rax
    .endif
.endm
.macro STEP from, at, low, high
    mulx rbx, rax, [\from + \at]
    adcx \low, rax
    adox \high, rbx
.endm
# All steps for numbers of 4 or 6 words, with a sum in T0 to Tn.
.macro UNROLLED n, t0, t1, t2, t3, t4, t5, top
    sub rsp, 40
    mov [rsp], rcx
    mov [rsp + 8], rsi
    mov [rsp + 16], rdi
    mov rbp, r8
80\n: mov rcx, [rsp + 8]
    mov r15, [rsp + 16]
    movzx eax, byte ptr [rcx]
    movzx esi, byte ptr [rcx + 1]
    movzx edx, byte ptr [rcx + 2]
    movzx edi, byte ptr [rcx + 3]
    add rcx, 5
    mov [rsp + 8], rcx
    imul eax, eax, 8 * \n
    imul esi, esi, 8 * \n
    imul edi, edi, 8 * \n
    lea rax, [r15 + rax - 65 * 8 * \n]
    lea rsi, [r15 + rsi - 65 * 8 * \n]
    lea rdi, [r15 + rdi - 65 * 8 * \n]
    mov [rsp + 24], rax
    cmp dl, 42
    je 82\n\()f
    CHAIN \n, mov, mov, rsi, 0, \t0, \t1, \t2, \t3, \t4, \t5
    cmp dl, 43
    je 81\n\()f
    # A difference, and the modulus after a borrow.
    CHAIN \n, sub, sbb, rdi, 0, \t0, \t1, \t2, \t3, \t4, \t5
    sbb rcx, rcx
    mov [rsp + 32], rcx
    COPYOUT \n, \t0, \t1, \t2, \t3, \t4, \t5
    CHAIN \n, add, adc, rbp, 16, rax, rbx, rcx, rdx, rsi, rdi
    cmp qword ptr [rsp + 32], 0
    KEEP \n, cmovz, \t0, \t1, \t2, \t3, \t4, \t5
    jmp 84\n\()f
81\n: CHAIN \n, add, adc, rdi, 0, \t0, \t1, \t2, \t3, \t4, \t5
    mov \top, 0
    adc \top, 0
    jmp 83\n\()f
82\n: xor r8d, r8d
    xor r9d, r9d
    xor r10d, r10d
    xor r11d, r11d
    xor r12d, r12d
    xor r13d, r13d
    .if \n == 6
    xor r14d, r14d
    xor r15d, r15d
    ROW 6, 0, r8, r9, r10, r11, r12, r13, r14, r15
    ROW 6, 1, r9, r10, r11, r12, r13, r14, r15, r8
    ROW 6, 2, r10, r11, r12, r13, r14, r15, r8, r9
    ROW 6, 3, r11, r12, r13, r14, r15, r8, r9, r10
    ROW 6, 4, r12, r13, r14, r15, r8, r9, r10, r11
    ROW 6, 5, r13, r14, r15, r8, r9, r10, r11, r12
    .else
    ROW 4, 0, r8, r9, r10, r11, r12, r13
    ROW 4, 1, r9, r10, r11, r12, r13, r8
    ROW 4, 2, r10, r11, r12, r13, r8, r9
    ROW 4, 3, r11, r12, r13, r8, r9, r10
    .endif
83\n: # Subtract the modulus and keep the difference unless it is negative.
    COPYOUT \n, \t0, \t1, \t2, \t3, \t4, \t5
    CHAIN \n, sub, sbb, rbp, 16, rax, rbx, rcx, rdx, rsi, rdi
    sbb \top, 0
    KEEP \n, cmovc, \t0, \t1, \t2, \t3, \t4, \t5
84\n: mov r13, [rsp + 24]
    mov [r13], rax
    mov [r13 + 8], rbx
    mov [r13 + 16], rcx
    mov [r13 + 24], rdx
    .if \n == 6
    mov [r13 + 32], rsi
    mov [r13 + 40], rdi
    .endif
    dec qword ptr [rsp]
    jnz 80\n\()b
    add rsp, 40
    jmp 90f
.endm
.macro CHAIN n, first, next, from, at, t0, t1, t2, t3, t4, t5
    \first \t0, [\from + \at]
    \next \t1, [\from + \at + 8]
    \next \t2, [\from + \at + 16]
    \next \t3, [\from + \at + 24]
    .if \n == 6
    \next \t4, [\from + \at + 32]
    \next \t5, [\from + \at + 40]
    .endif
.endm
.macro COPYOUT n, t0, t1, t2, t3, t4, t5
    mov rax, \t0
    mov rbx, \t1
    mov rcx, \t2
    mov rdx, \t3
    .if \n == 6
    mov rsi, \t4
    mov rdi, \t5
    .endif
.endm
.macro KEEP n, when, t0, t1, t2, t3, t4, t5
    \when rax, \t0
    \when rbx, \t1
    \when rcx, \t2
    \when rdx, \t3
    .if \n == 6
    \when rsi, \t4
    \when rdi, \t5
    .endif
.endm
# Four words of a longer row. The carries of both sums run on in CF and OF.
.macro LONGROW shift
    mulx rbx, rax, [rsi]
    adcx rax, r13
    adox rax, [r14]
    mov [r14 - \shift], rax
    mulx r13, rax, [rsi + 8]
    adcx rax, rbx
    adox rax, [r14 + 8]
    mov [r14 + 8 - \shift], rax
    mulx rbx, rax, [rsi + 16]
    adcx rax, r13
    adox rax, [r14 + 16]
    mov [r14 + 16 - \shift], rax
    mulx r13, rax, [rsi + 24]
    adcx rax, rbx
    adox rax, [r14 + 24]
    mov [r14 + 24 - \shift], rax
    lea rsi, [rsi + 32]
    lea r14, [r14 + 32]
    lea rcx, [rcx - 1]
.endm

# PRIMITIVE __limbs 1111 0
# Arithmetic modulo an odd number of n words. __limbs(steps, count, registers,
# field) runs steps such as "CA*B DC+E" for C = A * B and D = C + E, with *, + or
# -. Register A comes first in memory, a letter further down n words later.
# Products are Montgomery products: they carry a factor 2^(-64 n). The field
# holds n, the negative inverse of the modulus in 64 bits and the modulus. The
# upper half of n is 1 if the processor has MULX, ADCX and ADOX. The time depends
# on the steps and n only.
    pop r8
    pop rdi
    pop rcx
    pop rsi
    test rcx, rcx
    jz 9f
    push rbx
    push rbp
    push r12
    push r13
    push r14
    push r15
    mov r9d, [r8]
    cmp dword ptr [r8 + 4], 0
    je 10f
    cmp r9d, 4
    je 14f
    cmp r9d, 6
    je 16f
10: mov rbp, rsp
    lea rax, [8 * r9 + 72]
    and rax, -16
    sub rsp, rax
    mov [rbp - 8], rcx
    mov [rbp - 16], rsi
    mov [rbp - 24], rdi
    lea r15, [r8 + 16]
1:  mov rsi, [rbp - 16]
    movzx r10d, byte ptr [rsi]
    movzx r11d, byte ptr [rsi + 1]
    movzx eax, byte ptr [rsi + 2]
    movzx r12d, byte ptr [rsi + 3]
    add rsi, 5
    mov [rbp - 16], rsi
    sub r10d, 65
    sub r11d, 65
    sub r12d, 65
    imul r10, r9
    imul r11, r9
    imul r12, r9
    mov rdi, [rbp - 24]
    lea r10, [rdi + 8 * r10]
    lea r11, [rdi + 8 * r11]
    lea r12, [rdi + 8 * r12]
    cmp al, 42
    je 4f
    cmp al, 43
    je 3f
    # r10 = r11 - r12, and add the modulus after a borrow.
    xor ecx, ecx
    xor eax, eax
2:  mov rdx, [r11 + 8 * rcx]
    bt rax, 0
    sbb rdx, [r12 + 8 * rcx]
    setc al
    mov [rsp + 8 * rcx], rdx
    inc rcx
    cmp rcx, r9
    jne 2b
    movzx eax, al
    neg rax
    mov r13, rax
    xor ecx, ecx
    xor eax, eax
20: mov rdx, [r15 + 8 * rcx]
    and rdx, r13
    bt rax, 0
    adc rdx, [rsp + 8 * rcx]
    setc al
    mov [r10 + 8 * rcx], rdx
    inc rcx
    cmp rcx, r9
    jne 20b
    jmp 8f
3:  # The sum, with its carry as word n.
    xor ecx, ecx
    xor eax, eax
30: mov rdx, [r11 + 8 * rcx]
    bt rax, 0
    adc rdx, [r12 + 8 * rcx]
    setc al
    mov [rsp + 8 * rcx], rdx
    inc rcx
    cmp rcx, r9
    jne 30b
    movzx eax, al
    mov [rsp + 8 * r9], rax
    jmp 7f
4:  # Multiply by one word, then clear the lowest word.
    xor eax, eax
    xor ecx, ecx
40: mov [rsp + 8 * rcx], rax
    inc rcx
    cmp rcx, r9
    jbe 40b
    xor edi, edi
    test r9d, 3
    jnz 5f
    cmp dword ptr [r8 + 4], 0
    je 5f
11: mov rdx, [r11 + 8 * rdi]
    mov rsi, r12
    mov r14, rsp
    mov rcx, r9
    shr rcx, 2
    xor r13d, r13d
12: LONGROW 0
    jrcxz 13f
    jmp 12b
13: mov eax, 0
    adcx r13, rax
    adox r13, rax
    add [rsp + 8 * r9], r13
    setc al
    mov [rbp - 32], rax
    mov rdx, [rsp]
    imul rdx, [r8 + 8]
    mov rsi, r15
    mov r14, rsp
    mov rcx, r9
    shr rcx, 2
    xor r13d, r13d
17: LONGROW 8
    jrcxz 18f
    jmp 17b
18: mov eax, 0
    adcx r13, rax
    adox r13, rax
    add r13, [rsp + 8 * r9]
    mov rax, [rbp - 32]
    adc rax, 0
    mov [rsp + 8 * r9 - 8], r13
    mov [rsp + 8 * r9], rax
    inc rdi
    cmp rdi, r9
    jne 11b
    jmp 7f
5:  mov rbx, [r11 + 8 * rdi]
    xor ecx, ecx
    xor r13d, r13d
50: mov rax, [r12 + 8 * rcx]
    mul rbx
    add rax, r13
    adc rdx, 0
    add [rsp + 8 * rcx], rax
    adc rdx, 0
    mov r13, rdx
    inc rcx
    cmp rcx, r9
    jne 50b
    xor r14d, r14d
    add [rsp + 8 * r9], r13
    adc r14, 0
    mov rbx, [rsp]
    imul rbx, [r8 + 8]
    mov rax, [r15]
    mul rbx
    add rax, [rsp]
    adc rdx, 0
    mov r13, rdx
    mov ecx, 1
    cmp rcx, r9
    je 61f
6:  mov rax, [r15 + 8 * rcx]
    mul rbx
    add rax, r13
    adc rdx, 0
    add rax, [rsp + 8 * rcx]
    adc rdx, 0
    mov [rsp + 8 * rcx - 8], rax
    mov r13, rdx
    inc rcx
    cmp rcx, r9
    jne 6b
61: add r13, [rsp + 8 * r9]
    adc r14, 0
    mov [rsp + 8 * r9 - 8], r13
    mov [rsp + 8 * r9], r14
    inc rdi
    cmp rdi, r9
    jne 5b
7:  # Subtract the modulus and keep the difference unless it is negative.
    xor ecx, ecx
    xor eax, eax
70: mov rdx, [rsp + 8 * rcx]
    bt rax, 0
    sbb rdx, [r15 + 8 * rcx]
    setc al
    mov [r10 + 8 * rcx], rdx
    inc rcx
    cmp rcx, r9
    jne 70b
    mov rdx, [rsp + 8 * r9]
    bt rax, 0
    sbb rdx, 0
    sbb r13, r13
    xor ecx, ecx
71: mov rax, [rsp + 8 * rcx]
    mov rdx, [r10 + 8 * rcx]
    xor rax, rdx
    and rax, r13
    xor rax, rdx
    mov [r10 + 8 * rcx], rax
    inc rcx
    cmp rcx, r9
    jne 71b
8:  dec qword ptr [rbp - 8]
    jnz 1b
    mov rsp, rbp
    jmp 90f
14: UNROLLED 4, r12, r13, r8, r9, r10, r10, r10
16: UNROLLED 6, r14, r15, r8, r9, r10, r11, r12
90: pop r15
    pop r14
    pop r13
    pop r12
    pop rbp
    pop rbx
9:
# END

# PRIMITIVE __inverse 1 1
# -1/n modulo 2^64 for an odd number n, by doubling the correct bits.
    pop rdx
    mov rax, rdx
    mov r8d, 5
1:  mov rcx, rax
    imul rcx, rdx
    neg rcx
    add rcx, 2
    imul rax, rcx
    dec r8d
    jnz 1b
    neg rax
# END

# PRIMITIVE __swapIf 1111 0
# __swapIf(bit, a, b, words) exchanges two numbers when the bit is 1, in the
# same time either way.
    pop rcx
    pop rdi
    pop rsi
    pop rdx
    neg rdx
1:  mov rax, [rsi + 8 * rcx - 8]
    mov r8, [rdi + 8 * rcx - 8]
    mov r9, rax
    xor r9, r8
    and r9, rdx
    xor rax, r9
    xor r8, r9
    mov [rsi + 8 * rcx - 8], rax
    mov [rdi + 8 * rcx - 8], r8
    dec rcx
    jnz 1b
# END

# PRIMITIVE __pick 11111 0
# __pick(table, count, index, words, out) copies one entry and reads all.
    pop rdi
    pop rcx
    pop rdx
    pop r8
    pop rsi
    push r12
    xor r9d, r9d
    xor eax, eax
1:  mov [rdi + 8 * r9], rax
    inc r9
    cmp r9, rcx
    jne 1b
    xor r10d, r10d
2:  # All ones for the wanted entry.
    mov rax, r10
    xor rax, rdx
    sub rax, 1
    sbb r11, r11
    xor r9d, r9d
3:  mov r12, [rsi + 8 * r9]
    and r12, r11
    or [rdi + 8 * r9], r12
    inc r9
    cmp r9, rcx
    jne 3b
    lea rsi, [rsi + 8 * rcx]
    inc r10
    cmp r10, r8
    jne 2b
    pop r12
# END

# PRIMITIVE __tagDiffers 111 1
# __tagDiffers(a, b, n) is 0 when n bytes agree. It always reads all of them.
    pop rcx
    pop rdi
    pop rsi
    xor eax, eax
    test rcx, rcx
    jz 2f
1:  mov dl, [rsi + rcx - 1]
    xor dl, [rdi + rcx - 1]
    or al, dl
    dec rcx
    jnz 1b
2:
# END

# PRIMITIVE __decodeLetters 111 1
# Decode base64. __decodeLetters(from, to, n) takes 16 letters at a time, stops at
# anything else and returns how many it has read. Every step writes 16 bytes,
# of which 12 count. The output may lie at or before the input.
    pop rdx
    pop rdi
    pop rsi
    jmp 1f
2:  .byte 0x15, 0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x11, 0x13, 0x1a, 0x1b, 0x1b, 0x1b, 0x1a
3:  .byte 0x10, 0x10, 0x01, 0x02, 0x04, 0x08, 0x04, 0x08, 0x10, 0x10, 0x10, 0x10, 0x10, 0x10, 0x10, 0x10
4:  .byte 0, 16, 19, 4, 191, 191, 185, 185, 0, 0, 0, 0, 0, 0, 0, 0
5:  .byte 2, 1, 0, 6, 5, 4, 10, 9, 8, 14, 13, 12, 255, 255, 255, 255
6:  .fill 16, 1, 0x2f
7:  .long 0x01400140, 0x01400140, 0x01400140, 0x01400140
8:  .long 0x00011000, 0x00011000, 0x00011000, 0x00011000
1:  movdqu xmm8, [rip + 2b]
    movdqu xmm9, [rip + 3b]
    movdqu xmm10, [rip + 4b]
    movdqu xmm11, [rip + 5b]
    movdqu xmm12, [rip + 6b]
    movdqu xmm13, [rip + 7b]
    movdqu xmm14, [rip + 8b]
    pxor xmm15, xmm15
    xor eax, eax
10: lea rcx, [rax + 16]
    cmp rcx, rdx
    ja 9f
    movdqu xmm0, [rsi + rax]
    movdqa xmm1, xmm0
    psrld xmm1, 4
    pand xmm1, xmm12
    movdqa xmm2, xmm0
    pand xmm2, xmm12
    # A letter outside of the alphabet has a bit in common in both tables.
    movdqa xmm3, xmm9
    pshufb xmm3, xmm1
    movdqa xmm4, xmm8
    pshufb xmm4, xmm2
    pand xmm3, xmm4
    pcmpgtb xmm3, xmm15
    pmovmskb ecx, xmm3
    test ecx, ecx
    jnz 9f
    movdqa xmm3, xmm0
    pcmpeqb xmm3, xmm12
    paddb xmm3, xmm1
    movdqa xmm4, xmm10
    pshufb xmm4, xmm3
    paddb xmm0, xmm4
    pmaddubsw xmm0, xmm13
    pmaddwd xmm0, xmm14
    pshufb xmm0, xmm11
    movdqu [rdi], xmm0
    add rdi, 12
    add rax, 16
    jmp 10b
9:
# END

# PRIMITIVE __keccak 1 0
# The permutation of SHA-3 with 24 rounds. __keccak(state) changes 25 words of
# 64 bits. Every second round writes to the stack, which is cleared at the end.
.macro column reg, from, at
    mov \reg, [\from + \at]
    xor \reg, [\from + \at + 40]
    xor \reg, [\from + \at + 80]
    xor \reg, [\from + \at + 120]
    xor \reg, [\from + \at + 160]
.endm
.macro mix reg, before, after
    mov \reg, \after
    rol \reg, 1
    xor \reg, \before
.endm
.macro lane reg, from, at, with, turn
    mov \reg, [\from + \at]
    xor \reg, \with
    rol \reg, \turn
.endm
.macro blend to, a, b, c
    mov r13, \b
    not r13
    and r13, \c
    xor r13, \a
    mov [\to], r13
.endm
.macro plane from, to, at, a0, d0, t0, a1, d1, t1, a2, d2, t2, a3, d3, t3, a4, d4, t4
    lane rax, \from, \a0, \d0, \t0
    lane rbx, \from, \a1, \d1, \t1
    lane rcx, \from, \a2, \d2, \t2
    lane rdx, \from, \a3, \d3, \t3
    lane rbp, \from, \a4, \d4, \t4
    blend "\to + \at", rax, rbx, rcx
    blend "\to + \at + 8", rbx, rcx, rdx
    blend "\to + \at + 16", rcx, rdx, rbp
    blend "\to + \at + 24", rdx, rbp, rax
    blend "\to + \at + 32", rbp, rax, rbx
.endm
.macro round from, to
    column rax, \from, 0
    column rbx, \from, 8
    column rcx, \from, 16
    column rdx, \from, 24
    column rbp, \from, 32
    mix r8, rbp, rbx
    mix r9, rax, rcx
    mix r10, rbx, rdx
    mix r11, rcx, rbp
    mix r12, rdx, rax
    plane \from, \to, 0, 0, r8, 0, 48, r9, 44, 96, r10, 43, 144, r11, 21, 192, r12, 14
    mov r13, [r15]
    xor [\to], r13
    add r15, 8
    plane \from, \to, 40, 24, r11, 28, 72, r12, 20, 80, r8, 3, 128, r9, 45, 176, r10, 61
    plane \from, \to, 80, 8, r9, 1, 56, r10, 6, 104, r11, 25, 152, r12, 8, 160, r8, 18
    plane \from, \to, 120, 32, r12, 27, 40, r8, 36, 88, r9, 10, 136, r10, 15, 184, r11, 56
    plane \from, \to, 160, 16, r10, 62, 64, r11, 55, 112, r12, 39, 120, r8, 41, 168, r9, 2
.endm
    pop rdi
    push rbx
    push rbp
    push r12
    push r13
    push r14
    push r15
    sub rsp, 200
    lea r15, [rip + 2f]
    lea r14, [r15 + 192]
    jmp 1f
    .balign 8
2:  .quad 0x1, 0x8082, 0x800000000000808a, 0x8000000080008000, 0x808b, 0x80000001
    .quad 0x8000000080008081, 0x8000000000008009, 0x8a, 0x88, 0x80008009, 0x8000000a
    .quad 0x8000808b, 0x800000000000008b, 0x8000000000008089, 0x8000000000008003, 0x8000000000008002, 0x8000000000000080
    .quad 0x800a, 0x800000008000000a, 0x8000000080008081, 0x8000000000008080, 0x80000001, 0x8000000080008008
1:  round rdi, rsp
    round rsp, rdi
    cmp r15, r14
    jne 1b
    mov rdi, rsp
    mov ecx, 25
    xor eax, eax
    rep stosq
    add rsp, 200
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbp
    pop rbx
# END

# PRIMITIVE __crcNew 111 1
# CRC-32C with the instruction of SSE 4.2. __crcNew(state, from, n) returns the next state.
    pop rcx
    pop rsi
    pop rax
    mov rdx, rcx
    shr rdx, 3
    jz 2f
1:  crc32 rax, qword ptr [rsi]
    add rsi, 8
    dec rdx
    jnz 1b
2:  and ecx, 7
    jz 4f
3:  crc32 eax, byte ptr [rsi]
    inc rsi
    dec ecx
    jnz 3b
4:
# END

# PRIMITIVE __argonMix 11111 0
# A block of Argon2 from two others. __argonMix(to, a, b, work, keep) writes 1024 bytes, together
# with what stands there when keep is 1. The 1024 bytes at work are free.
.macro grow a, b
    movdqa xmm8, \a
    pmuludq xmm8, \b
    paddq \a, \b
    paddq xmm8, xmm8
    paddq \a, xmm8
.endm
.macro turn reg, n
    movdqa xmm8, \reg
    psrlq \reg, \n
    psllq xmm8, 64 - \n
    por \reg, xmm8
.endm
.macro quarter a, b, c, d
    grow \a, \b
    pxor \d, \a
    pshufd \d, \d, 0xb1
    grow \c, \d
    pxor \b, \c
    turn \b, 24
    grow \a, \b
    pxor \d, \a
    pshuflw \d, \d, 0x39
    pshufhw \d, \d, 0x39
    grow \c, \d
    pxor \b, \c
    movdqa xmm8, \b
    psrlq xmm8, 63
    paddq \b, \b
    por \b, xmm8
.endm
# The second word of a and the first one of b, and the other way round
.macro cross a, b
    movdqa xmm8, \a
    shufpd \a, \b, 1
    shufpd \b, xmm8, 1
.endm
    pop rax
    pop rcx
    pop rdx
    pop rsi
    pop rdi
    neg rax
    movq xmm9, rax
    punpcklqdq xmm9, xmm9
    xor r8d, r8d
1:  movdqu xmm0, [rsi + r8]
    movdqu xmm1, [rdx + r8]
    pxor xmm0, xmm1
    movdqu xmm1, [rdi + r8]
    movdqu [rcx + r8], xmm0
    pand xmm1, xmm9
    pxor xmm0, xmm1
    movdqu [rdi + r8], xmm0
    add r8, 16
    cmp r8, 1024
    jne 1b
    # First the rows, whose words stand together, and then the columns
    mov r10d, 16
    mov esi, 128
2:  mov r9, rcx
    lea r11, [r10 + 2 * r10]
    mov r8d, 8
3:  lea rax, [r9 + 4 * r10]
    movdqu xmm0, [r9]
    movdqu xmm1, [r9 + r10]
    movdqu xmm2, [r9 + 2 * r10]
    movdqu xmm3, [r9 + r11]
    movdqu xmm4, [rax]
    movdqu xmm5, [rax + r10]
    movdqu xmm6, [rax + 2 * r10]
    movdqu xmm7, [rax + r11]
    quarter xmm0, xmm2, xmm4, xmm6
    quarter xmm1, xmm3, xmm5, xmm7
    cross xmm2, xmm3
    cross xmm7, xmm6
    quarter xmm0, xmm2, xmm5, xmm7
    quarter xmm1, xmm3, xmm4, xmm6
    cross xmm3, xmm2
    cross xmm6, xmm7
    movdqu [r9], xmm0
    movdqu [r9 + r10], xmm1
    # Crossing back has left these pairs in each other's place.
    movdqu [r9 + 2 * r10], xmm3
    movdqu [r9 + r11], xmm2
    movdqu [rax], xmm4
    movdqu [rax + r10], xmm5
    movdqu [rax + 2 * r10], xmm7
    movdqu [rax + r11], xmm6
    add r9, rsi
    dec r8d
    jnz 3b
    xchg r10, rsi
    cmp r10d, 128
    je 2b
    xor r8d, r8d
4:  movdqu xmm0, [rcx + r8]
    movdqu xmm1, [rdi + r8]
    pxor xmm0, xmm1
    movdqu [rdi + r8], xmm0
    add r8, 16
    cmp r8, 1024
    jne 4b
# END
