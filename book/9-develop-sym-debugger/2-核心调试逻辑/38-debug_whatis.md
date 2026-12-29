## godbg> whatis：查看表达式类型

`whatis <expr>` 打印表达式或类型名的类型。例如 `whatis x` 输出 `int`，`whatis main.Point` 输出 `main.Point`，`whatis Point` 在当前包内也能解析为 `main.Point`。

### 实现目标与实现

入口 `Target.WhatIs`（`pkg/proc/variables.go`）分两条路径：

1. 先调用 `EvalExpression(expr)`：如果它能在当前调试上下文求出变量/字段/下标/算术表达式，就返回结果的 `Value.Type.String()`；
2. 若表达式求值失败，再把 `expr` 当作类型名，调用 `findNamedType`。`findNamedType` 先精确查找；对于不带包的短名（如 `Point`），再用当前函数名推出包前缀（`main.`）尝试 `main.Point`。

类型名本身不是变量，不能走 `variableLookup`；因此“先用表达式求值，再按类型名查 DIE”是必要顺序。`cmd/debug/whatis.go` 只负责打印服务端返回的类型字符串。

### 示例

```text
godbg> break main.compute
godbg> continue
godbg> next
godbg> next
godbg> whatis x
int
godbg> whatis Point
main.Point
godbg> whatis pt
main.Point
```

`testdata/script/ch9.2.38.txt` 固化 `whatis x -> int`。

### 能力边界

- 表达式的类型判断依赖 9.2.23 的求值器；若表达式语法不被支持，则退回到类型名查找，找不到就报 `type of ... not found`；
- 内联函数中的表达式类型可能与源码视角不同，因为 DWARF 的抽象 origin 解析尚未完整实现；
- 只返回类型名与尺寸模型，不展开字段；展开字段与方法集用 9.2.39 的 `ptype`。
