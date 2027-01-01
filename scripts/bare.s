# The start of a program that has the machine for itself, and the few things that only machine code can do there.
# scripts/bare.py assembles this file into src/barecode.duo, or checks it with --check. It stands behind the
# header of the program, at the address 0x4000B0, see bareStart in src/bare.duo.
#
# The gate is the only part of the program that every address space has, also that of a user program. The processor
# enters through it: 1 page of code, 1 of words, 1 with the table of interrupts, and stacks for interrupts (1),
# faults (4), what nobody can handle (1) and the start (4), and 1 page for the notes of src/core/bare.duo.
.intel_syntax noprefix
.set GATE, 0x7F8000000000
.set PAGES, 0x100000            # The tables of the start and the pages of the gate, in the memory of the machine
.set FRAMES, PAGES + 0xC000     # Where the pages of the gate begin
.set DATA, GATE + 0x1000
.set STACKS, GATE + 0x3000
.set CALLS, 0
.set FAULTS, 8
.set TICKS, 16
.set LINES, 24
.set EVENT, 32
.set KERNEL_STACK, 56
.set KERNEL_SPACE, 64
.set IN_USER, 72
.set USER_SPACE, 80
.set USER, 128                  # RAX RBX RCX RDX RSI RDI RBP RSP R8 to R15 RIP RFLAGS
.set USER_NUMBERS, 512
.set KERNEL_NUMBERS, 1024
.set GDT, 1536
.set TSS, 1664
.set IDT, 4096
.text

# What the loader looks for: where the program starts, with 32 bits and without pages
note:
    .long 4, 8, 18
    .asciz "Xen"
    .quad start

.code32
start:
    cli
    cld
    mov ebp, ebx
    mov edi, PAGES
    mov ecx, 0x80000 / 4
    xor eax, eax
    rep stosd
    # All memory below 4 GiB stands at 0x400000000000 as data, and for now at 0 as code.
    mov dword ptr [PAGES], PAGES + 0x9003
    mov dword ptr [PAGES + 128 * 8], PAGES + 0x1003
    mov dword ptr [PAGES + 128 * 8 + 4], 0x80000000
    mov dword ptr [PAGES + 255 * 8], PAGES + 0x6003
    mov edi, PAGES + 0x1000
    mov eax, PAGES + 0x2003
1:  mov [edi], eax
    add eax, 0x1000
    add edi, 8
    cmp edi, PAGES + 0x1020
    jne 1b
    mov edi, PAGES + 0x2000
    mov eax, 0x83
1:  mov [edi], eax
    add eax, 0x200000
    add edi, 8
    cmp edi, PAGES + 0x6000
    jne 1b
    mov dword ptr [PAGES + 0x6000], PAGES + 0x7003
    mov dword ptr [PAGES + 0x7000], PAGES + 0x8003
    mov edi, PAGES + 0x8000
    mov eax, FRAMES + 1
1:  mov [edi], eax
    add eax, 0x1000
    add edi, 8
    or eax, 2
    mov dword ptr [edi + 4], 0x80000000
    cmp edi, PAGES + 0x8000 + 14 * 8
    jne 1b
    mov dword ptr [edi + 4], 0
    # The first 256 MiB of code, and the words of the runtime at 0x10000000
    mov dword ptr [PAGES + 0x9000], PAGES + 0xA003
    mov edi, PAGES + 0xA000
    mov eax, 0x83
1:  mov [edi], eax
    add eax, 0x200000
    add edi, 8
    cmp edi, PAGES + 0xA400
    jne 1b
    mov dword ptr [edi], PAGES + 0xB003
    mov edi, PAGES + 0xB000
    mov eax, PAGES + 0x40003
1:  mov [edi], eax
    mov dword ptr [edi + 4], 0x80000000
    add eax, 0x1000
    add edi, 8
    cmp edi, PAGES + 0xB200
    jne 1b
    mov eax, 0x620
    mov cr4, eax
    mov eax, PAGES
    mov cr3, eax
    mov ecx, 0xC0000080
    rdmsr
    or eax, 0x901
    wrmsr
    mov eax, 0x80010033
    mov cr0, eax
    lgdt [table]
    .byte 0xEA
    .long start64
    .word 8
.balign 8
first:
    .quad 0, 0x00AF9A000000FFFF, 0x00CF92000000FFFF
table:
    .word 23
    .long first

