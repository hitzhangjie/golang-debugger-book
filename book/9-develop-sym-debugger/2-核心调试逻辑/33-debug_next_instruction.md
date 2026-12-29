## godbg> next-instruction（ni）

`step-instruction` 对每条指令都进入，`next-instruction`（别名 `ni`、`nexti`）则在当前指令是函数调用时跳过整个被调函数，只执行到返回地址。

### 实现目标与实现

入口在 `pkg/proc/source_step.go` 的 `Target.NextInstruction`。

1. 通过 `rewindOverCurrentBreakpoint` 处理“当前停在软件断点上”的情况：恢复断点处的原始指令、把 PC 退到断点地址、暂时摘掉物理 `int3`，命令结束后恢复逻辑断点；
2. 用目标层 `DisassembleSingleInstruction` 解码当前指令；
3. 若指令是 `x86asm.CALL`，把返回地址 `pc + inst.Len` 作为步进类临时断点，`Continue`，命中后清除临时断点；
4. 否则直接 `SingleStep` 一条指令；若单步落在了用户断点上，报告断点停止。

返回地址由指令长度得出，不依赖源码行号或 CFI；这正是指令级语义与源码级 `next` 的区别。如果返回地址本身已有用户断点，就不再叠一个临时断点，`Continue` 会自然停在那个用户断点上。

### 示例

```text
godbg> break *0x4b1b81        # CALL runtime.newproc
godbg> continue
godbg> ni
thread ... status: stopped: trace/breakpoint trap
> .../vars/main.go:28 (pc: 0x4b1b86)
```

`testdata/script/ch9.2.33.txt` 使用 `_fixtures/vars` 的固定 CALL 地址验证；地址来自 go1.24.13 固定工具链的 `-N -l` 构建。

### 能力边界

只对 x86_64 的 `CALL` 指令做跳过处理，适用于 linux/amd64；调用返回后若被调函数不返回（例如 `os.Exit`），命令会随进程结束而结束。间接调用、信号处理与普通单步遵循相同的 ptrace 停止规则。
