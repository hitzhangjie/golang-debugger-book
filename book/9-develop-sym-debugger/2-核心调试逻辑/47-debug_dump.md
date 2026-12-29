## godbg> dump：生成 core dump

`godbg core` 读 core；`dump [file]` 负责写核心转储，两者方向相反、格式相同。命令缺省把文件写到 `core.<pid>`。

### 实现目标与实现

命令入口 `cmd/debug/dump.go` 调用 `Client.DumpCore(path)`；服务端 `proc.Target.DumpCore`：

1. 要求目标进程处于停止状态（调试器每次命令开始时都是 all-stop），遍历 `dbp.Threads`，用 `ReadRegister` 读每个线程的寄存器；
2. 读取 `/proc/<pid>/maps`，只保留可读映射，跳过 `[vvar]`/`[vsyscall]` 等不可由 ptrace 读取的内核伪映射；
3. 对每个映射调用 `readMemoryAt` 读完整内容，构造 `DumpSegment{Start, Data, Flags}`；读失败或长度不足的段跳过；
4. 交给 `pkg/proc/core/dump.go` 的 `WriteDump`。

ELF 编码：

- ELF header 为 ELF64 little-endian、`ET_CORE`、`EM_X86_64`；
- 一个 `PT_NOTE`：`NT_PRPSINFO`（pid 在偏移 24）和每个线程一条 `NT_PRSTATUS`（pid 偏移 32、`pr_reg` 偏移 112，27 个 `user_regs_struct` 寄存器）；
- 每个内存映射一条 `PT_LOAD`，`p_filesz=p_memsz=len(Data)`；文件偏移与 `p_vaddr` 对 4096 页同余；
- 先写入临时文件再 `os.Rename` 原子替换，避免留下半写的 core。

### 示例

```text
godbg> break main.main
godbg> continue
godbg> dump /tmp/godbg_dump.core
core dump written to /tmp/godbg_dump.core
```

随后可以：

```text
$ godbg core /tmp/godbg_dump.core _fixtures/vars
core file ... loaded, pid ..., ... thread(s)
```

`testdata/script/ch9.2.47.txt` 覆盖 dump 输出；9.2.34 的 core smoke 用 `scripts/make-smoke-core.sh` 调 dump 生成 core 后重新加载，闭环验证编码与解析一致。

### 能力边界

- 会转储所有成功读取的映射，文件体积可能较大；无 `NT_FILE`、无辅助向量页，不是 Linux 内核 `elf_core_dump` 的逐字节复制；
- 不保存特殊不可读页，dump 后的地址空间中这些页会被忽略；
- 进程必须已停止；在活进程会话中执行 `dump` 即可获得当前停止点快照，但它不会暂停、恢复或持续跟踪目标。