.code64
start64:
    mov ax, 16
    mov ds, ax
    mov es, ax
    mov ss, ax
    xor eax, eax
    mov fs, ax
    mov gs, ax
    mov rsp, STACKS + 0xA000
    mov ebp, ebp
    lea rsi, [rip + gate]
    mov edi, FRAMES
    mov ecx, 4096
    rep movsb
    # The table of segments: code and data, data and code of a user, and the one for the stacks
    mov rbx, DATA
    mov rax, 0x00AF9A000000FFFF
    mov [rbx + GDT + 8], rax
    mov rax, 0x00CF92000000FFFF
    mov [rbx + GDT + 16], rax
    mov rax, 0x00CFF2000000FFFF
    mov [rbx + GDT + 24], rax
    mov rax, 0x00AFFA000000FFFF
    mov [rbx + GDT + 32], rax
    mov rax, 0x0000890016800067
    mov [rbx + GDT + 40], rax
    mov dword ptr [rbx + GDT + 48], 0x7F80
    mov rax, STACKS + 0x1000
    mov [rbx + TSS + 36], rax
    mov rax, STACKS + 0x5000
    mov [rbx + TSS + 44], rax
    mov rax, STACKS + 0x6000
    mov [rbx + TSS + 52], rax
    mov word ptr [rbx + TSS + 102], 104
    mov word ptr [rbx + GDT + 64], 55
    lea rax, [rbx + GDT]
    mov [rbx + GDT + 66], rax
    lgdt [rbx + GDT + 64]
    mov ax, 40
    ltr ax
    # Faults 0 to 31, interrupts 32 to 47
    lea rdi, [rbx + IDT]
    movabs rax, GATE + (stubs - gate)
    xor ecx, ecx
1:  mov [rdi], ax
    mov word ptr [rdi + 2], 8
    mov byte ptr [rdi + 4], 2
    mov byte ptr [rdi + 5], 0x8E
    mov rdx, rax
    shr rdx, 16
    mov [rdi + 6], rdx
    add rax, 16
    add rdi, 16
    inc ecx
    cmp ecx, 48
    jne 1b
    mov byte ptr [rbx + IDT + 2 * 16 + 4], 3
    mov byte ptr [rbx + IDT + 8 * 16 + 4], 3
    mov byte ptr [rbx + IDT + 18 * 16 + 4], 3
    lea rdi, [rbx + IDT + 32 * 16 + 4]
1:  mov byte ptr [rdi], 1
    add rdi, 16
    dec ecx
    cmp ecx, 32
    jne 1b
    mov word ptr [rbx + GDT + 64], 4095
    lea rax, [rbx + IDT]
    mov [rbx + GDT + 66], rax
    lidt [rbx + GDT + 64]
    # Where SYSCALL leads, the segments that it takes, and that it holds interrupts back
    mov ecx, 0xC0000081
    xor eax, eax
    mov edx, 0x00100008
    wrmsr
    mov ecx, 0xC0000082
    movabs rax, GATE + (system - gate)
    mov rdx, rax
    shr rdx, 32
    wrmsr
    mov ecx, 0xC0000084
    mov eax, 0x47700
    xor edx, edx
    wrmsr
    mov edi, ebp
    jmp done

.balign 16
gate:
.set WORDS, gate + 0x1000

# The runtime asks the system with SYSCALL, and here this leads to __bareSystem. All registers but RAX, RCX and R11
# stay as they are. Numbers from 65536 on are the operations below.
system:
    cmp byte ptr [rip + WORDS + IN_USER], 0
    jne user_calls
    lea rsp, [rsp - 128]
    push rcx
    push r11
    cmp eax, 65536
    jae operation
    push rdx
    push rsi
    push rdi
    push r8
    push r9
    push r10
    call save_numbers
    mov r9, r8
    mov r8, r10
    mov rcx, rdx
    mov rdx, rsi
    mov rsi, rdi
    mov rdi, rax
    call [rip + WORDS + CALLS]
    call load_numbers
    pop r10
    pop r9
    pop r8
    pop rdi
    pop rsi
    pop rdx
back:
    pop r11
    pop rcx
    lea rsp, [rsp + 128]
    push r11
    popfq
    jmp rcx

# XMM0 to XMM15 below the return address. The stack stands at a multiple of 8.
save_numbers:
    pop r11
    lea rsp, [rsp - 256]
    .irp n,0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15
    movups [rsp + 16 * \n], xmm\n
    .endr
    cld
    jmp r11
load_numbers:
    pop r11
    .irp n,0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15
    movups xmm\n, [rsp + 16 * \n]
    .endr
    lea rsp, [rsp + 256]
    jmp r11

operation:
    push rdx
    lea rcx, [rip + operations]
    movzx eax, ax
    movzx eax, word ptr [rcx + 2 * rax]
    add rax, rcx
    mov ecx, esi
    mov r11, rdx
    mov edx, edi
    jmp rax
