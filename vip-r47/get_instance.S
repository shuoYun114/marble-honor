// r46-compat libiAwareVipSched.so: GetInstance() 已持锁，x20 指向 fd，实例指针为空。
// 仅取 0x40cc..0x4103 与 0x4128..0x414f；其他地址为原始库的符号位置。
.text
.org 0xbbe
node_path:
.org 0x40cc
    ldr w8, [x20]
    cmn w8, #1
    b.lt backoff
    b.gt allocate
    adr x0, node_path
    mov w1, #0x80000
    bl open_plt
    str w0, [x20]
    tbnz w0, #31, failed
allocate:
    mov w0, #1
    bl new_plt
    mov x19, x0
    bl constructor_plt
    str x19, [x20, #48]
.org 0x4128
failed:
    bl errno_plt
    ldr w19, [x0]
    cmp w19, #2
    b.ne log_failure
    // -1 允许重试。仅 ENOENT 进入 -257..-2，跳过 256 次探测。
    mov w8, #-257
    str w8, [x20]
    b log_failure
backoff:
    add w8, w8, #1
    str w8, [x20]
    b unlock
.org 0x4150
log_failure:
.org 0x4180
unlock:
.org 0x4740
constructor_plt:
.org 0x4780
errno_plt:
.org 0x4790
new_plt:
.org 0x4800
open_plt:
