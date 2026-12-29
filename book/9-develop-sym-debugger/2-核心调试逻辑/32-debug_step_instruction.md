## godbg> step-instruction（si）

源码级 `step` 之外，调试器仍要保留逐条机器指令的能力。godbgv2 把这项能力独立为 `step-instruction`，别名 `si`、`stepi`。

### 实现目标与实现

命令入口在 `cmd/debug/step_instruction.go`。它和 ch6.12 的指令级逻辑一致：

1. 取当前线程与寄存器；
2. 若 `PC-1` 处有软件断点，调用 `Client.RestoreInstruction` 临时恢复原指令、回退 PC，单步一条后再补回断点；
3. 否则直接调用 `Client.Step(tid)` 执行一条指令；
4. 成功时输出 `single step ok, current PC: ...`。

服务端 `Debugger.Step` 调用目标层 `SingleStep`，返回后前端刷新寄存器与 `display` 列表。检查 `RestoreInstruction` 返回 `ErrBreakpointNotExisted` 是正常分支：说明当前不是停在断点上，直接单步即可。

### 示例

```text
godbg> break main.main
godbg> continue
godbg> si
single step ok, current PC: 0x4b1b65
godbg> si
single step ok, current PC: 0x4b1b69
```

`testdata/script/ch9.2.32.txt` 只断言 PC 在推进；具体地址随 Go 版本与 fixture 构建变化。

### 为何单独拆命令

如果 `step` 同时承担“一行源码”和“一条指令”，用户看到命令名就无法预测会停在哪里；delve 也把 `step` 与 `step-instruction` 分开。9.2.01 能力矩阵的最终口径就是：`step`/`next` 是源码级，`si`/`ni` 是指令级。godbgv2 的早期版本把指令级步进命名为 `step`，本小节完成迁移，同时把 ch6.12 的 smoke 改成 `si`。