operations:
    .irp n,in,out,read_control,write_control,read_model,write_model,forget,pause,enter,stop,read_memory,write_memory,read_clock,take_lines,random
    .word op_\n - operations
    .endr
op_done:
    pop rdx
    jmp back

op_in:                          # port, size
    xor eax, eax
    cmp ecx, 2
    jb 1f
    je 2f
    in eax, dx
    jmp op_done
1:  in al, dx
    jmp op_done
2:  in ax, dx
    jmp op_done
op_out:                         # port, size, value
    mov eax, r11d
    cmp ecx, 2
    jb 1f
    je 2f
    out dx, eax
    jmp op_done
1:  out dx, al
    jmp op_done
2:  out dx, ax
    jmp op_done
op_read_control:                # number
    cmp edi, 3
    je 3f
    cmp edi, 4
    je 4f
    mov rax, cr0
    jmp op_done
3:  mov rax, cr3
    jmp op_done
4:  mov rax, cr4
    jmp op_done
op_write_control:               # number, value
    cmp edi, 3
    je 3f
    cmp edi, 4
    je 4f
    mov cr0, rsi
    jmp op_done
3:  mov cr3, rsi
    jmp op_done
4:  mov cr4, rsi
    jmp op_done
op_read_model:                  # number
    mov ecx, edi
    rdmsr
    shl rdx, 32
    or rax, rdx
    jmp op_done
op_write_model:                 # number, value
    mov rax, rsi
    mov rdx, rsi
    shr rdx, 32
    mov ecx, edi
    wrmsr
    jmp op_done
op_forget:                      # address, or 0 for all of them
    test rdi, rdi
    jz 1f
    invlpg [rdi]
    jmp op_done
1:  mov rax, cr3
    mov cr3, rax
    jmp op_done
op_pause:                       # until the next interrupt, with 1 only when none has been noted
    test edi, edi
    jz 1f
    cmp qword ptr [rip + WORDS + LINES], 0
    jne op_done
1:  sti
    hlt
    cli
    jmp op_done
op_stop:
    cli
    hlt
    jmp op_stop
op_read_memory:                 # address, size
    cmp ecx, 2
    jb 1f
    je 2f
    cmp ecx, 4
    je 4f
    mov rax, [rdi]
    jmp op_done
1:  movzx eax, byte ptr [rdi]
    jmp op_done
2:  movzx eax, word ptr [rdi]
    jmp op_done
4:  mov eax, [rdi]
    jmp op_done
op_write_memory:                # address, size, value
    cmp ecx, 2
    jb 1f
    je 2f
    cmp ecx, 4
    je 4f
    mov [rdi], r11
    jmp op_done
1:  mov [rdi], r11b
    jmp op_done
2:  mov [rdi], r11w
    jmp op_done
4:  mov [rdi], r11d
    jmp op_done
op_read_clock:
    lfence
    rdtsc
    shl rdx, 32
    or rax, rdx
    jmp op_done
op_take_lines:
    xor eax, eax
    xchg [rip + WORDS + LINES], rax
    jmp op_done
op_random:                      # where 8 bytes go, answers 1 when they came
    mov ecx, 100
1:  rdrand rax
    jc 2f
    dec ecx
    jnz 1b
    xor eax, eax
    jmp op_done
2:  mov [rdi], rax
    mov eax, 1
    jmp op_done

# Let the user program go on until it calls, makes a fault or is interrupted. Its registers stand in the words.
# Answers 256 for a call and else the number of the fault or the interrupt.
op_enter:
    push rbx
    push rbp
    push r12
    push r13
    push r14
    push r15
    push rdi
    push rsi
    push r8
    push r9
    push r10
    mov [rip + WORDS + KERNEL_STACK], rsp
    fxsave64 [rip + WORDS + KERNEL_NUMBERS]
    mov rax, cr3
    mov [rip + WORDS + KERNEL_SPACE], rax
    lea rsp, [rip + gate + 0xD000]
    mov byte ptr [rip + WORDS + IN_USER], 1
    mov rax, [rip + WORDS + USER_SPACE]
    mov cr3, rax
    fxrstor64 [rip + WORDS + USER_NUMBERS]
    push 0x1B
    push [rip + WORDS + USER + 56]
    mov rax, [rip + WORDS + USER + 136]
    and eax, 0x240CD5
    or eax, 0x202
    push rax
    push 0x23
    push [rip + WORDS + USER + 128]
    lea rax, [rip + WORDS + USER]
    mov rbx, [rax + 8]
    mov rcx, [rax + 16]
    mov rdx, [rax + 24]
    mov rsi, [rax + 32]
    mov rdi, [rax + 40]
    mov rbp, [rax + 48]
    .irp n,8,9,10,11,12,13,14,15
    mov r\n, [rax + 8 * \n]
    .endr
    mov rax, [rax]
    iretq

