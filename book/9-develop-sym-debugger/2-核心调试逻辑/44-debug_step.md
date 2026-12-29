## godbg> step（源码级）

`next` 跳过函数调用，`step`（别名 `s`）则要进入被调用函数：执行到源码行发生变化为止。指令级章节里的“step 是一条 CPU 指令”在这里升级为“step 是一行源码”，指令级单步改由 `step-instruction` 承担。

### 实现目标

源码级 `step` 要满足三个条件：

- 停在源码位置真正变化的下一处，而不是同一条语句里的若干条机器指令；
- 如果当前行有函数调用，就进入被调函数；
- 如果停在软件断点上，当前 `int3` 指令不能白白“吃掉”，应执行断点处的原始指令后再继续观察。

### 关键实现

`pkg/proc/source_step.go` 的 `Target.StepLine` 采用指令级单步循环。它先记录当前 `(file, line)`，然后反复执行 `SingleStep`，每次读取 PC、用行号表查源码位置，直到文件或行号发生变化才返回。循环有 1,048,576 步的上限，避免异常目标让调试器无限自旋。

进入调用不需要猜 CALL 指令：`CALL` 执行后 PC 会落在被调函数入口，行号表通常把它映射到被调函数的声明行（例如 `main.add` 的第 8 行），循环立即发现行号变了。之后用户再执行一次 `next`/`step` 就会走到函数体的第一条语句。

与 `next` 相同，起始位置若是断点，必须先 `passOverCurrentBreakpoint`（恢复原指令、退 PC、单步、重新打补丁），再临时摘掉起始断点，以免 Go 序言 morestack 回跳时反复命中。命令结束时通过 `defer` 恢复该物理断点；逻辑断点始终留在断点表里。

在单步循环中，如果某个 `int3` 被单步执行到，`hasPhysicalBreakpoint(pc-1)` 会识别出这是用户断点命中，停止本轮 `step` 并把停止原因报告为 breakpoint。这样单步过程不会越过用户已经设置的断点。

### 示例

```text
godbg> break main.main
godbg> continue
godbg> next
> .../stepping/main.go:18
godbg> next
> .../stepping/main.go:19
godbg> next
> .../stepping/main.go:20
godbg> step
> .../stepping/main.go:8       # 进入 main.add 的声明行
godbg> next
> .../stepping/main.go:9       # return a + b
```

`testdata/script/ch9.2.44.txt` 验证这条路径。原 ch6.12 的指令级示例同步改用 `si`。

### 能力边界

源码级 `step` 以单步指令为代价，遇到长循环时速度会慢于 `next` 的临时断点方案；这是为了保证“进入被调函数”语义的确定性。没有 `.debug_line` 时无法判断行号变化，会一直单步到上限后报错。
