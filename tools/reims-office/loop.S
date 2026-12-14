// Synthetic single-core dependency chain. Same uint32 arithmetic and ring on both ISAs.
// No guest storage, filesystem or network. Each pass starts from the same cleared ring.
#define ROUNDS 50000000
#define PASSES 5
.text
.global _start
#ifdef __x86_64__
.code16
_start:
    cli
    cld
    xorw %ax,%ax
    movw %ax,%es
    movw $0x1000,%di
    movw $0x1800,%cx
    rep stosw
    movw %ax,%ds
    movl $0x2003,0x1000
    movl $0x3003,0x2000
    movl $0x0083,0x3000
    movw %cs,%ax
    movw %ax,%ds
    lgdt (gdtr-_start)
    movl %cr4,%eax
    orl $0x20,%eax
    movl %eax,%cr4
    movl $0x1000,%eax
    movl %eax,%cr3
    movl $0xc0000080,%ecx
    rdmsr
    orl $0x100,%eax
    wrmsr
    movl %cr0,%eax
    orl $0x80000001,%eax
    movl %eax,%cr0
    .byte 0x66,0xea
    .long run
    .word 8
.balign 8
gdt:
    .quad 0
    // GDT is in ROM. Pre-set Accessed so WHPX does not attempt a write.
    .quad 0x00af9b000000ffff
    .quad 0x00cf93000000ffff
gdtr:
    .word gdtr-gdt-1
    .long gdt
.code64
run:
    movw $16,%ax
    movw %ax,%ds
    movw %ax,%es
    movw %ax,%ss
    movl $PASSES,%r8d
    movl $0x100000,%esi
    movb $0x51,%al
    outb %al,$0xe9
pass:
    xorl %eax,%eax
    movl %esi,%edi
    movl $16384,%ecx
    rep stosl
    movl $ROUNDS,%ecx
    movl $123,%eax
.balign 16
work:
    movzwl %cx,%edx
    andl $16383,%edx
    imull $1664525,%eax,%eax
    addl (%rsi,%rdx,4),%eax
    roll $7,%eax
    xorl %ecx,%eax
    movl %eax,(%rsi,%rdx,4)
    decl %ecx
    jnz work
    .rept 4
    outb %al,$0xe9
    shrl $8,%eax
    .endr
    decl %r8d
    jnz pass
idle:
    hlt
    jmp idle
.org 0xfff0
    .byte 0xea
    .word 0,0xf000
.org 0x10000
#elif defined(__aarch64__)
_start:
    mov x10,#0x09000000
    mov x11,#0x42000000
    mov w8,#PASSES
    mov w5,#0x51
    strb w5,[x10]
    movz w3,#(1664525 & 65535)
    movk w3,#(1664525 >> 16),lsl #16
pass:
    mov x9,#16384
    mov x12,x11
clear:
    str wzr,[x12],#4
    subs x9,x9,#1
    b.ne clear
    movz w1,#(ROUNDS & 65535)
    movk w1,#(ROUNDS >> 16),lsl #16
    mov w0,#123
.balign 16
work:
    and w2,w1,#16383
    ldr w4,[x11,x2,lsl #2]
    madd w0,w0,w3,w4
    ror w0,w0,#25
    eor w0,w0,w1
    str w0,[x11,x2,lsl #2]
    subs w1,w1,#1
    b.ne work
    .rept 4
    strb w0,[x10]
    lsr w0,w0,#8
    .endr
    subs w8,w8,#1
    b.ne pass
idle:
    wfi
    b idle
#else
#error Use x86-64 or arm64
#endif