user_calls:
    mov [rip + WORDS + USER + 56], rsp
    lea rsp, [rip + gate + 0xD000]
    push rax
    call keep_user
    mov [rip + WORDS + USER + 128], rcx
    mov [rip + WORDS + USER + 136], r11
    mov dword ptr [rip + WORDS + EVENT], 256
leave_user:
    fxsave64 [rip + WORDS + USER_NUMBERS]
    mov rax, [rip + WORDS + KERNEL_SPACE]
    mov cr3, rax
    mov byte ptr [rip + WORDS + IN_USER], 0
    fxrstor64 [rip + WORDS + KERNEL_NUMBERS]
    mov rsp, [rip + WORDS + KERNEL_STACK]
    pop r10
    pop r9
    pop r8
    pop rsi
    pop rdi
    pop r15
    pop r14
    pop r13
    pop r12
    pop rbp
    pop rbx
    mov eax, [rip + WORDS + EVENT]
    cld
    jmp op_done

# The registers of the user. RAX waits on the stack above the return address.
keep_user:
    lea rax, [rip + WORDS + USER]
    mov [rax + 8], rbx
    mov [rax + 16], rcx
    mov [rax + 24], rdx
    mov [rax + 32], rsi
    mov [rax + 40], rdi
    mov [rax + 48], rbp
    .irp n,8,9,10,11,12,13,14,15
    mov [rax + 8 * \n], r\n
    .endr
    mov rbx, [rsp + 8]
    mov [rax], rbx
    ret

# All faults and interrupts come here with their number and a code on the stack, in front of the frame.
trap:
    test byte ptr [rsp + 24], 3
    jnz trap_user
    cmp dword ptr [rsp], 32
    jae trap_line
    push rax
    push rcx
    push rdx
    push rsi
    push rdi
    push r8
    push r9
    push r10
    push r11
    call save_numbers
    mov rdi, [rsp + 256 + 72]
    mov rsi, [rsp + 256 + 80]
    mov rdx, cr2
    mov rcx, [rsp + 256 + 88]
    call [rip + WORDS + FAULTS]
    call load_numbers
    pop r11
    pop r10
    pop r9
    pop r8
    pop rdi
    pop rsi
    jmp trap_done
trap_line:
    push rax
    push rcx
    push rdx
    mov ecx, [rsp + 24]
    call note_line
trap_done:
    pop rdx
    pop rcx
    pop rax
    add rsp, 16
    iretq

trap_user:
    push rax
    call keep_user
    mov rax, cr2
    mov [rip + WORDS + EVENT + 16], rax
    mov ecx, [rsp + 8]
    mov [rip + WORDS + EVENT], ecx
    mov rax, [rsp + 16]
    mov [rip + WORDS + EVENT + 8], rax
    mov rax, [rsp + 24]
    mov [rip + WORDS + USER + 128], rax
    mov rax, [rsp + 40]
    mov [rip + WORDS + USER + 136], rax
    mov rax, [rsp + 48]
    mov [rip + WORDS + USER + 56], rax
    cmp ecx, 32
    jb leave_user
    call note_line
    jmp leave_user

# Count the clock. Every other line is noted and stays silent until somebody has taken it, see __nextInterrupt.
note_line:
    sub ecx, 32
    jnz 1f
    inc qword ptr [rip + WORDS + TICKS]
    jmp 3f
1:  bts [rip + WORDS + LINES], ecx
    cmp ecx, 8
    jae 2f
    in al, 0x21
    bts eax, ecx
    out 0x21, al
    jmp 3f
2:  sub ecx, 8
    in al, 0xA1
    bts eax, ecx
    out 0xA1, al
    mov al, 0x20
    out 0xA0, al
3:  mov al, 0x20
    out 0x20, al
    ret

# One entry of 16 bytes for each. Some faults bring a code along, for the others a 0 takes its place.
.balign 16
stubs:
    .irp n,0,1,2,3,4,5,6,7,8,9,10,11,12,13,14,15,16,17,18,19,20,21,22,23,24,25,26,27,28,29,30,31,32,33,34,35,36,37,38,39,40,41,42,43,44,45,46,47
    .balign 16
    .if (\n != 8) && (\n != 10) && (\n != 11) && (\n != 12) && (\n != 13) && (\n != 14) && (\n != 17) && (\n != 21) && (\n != 29) && (\n != 30)
    push 0
    .endif
    push \n
    jmp trap
    .endr
.balign 16
gate_end:
# The gate has one page of code.
.org gate + 4096
done:
