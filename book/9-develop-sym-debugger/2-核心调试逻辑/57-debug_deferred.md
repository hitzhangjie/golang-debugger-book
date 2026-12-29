## godbg> deferred：查看 defer 链与切换上下文

Go 程序里 `defer` 会在函数返回前按后进先出执行。`deferred [n [command]]` 用来查看当前 goroutine 的待执行 defer 链，或者暂时切到第 n 个 defer 的调用点执行一条只读命令（例如 `deferred 0 print before`）。

### 实现目标与数据结构

Go 1.24 的 `runtime.g` 有字段 `_defer *_defer`，类型 `runtime._defer` 包含 `heap`、`rangefunc`、`sp`、`pc`、`fn`、`link`、`head`。注意两个字段不能靠普通类型模型解析：

- `link` 是 `*_defer`，指向自身类型，会触发类型解析的环检测；
- `fn` 是 `func()`，其 DWARF 类型不是结构体。

因此 `pkg/dwarf/reader.go` 增加 `StructFieldOffsets`：跳到类型 DIE（沿 `DW_TAG_typedef` 链）并直接读取 `DW_TAG_member` 的 name 与 `DW_AT_data_member_location`，不解析字段类型。这使 `link`/`fn` 偏移仍然来自调试信息，而不是硬编码。

`goroutineFields` 增加 `deferOff/sp/pc/fn/link` 字段偏移；`defersForCurrentGoroutine` 从当前或选中的 goroutine 读取 `g._defer` 指针，沿 `link` 走出最多 256 项，记录 `DeferInfo{Index, Function, PC, SP}`。函数名来自 `d.fn` 指向的 funcval 的第一个字（真实入口 PC），再经 `FuncForPC` 映射；外层可能看到编译器生成的 `main.work.deferwrap1` 包装函数，它才是 runtime 实际调用的入口。

### 在 defer 上下文中执行命令

`SelectDefer(n)` 把选择到的 `pc/sp` 放进 `Target.selDefer`。`contextRegisters()` 在实时寄存器基础上覆盖 `Rip=pc`、`Rsp=sp`，于是：

- `bt` 从 defer 调用点回溯；
- `print`/`locals`/`args` 按该点的 CFA/作用域求值（例如循环中 defer 时已经存在的 `before`）；
- 调用帧相关的 `frame` 也可在这个合成上下文上继续使用。

命令 `deferred <n> <cmd...>` 在服务端选择 defer 后调用 `DebugSession.execute` 执行嵌套调试命令，最后通过 `defer Client.SelectDefer(-1)` 恢复。`resetContext()` 在任何执行/线程/goroutine 切换时清空该选择，防止把旧 defer 上下文带入新停止点。

### 示例

`_fixtures/defer` 在循环中 `defer cleanup(i)`，因此编译器生成 `runtime.deferproc` 链，而不是被开放编码掉：

```text
godbg> break main.go:18
godbg> continue
godbg> deferred
0: main.work.deferwrap1 (pc: 0x4b1f34 sp: 0x...)
1: main.work.deferwrap1 (pc: 0x4b1f34 sp: 0x...)
2: main.work.deferwrap1 (pc: 0x4b1f34 sp: 0x...)
godbg> deferred 0 print before
before = 7 (int)
```

`testdata/script/ch9.2.57.txt` 验证列表与上下文内变量求值。

### 能力边界

- **只覆盖运行时 `_defer` 链**。Go 1.24+ 会对简单 `defer` 做开放编码（open-coded defer），这些记录不在 `g._defer` 链上；它们被编译进当前函数的栈槽，本教学版不解析 deferBits/栈槽布局。
- `fn` 是 `*funcval` 的包装入口，显示名可能是 `deferwrapN`；要展示源码层面的被 defer 函数名需要进一步解包 funcval 闭包环境。
- `deferred` 无参只列出；一次只能选一个 defer 上下文，嵌套命令返回后恢复原上下文，不修改目标进程执行状态。
