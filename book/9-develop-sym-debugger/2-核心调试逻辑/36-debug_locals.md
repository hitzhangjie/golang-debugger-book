## godbg> locals：打印局部变量

`args` 解决形参，`locals` 解决函数体中的局部变量（包括词法块中的 `for`、`if` 变量）。它和第 9.2.37 的 `vars` 不同：`locals` 只看当前函数作用域，`vars` 看包级全局变量。

### 实现目标与实现

`pkg/proc/variables.go` 的 `ListLocals` 与 `ListArgs` 共用 `listFunctionVariables(false)`。区别只是读取 `FunctionVariables` 返回的 `locals` 列表（`DW_TAG_variable`）。

DWARF 可能在不同 `lexical_block` 中声明同名变量。`ListLocals` 会逐个尝试计算位置表达式；不在当前 PC 位置的变量（如后面分支里的变量）求值失败则跳过。同一个名字若在多个作用域都可见，`appendOrReplaceVar` 按遍历顺序取更靠后的声明（内层词法块覆盖外层），因此最终只输出一条。

Go 编译器也把部分形参放进 `DW_TAG_variable`，例如某些未被 ABI 分配到寄存器的参数；所以 `locals` 输出中可能看到函数参数，这是调试信息的真实分类，不应按变量名硬编码过滤。`args` 与 `locals` 的分界最终来自编译器生成的 DIE 标签，而不是源码的语法类别。

### 示例

```text
godbg> break main.compute
godbg> continue
godbg> next
godbg> next
godbg> locals
x = 11
```

`_fixtures/vars` 的 `compute()` 中 `x := arr[0] + pt.X`，`arr[0]` 为 10、`pt.X` 为 1。`testdata/script/ch9.2.36.txt` 验证结果。

配合 `frame`/`up`/`down` 可以在调用者帧里看局部变量：`Target.Registers` 会用 CFI 合成调用者帧的 `RIP/RSP`，`variableContext` 与 `EvalVariableAddr` 都走这个上下文。若某帧缺少 `.debug_frame`，合成的栈指针不可用，locals 会报告相应错误。

### 能力边界

- 仅当前帧（或 `frame` 选中的帧），不展开内联帧；
- 不支持 map/channel 等复合运行时结构的字典式显示，遇到不支持的类型渲染会按 `Variable.String` 返回地址或明确错误；
- 变量存活范围完全依赖 `.debug_loc`/`.debug_ranges`，无位置信息时不会伪造 0。
