## godbg> vars：打印包级变量

变量除了在栈上，还有一大类在包的静态数据区。`vars [regexp]` 用来列出当前编译单元（通常是当前函数所属包）里的包级变量。

### 实现目标

- 只列当前 PC 所在编译单元的直接变量 DIE，避免把 runtime 成百上千个内部全局变量全部刷出来；
- 支持可选正则过滤（如 `vars ^main\.`）；
- 输出 `name = value`，值的渲染复用 `fillVariableValue`。

### 关键实现

`pkg/dwarf/reader.go` 的 `GlobalVariablesInPC(rangesData, pc)` 先遍历 CU，用 `cuCoversPC` 判断哪个 CU 覆盖当前 PC（支持 `low_pc/high_pc` 与 `.debug_ranges` 两种形式），然后从 CU 的直接子级中收集 `DW_TAG_variable`，遇到子程序的 children 用 `SkipChildren` 跳过，确保函数局部变量不会混进来。

`pkg/proc/variables.go` 的 `ListPackageVariables(pattern)`：

1. 编译可选正则；
2. 用 `variableContext` 取当前 PC；
3. 从 `GlobalVariablesInPC` 取 DIE；
4. 逐个 `evalEntryVariable`，按名字过滤；
5. 对同名 DIE 去重。

与 `print main.arr` 一样，包级变量的 DIE 名通常带包前缀（`main.arr`），所以 `vars` 输出也是带包名的全名。9.2.11 中解析 `runtime.firstmoduledata` 用的 `FindGlobalVariable` 与此处的“当前 CU 全局变量”查询是两条不同的检索路径：前者按名字跨 CU，后者按 PC 限定作用域。

### 示例

```text
godbg> break main.compute
godbg> continue
godbg> vars ^main\.
main.arr = [10 20 30]
main.s = "hello"
main.pt = {X: 1, Y: 2}
main.ptr = 0x...
```

`testdata/script/ch9.2.50.txt` 验证 `main.arr` 与 `main.pt`。没有匹配项时是正常的空结果；正则写错会返回 `invalid regexp`。

### 能力边界

- 仅列 CU 的直接子级，不处理嵌套 namespace（Go 正常不会生成）与内联函数内的静态变量；
- 若变量在当前位置不可定位（如仅存在于某个未覆盖该 PC 的 CU），会被跳过；`print` 的按名查找仍可能通过跨 CU 搜索找到它；
- 值渲染复用当前类型模型，复合类型的显示边界见 9.2.36。
