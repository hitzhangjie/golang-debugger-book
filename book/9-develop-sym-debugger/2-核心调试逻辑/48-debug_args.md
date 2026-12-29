## godbg> args：打印函数实参

`print` 需要逐个点名变量，调试时更常用的是先看当前函数的整个参数列表。`args` 就是这条“批量查看”命令。

### 实现目标

`args` 无参数，读取当前调试上下文中函数的形参并逐行打印 `name = value`。形参不一定是内存对象：Go 的 ABIInternal 在函数入口附近把整型参数放在寄存器里，位置描述可能是 `DW_OP_reg0`/`DW_OP_reg3` 这样的寄存器位置，而不是 `fbreg` 出来的栈地址。实现必须能处理这两类位置。

### 关键实现

#### 1. 收集形参 DIE

`pkg/dwarf/reader.go` 新增 `FunctionVariables(fnName)`，在目标 subprogram 的 DIE 子树中收集 `DW_TAG_formal_parameter` 与 `DW_TAG_variable`。Go 编译器会把未命名返回值也表示为 `DW_TAG_formal_parameter`（名字如 `~r0`，带 `DW_AT_variable_parameter=1`），所以 `args` 的输出会同时看到 `~r0`；这与 runtime 的真实 ABI 一致，不是误打印的局部变量。

#### 2. 逐个求值，跳过当前 PC 不可用的条目

`pkg/proc/variables.go` 的 `ListArgs` 调用 `listFunctionVariables(true)`。它先通过 `variableContext` 取当前上下文的寄存器与 PC，再对每个 DIE 调 `evalEntryVariable`：

- 类型用 `TypeOfEntry` 解析；
- `DW_AT_location` 若为 loclistptr，必须先按 DIE 给出的节内偏移切片再解析（`ParseLoclist(data[offset:], 8)`），不能从 `.debug_loc` 起点重复解析整个节；
- 表达式求值后，若 `OpContext.Pieces` 是单个 `'r'` 寄存器片段，则返回值是寄存器里的值本身，不能当作内存地址去读；
- 否则才按地址调用 `fillVariableValue` 按类型读内存。

位于外层作用域、或当前 PC 已不在其位置范围内的形参，求值会失败并被跳过。`appendOrReplaceVar` 对同名变量按出现顺序覆盖，避免重复打印。

#### 3. 命令

`cmd/debug/args.go` 调 `Client.ListArgs()`，打印列表。RPC 增加 `ListArgsArgs/ListArgsReply`，把 `[]api.Variable` 传回前端。

### 示例

```text
godbg> break main.add
godbg> continue
godbg> args
a = 2
b = 3
~r0 = 0
```

`_fixtures/vars` 的 `main.add(a, b int) int` 中 `a/b` 位于 ABI 参数寄存器，`~r0` 是未命名返回值。`testdata/script/ch9.2.48.txt` 断言 `a = 2`、`b = 3`。

### 能力边界

- 只列当前函数的形参，不展开内联调用；内联帧的参数定位需要额外的 inline frame 支持。
- 浮点寄存器与结构化参数的复合位置 (`DW_OP_piece` 多片段) 不在教学版范围，遇到时会被跳过或给出错误。
- 当前帧由 `frame`/`up`/`down` 选择，选择后 `args` 按所选帧的 CFA 和寄存器求值。
