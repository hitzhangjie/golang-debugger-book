## godbg> regs：寄存器视图

6.14 的寄存器命令叫 `pregs`，最终能力矩阵使用更熟悉的 `regs`。`regs` 成为 `pregs` 的别名；实现同时修正为读取“当前调试上下文”的寄存器，而不是固定的事件线程。

### 实现与实现细节

`api.Client` 增加 `CurrentRegs()`；服务端 `Debugger.CurrentRegs` 调用 `proc.Target.Registers()`。后者的优先级是：

1. `thread` 选中的线程；
2. `goroutine` 选中的 goroutine（挂起者用 `g.sched` 合成，运行中者读所在 M 的真实寄存器）；
3. 当前事件线程；
4. 若 `deferred <n>` 选中了 defer 上下文，则在上述结果上覆盖 `Rip/Rsp`。

`cmd/debug/pregs.go` 原先走 `CurrentThread() + ReadRegs(tid)`，现在改为 `Client.CurrentRegs()`，因此执行 `thread 123` 或 `deferred 0` 后 `regs` 与 `bt` 的上下文一致。`CurrentRegs` 经 RPC 传回 `api.Registers`，写寄存器仍由 `setreg` 按线程显式操作，避免把“查看上下文”误当成“写线程”。

### 示例

```text
godbg> break main.main
godbg> continue
godbg> regs
Register    Value
Rip         0x4b1b61
...
godbg> thread 123
godbg> regs
Rip ...                      # 该线程的寄存器
```

`testdata/script/ch9.2.50.txt` 验证别名可用。`pregs` 仍保留为规范名，`regs` 与它完全等价。

### 能力边界

寄存器字段仍是 linux/amd64 的通用寄存器集合（`Rip/Rsp/Rbp/Rax...` 及段寄存器）；x87/AVX 扩展寄存器不在教学版输出中。`setreg` 写入仍在 ch6.16 的整份寄存器快照路径上，不因为 `regs` 的视图增强而改变写语义。
