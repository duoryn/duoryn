# The start of a kernel under UEFI, the firmware of today's computers. scripts/bare.py assembles this file too, and
# efiProgram in src/bare.duo puts it in front of the finished kernel, which stands at `program`.
#
# It asks the firmware for the screen, the tables of the machine and the map of the memory, ends the firmware, moves
# the kernel to its address and starts it as a PVH loader does. The last steps run in 64 KiB below 640 KiB, because
# the kernel can lie where this code stands.
.intel_syntax noprefix
.set INFO, 0x400                # What the kernel is told, in those 64 KiB
.set VIEW, INFO + 64            # The screen
.set PARTS, 0x1000              # The map for the kernel
.set MAP, 0x2000                # The map of the firmware
.set ROOM, 16
.text
    push rbx
    push rbp
    push rsi
    push rdi
    push r12
    push r13
    push r14
    push r15
    sub rsp, 120
    mov r12, rcx
    mov r13, rdx
    mov r14, [rdx + 96]
    # The room below 640 KiB
    mov qword ptr [rsp + 64], 0x9FFFF
    mov ecx, 1
    mov edx, 1
    mov r8d, ROOM
    lea r9, [rsp + 64]
    call [r14 + 40]
    lea rdx, [rip + no_room]
    test rax, rax
    jnz failed
    mov rbx, [rsp + 64]
    mov rdi, rbx
    xor eax, eax
    mov ecx, 0x2000 / 8
    rep stosq
    lea rsi, [rip + last_steps]
    mov rdi, rbx
    mov ecx, offset end_of_steps - last_steps
    rep movsb
    mov dword ptr [rbx + INFO], 0x336EC578
    mov dword ptr [rbx + INFO + 4], 1
    lea rax, [rbx + PARTS]
    mov [rbx + INFO + 40], rax
    # The tables of the machine, ACPI from version 2 on
    mov rcx, [r13 + 104]
    mov rdx, [r13 + 112]
1:  test rcx, rcx
    jz 3f
    mov rax, [rip + tables_name]
    cmp rax, [rdx]
    jne 2f
    mov rax, [rip + tables_name + 8]
    cmp rax, [rdx + 8]
    jne 2f
    mov rax, [rdx + 16]
    mov [rbx + INFO + 32], rax
2:  add rdx, 24
    dec rcx
    jmp 1b
3:  # The screen, when its pixels stand in memory
    lea rcx, [rip + screen_name]
    xor edx, edx
    lea r8, [rsp + 72]
    call [r14 + 320]
    test rax, rax
    jnz 4f
    mov rax, [rsp + 72]
    mov rax, [rax + 24]
    mov rdx, [rax + 8]
    mov ecx, [rdx + 12]
    cmp ecx, 1
    ja 4f
    mov [rbx + VIEW + 40], rcx
    mov rcx, [rax + 24]
    mov [rbx + VIEW + 8], rcx
    mov ecx, [rdx + 4]
    mov [rbx + VIEW + 16], rcx
    mov ecx, [rdx + 8]
    mov [rbx + VIEW + 24], rcx
    mov ecx, [rdx + 32]
    mov [rbx + VIEW + 32], rcx
    mov rax, [rip + view_mark]
    mov [rbx + VIEW], rax
4:  mov ebp, 8
again:
    # The map of the memory, and what of it is free for the kernel
    mov qword ptr [rsp + 64], ROOM * 4096 - MAP
    lea rcx, [rsp + 64]
    lea rdx, [rbx + MAP]
    lea r8, [rsp + 72]
    lea r9, [rsp + 80]
    lea rax, [rsp + 88]
    mov [rsp + 32], rax
    call [r14 + 56]
    lea rdx, [rip + no_map]
    test rax, rax
    jnz failed
    lea rsi, [rbx + MAP]
    mov r8, [rsp + 64]
    add r8, rsi
    lea rdi, [rbx + PARTS]
    xor ecx, ecx
    xor r10d, r10d                      # How much of the first MiB for the tables is free
    xor r11d, r11d                      # How much of the place for the kernel
    mov r15, [rip + program + 96]
5:  cmp rsi, r8
    jae 9f
    mov eax, [rsi]
    cmp eax, 7
    je 6f
    dec eax
    cmp eax, 3
    ja 8f
6:  mov rax, [rsi + 8]
    mov rdx, [rsi + 24]
    shl rdx, 12
    push rcx
    push r8
    mov ecx, 0x100000
    mov r8d, 0x200000
    call common
    add r10, r9
    mov ecx, 0x400000
    lea r8, [r15 + 0x400000]
    call common
    add r11, r9
    pop r8
    pop rcx
    # Behind the part before, or a new one
    test ecx, ecx
    jz 7f
    mov r9, [rdi - 24]
    add r9, [rdi - 16]
    cmp r9, rax
    jne 7f
    add [rdi - 16], rdx
    jmp 8f
7:  cmp ecx, 128
    jae 8f
    mov [rdi], rax
    mov [rdi + 8], rdx
    mov qword ptr [rdi + 16], 1
    add rdi, 24
    inc ecx
8:  add rsi, [rsp + 80]
    jmp 5b
9:  mov [rbx + INFO + 48], ecx
    lea rdx, [rip + taken]
    cmp r10, 0x100000
    jne failed
    cmp r11, r15
    jne failed
    mov rcx, r12
    mov rdx, [rsp + 72]
    call [r14 + 232]
    test rax, rax
    jz 10f
    # The map has changed meanwhile, so once more with the new one.
    dec ebp
    jnz again
    lea rdx, [rip + no_end]
    jmp failed
10: cli
    lea rsi, [rip + program]
    mov rcx, r15
    jmp rbx

# R9 is how many bytes the part at RAX with RDX bytes has between RCX and R8.
common:
    push rax
    push rdx
    add rdx, rax
    cmp rax, rcx
    cmovb rax, rcx
    cmp rdx, r8
    cmova rdx, r8
    xor r9d, r9d
    sub rdx, rax
    cmova r9, rdx
    pop rdx
    pop rax
    ret

failed:
    mov rcx, [r13 + 64]
    call [rcx + 8]
    mov eax, 5000000
    mov rcx, rax
    call [r14 + 248]
    mov rax, 0x8000000000000001
    add rsp, 120
    pop r15
    pop r14
    pop r13
    pop r12
    pop rdi
    pop rsi
    pop rbp
    pop rbx
    ret

# RBX is where this stands, RSI the kernel and RCX its size.
last_steps:
    mov edi, 0x400000
    cmp rsi, rdi
    jae 1f
    lea rsi, [rsi + rcx - 1]
    lea rdi, [rdi + rcx - 1]
    std
1:  rep movsb
    cld
    lea rsp, [rbx + PARTS]
    lea rax, [rbx + segments - last_steps]
    mov [rbx + segments_at - last_steps + 2], rax
    lgdt [rbx + segments_at - last_steps]
    push 8
    lea rax, [rbx + narrow - last_steps]
    push rax
    retfq
.code32
narrow:
    mov eax, 16
    mov ds, eax
    mov es, eax
    mov ss, eax
    mov eax, cr0
    and eax, 0x7FFFFFFF
    mov cr0, eax
    mov ecx, 0xC0000080
    rdmsr
    and eax, 0xFFFFFEFF
    wrmsr
    add ebx, INFO
    jmp dword ptr [0x400000 + 176 + 16]
.balign 8
segments:
    .quad 0, 0x00CF9A000000FFFF, 0x00CF92000000FFFF
segments_at:
    .word 23
    .quad 0
end_of_steps:

.balign 8
tables_name:
    .quad 0x11D3E4F18868E871, 0x81883CC7800022BC
screen_name:
    .quad 0x4A3823DC9042A9DE, 0x6A5180D0DE7AFB96
view_mark:
    .ascii "DUOVIEW1"
no_room:
    .string16 "This computer has no free memory below 640 KiB for the start.\r\n"
no_map:
    .string16 "The map of the memory is too large for the start.\r\n"
taken:
    .string16 "Something else stands in the memory where the program has to be.\r\n"
no_end:
    .string16 "The firmware does not let the program start.\r\n"
.org 0x1000
program:
