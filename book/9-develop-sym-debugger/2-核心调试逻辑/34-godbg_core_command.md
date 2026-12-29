## godbg core：接通只读调试会话

9.2.07 完成了 core 文件的后端解析，但顶层 `godbg core <corefile> <executable>` 当时仍是返回错误信息的桩。本小节把剩下的“最后一公里”接通：让 core 真正复用整套符号层与调试命令。

### 实现目标

core 是进程停止时的内存与寄存器快照，不是活进程。读 core 时应当具备：

- 能读取 PT_LOAD 内存镜像、NT_PRSTATUS 寄存器、NT_PRPSINFO 中的 pid 与线程列表；
- 能复用 `bt`、`regs`、`vars`、`print`、`list`、`disass`、`frame`、`threads` 等只读命令；
- 对 `continue`、`break`、`set`、`step` 等写/执行类命令给出明确错误，而不是空指针崩溃或静默成功。

### 关键实现

#### 1. core 后端

`pkg/proc/core/core.go` 解析 ELF64 little-endian core。`parseNoteBytes` 读取 `NT_PRSTATUS` 的 `pr_pid`（偏移 32）与 `pr_reg`（偏移 112，27 个 64 位寄存器，顺序同 `user_regs_struct`），`NT_PRPSINFO` 的 `pr_pid`（偏移 24）。`ReadMemory` 现在允许一次读取跨越多个相邻 PT_LOAD：栈上字符串、切片经常跨页，旧版“必须完整落在一个段里”的实现会把大量 normal 命令打回错误。

#### 2. 同一个符号层，两种目标

`proc.Target` 增加互斥的 `coreFile` 与 `coreTid` 字段，`NewCoreTarget(executable, corefile)` 解析可执行文件的 ELF/DWARF 并打开 core。内存读取统一走 `readMemoryAt`：实时模式调 ptrace，core 模式读内存镜像；寄存器读取同样分流。`Target.ReadMemory`、`ReadRegs`、`Disassemble` 在 core 模式分别读镜像、读 NT_PRSTATUS、反汇编内存镜像。

`cmd/core.go` 调用新增的 `Client.OpenCore`，服务端 `Debugger.OpenCore` 创建 core 目标并返回 `CoreInfo{PID, Threads}`；会话退出时 `Cleanup` 按 `KindCore` 分支关闭 core 文件。RPC 新增 `OpenCore` 方法，headless/remote 同一契约也自动具备该入口。

#### 3. 只读护栏

`Debugger` 对写操作调用 `requireLive`：core 目标上 `CreateBreakpoint`、`Step`、`Continue`、`SetVariable` 写路径等返回 `operation is not available for a core file`。`DisassembleWithBreakpointCleared` 在 core 上退化为普通反汇编。`frame`/`up`/`down`、`deferred` 等依赖实时状态的命令会按各自路径处理或报错。

### 示例

```text
$ godbg core /tmp/crash.core ./debuggee
core file /tmp/crash.core loaded, pid 4242, 3 thread(s)
godbg> threads
* Thread 4242 at 0x... main.main ...
godbg> bt
0: main.main() ... (pc: ...)
1: runtime.main() ...
godbg> vars ^main\.
main.arr = [10 20 30]
godbg> continue
operation is not available for a core file (read-only snapshot)
```

`testdata/script/ch9.2.34.txt` 先用调试器的 `dump` 命令生成一份合法 core，再以 `@core` 模式打开它，验证 `threads`、`bt`、`regs`。

### 与 dump 的关系

9.2.07 只读解析；9.2.47 的 `dump` 做反向编码；本小节把读路径接到命令层。三者形成闭环：活进程停止状态 → ELF core → 只读符号级调试。写操作的护栏是核心安全设计，不能为了让同一会话“什么都能敲”而绕过。

### 能力边界

- 当前假定可执行文件为 ET_EXEC（默认 Go 构建）或非 PIE 场景，PIE core 的加载基址重定位尚未做完整；ELF core 必须带 `NT_PRPSINFO`/`NT_PRSTATUS`。
- 不生成 `NT_FILE`；跨设备/动态库的映射以 core 内实际存在的 PT_LOAD 为准。
- core 模式不运行 goroutine 发现与实时调度相关命令；`bt`/`regs` 以 core 记录的线程寄存器为上下文。
