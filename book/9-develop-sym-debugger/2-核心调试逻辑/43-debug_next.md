## godbg> next（源码级）

`step` 的指令级语义在指令级调试器里已经够用，但符号级调试器需要回答一个更贴近源码的问题：**执行到当前函数的下一行，并且不要进入这一行调用的函数**。这就是 `next`（别名 `n`）。

### 实现目标

`next` 不应等价于“连续执行很多次 `si` 直到行号变化”：如果当前行调用了耗时函数，这样会跑进被调函数，甚至被它的循环或阻塞系统调用困住。godbgv2 采用源码级调试器的标准做法：

1. 在当前函数中找到所有“不同于当前行”的行号表地址；
2. 在这些地址设置临时断点（`NextBreakpoint`）；
3. `continue` 到下一个命中点；
4. 无论停在哪里，都清除本次创建的临时断点。

这样函数调用会被自然跳过；但如果被调函数里原本就有用户断点，执行仍会停在那里——单步命令不应偷偷越过用户的断点。

### 关键实现

入口在 `pkg/proc/source_step.go` 的 `Target.Next`。先取当前 PC 对应的源码行，然后处理“当前正停在软件断点上”的情况：`int3` 已经执行，PC 指向断点地址 + 1。函数用 `rewindOverCurrentBreakpoint` 恢复断点处原指令、把 PC 退回断点地址并移除物理 `int3`，但保留逻辑断点记录；命令结束前再通过 `restoreLogicalBreakpoint` 把断点补回去。

如果当前指令还没执行就直接 `continue`，会再次命中同一个断点（Go 函数序言中的 morestack 还会重新跳到入口），因此这一步不能省。`Next` 不会先执行当前指令，而是在当前断点暂时“摘掉”之后重新安装行号断点。

行号表来自 `pkg/proc/bininfo.go` 缓存的 `.debug_line`，候选地址必须落在当前函数 `[Entry, End)` 内，且 `(File, Line)` 不同于当前行。若当前行已经是函数最后一条可执行语句，没有后续行候选，就用 `ReturnAddress`（CFA-8）作为落点；这与 `stepout` 共用返回地址计算。

最后，`clearTemporaryBreakpoints` 逐个删除本次临时断点。`ClearBreakpoint` 会回退停在断点上的线程 PC 并恢复原始指令，所以命令结束时用户看到的 PC 正好落在新行上。若遇到用户断点，返回的是用户断点的停止信息，临时断点仍会被清理。

### 命令与示例

`cmd/debug/next.go` 只负责调用 `Client.Next()` 并用 `reportStop` 打印停止位置。`_fixtures/stepping` 的验证序列：

```text
godbg> break main.main
godbg> continue
godbg> next
> .../stepping/main.go:18
godbg> next
> .../stepping/main.go:19
godbg> next
> .../stepping/main.go:20
godbg> next
> .../stepping/main.go:21
```

第 20 行是 `z := add(x, y)`，一次 `next` 直接跳到 `if` 所在行，没有进入 `main.add`。这个场景由 `testdata/script/ch9.2.43.txt` 固化。

### 能力边界

- 依赖 `.debug_line` 与 `.debug_frame`（函数末尾取返回地址时）；缺少调试信息的二进制定位会失败并返回错误。
- 只作用于当前事件线程的当前函数。若临时断点命中了用户断点，按该断点停住，不自动越过。
- `next` 不是事务式的：它临时修改代码字节，若目标进程崩溃或被杀，会话随之结束，残余的 `int3` 不会影响已退出进程。
