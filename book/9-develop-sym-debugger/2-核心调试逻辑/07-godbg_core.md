## Core：从内核转储到符号级只读调试

### 实现目标：`godbg core <corefile> <executable>`

core 文件是进程在某一时刻的内存与寄存器快照。它不一定是崩溃时才生成：`gcore <pid>` 也能在不结束进程的情况下取一份快照。对调试器来说，core 是只读的目标——可以看寄存器、内存、调用栈、源码和变量，不能继续执行、设置断点或改写状态。

godbgv2 的 core 工作分成三段：

- **9.2.07（本节）**：解析 ELF core 的后端基础——PT_LOAD、NT_PRSTATUS、NT_PRPSINFO，以及接入符号层所需的寄存器与内存读取接口。
- **9.2.34**：顶层 `godbg core` 命令与只读会话接入，复用 `bt`/`regs`/`print`/`list`/`vars`/`frame`。
- **9.2.47**：反向的 `dump` 命令，从当前停止的活进程写出同样格式的 core。

### 基础知识

#### core 包含哪些信息

ELF core 的详细结构见附录 [12.17 扩展阅读：ELF 核心转储文件剖析](../../12-appendix/93-anatomy-of-elf-core-file.md)，这里只保留调试器关心的部分：

1. ELF 头：`ET_CORE`、`EM_X86_64` 等标识；
2. 程序头表：`PT_NOTE`（NT_PRSTATUS/NT_PRPSINFO/NT_FILE）与若干 `PT_LOAD`（内存映射）；
3. 内存镜像：代码、数据、堆、栈等可转储区域；
4. 寄存器状态：每个线程的 NT_PRSTATUS 保存通用寄存器（教学版关注 27 个 64 位 `user_regs_struct` 字段）；
5. 其他进程信息：pid、信号、命令行、环境变量等。

调试器读取这些信息后重建停止现场；Godbgv2 的符号解析仍来自配套可执行文件，core 只提供“运行时内存和寄存器”。

#### core 文件如何生成

##### Linux 内核生成

当程序收到 SIGSEGV、SIGABRT、SIGFPE、SIGILL、SIGBUS 等信号且 core dump 限制允许时，内核会代为生成 core：

1. 检查 `ulimit -c` 与 `/proc/sys/kernel/core_pattern`；
2. 暂停进程的所有线程；
3. 收集内存映射与各线程寄存器、信号信息；
4. 按 core_pattern 命名写文件并终止进程。

常用格式控制符：`%p`（pid）、`%u`（uid）、`%g`（gid）、`%s`（信号号）、`%t`（时间戳）、`%h`（主机名）、`%e`（可执行文件名）。例如：

```bash
ulimit -c unlimited
echo "/tmp/core-%e-%p-%t" > /proc/sys/kernel/core_pattern
```

注意 Go 程序运行时可能自行捕获 SIGSEGV/SIGFPE 并打印 panic。想得到 core，常用 `GOTRACEBACK=crash` 让运行时重新触发致命信号；仅 `panic` 不一定会生成 core。

##### 自定义工具生成

gdb 的 `gcore`、godbgv2 的 `dump` 走另一条路：先让目标停止在已知状态，再通过 `ptrace` 读取 `/proc/<pid>/maps` 列出的内存、读取各线程寄存器，并自行组织 ELF core。这样不必真的“打崩”进程，也便于在调试会话里随时保存现场。godbgv2 的生成算法见 9.2.47。

### godbgv2 的后端解析

`pkg/proc/core/core.go` 是 core 的只读解析器：

- `OpenCore(path)` 用 `debug/elf` 打开文件，检查 `ET_CORE`，收集所有 `PT_LOAD` 与 `PT_NOTE`；
- `parseNoteBytes` 解析 note 头（namesz/descsz/type/CORE 名称）和 4 字节对齐的 desc；
- NT_PRSTATUS：`pr_pid` 在偏移 32，`pr_reg` 在偏移 112，按 `user_regs_struct` 顺序读出 27 个寄存器（r15…rip…gs）；
- NT_PRPSINFO：`pr_pid` 在偏移 24；
- `ReadMemory` 按 PT_LOAD 的 `vaddr/filesz` 读取，允许跨相邻段拼接；
- `Registers(tid)` 返回该线程的寄存器快照。

这些解析结果在 `pkg/proc/target.go` 的 `NewCoreTarget(executable, corefile)` 中连接到符号层：`Target` 同时持有可执行文件的 `BinaryInfo` 与 core 的 `CoreFile`。内存读取统一走 `readMemoryAt`（实时模式调用 ptrace，core 模式读取内存镜像），寄存器由 `ReadRegs` 从 NT_PRSTATUS 取，反汇编从内存镜像读字节后交给目标层的纯反汇编函数。

为了让 core 与实时调试复用同一套 `bt`/`print`/`vars`，`Target.Registers`、`Target.Threads`、`Target.SelectThread` 等路径都增加了 core 分支；`pkg/service/debugger` 通过 `Debugger.OpenCore` 创建会话并在 `Kill`/`Detach` 时关闭文件句柄。写操作的护栏与命令接入细节放在 9.2.34。

### 验证

`pkg/proc/core` 的单元测试覆盖 PT_LOAD/NT_PRSTATUS/NT_PRPSINFO 与内存读取；`testdata/script/ch9.2.34.txt` 以 `dump` 生成一份真实 core 后重新加载，验证 `threads`/`bt`/`regs`。本地也可直接：

```bash
godbg core /tmp/godbg_dump.core _fixtures/vars
```

### 能力边界

- 解析器针对 linux/amd64、ELF64 little-endian；NT_FILE 尚未用于 PIE 加载基址重定位；
- 只保证本教学版 `dump` 生成的 layout 与 Linux 内核标准 core 的共同子集（PT_LOAD、NT_PRSTATUS、NT_PRPSINFO）；浮点/SIMD 寄存器与扩展 note 不在解析范围；
- core 是只读快照，`continue`/`break`/`set` 等命令必须在 9.2.34 的护栏处明确拒绝。
