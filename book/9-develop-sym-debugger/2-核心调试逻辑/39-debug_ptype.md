## godbg> ptype：查看类型详情

`whatis` 回答“是什么类型”，`ptype <expr>`（兼容旧别名 `ptypes`）进一步回答“这个类型长什么样”：大小、字段名与偏移，以及能从函数符号表推断出的方法集。

### 实现目标与实现

`pkg/proc/variables.go` 的 `PType` 先尝试 `EvalExpression`，失败则用 `findNamedType` 解析类型名；两者最终都变成 `dwarf.Type`，交给 `describeType`。

`describeType` 现在的类型模型包含 `BasicType`、`PointerType`、`StructType`、`ArrayType`，对结构体输出：

```text
type main.Point (16 bytes) struct {
  X int (offset 0)
  Y int (offset 8)
}
```

方法集查找在 `methodsOfType`：遍历 `ListFunctions()` 的函数名，匹配 `pkg.(Type).Method` 或 `pkg.(*Type).Method` 形式，把末尾方法名列出。该做法不依赖额外的 Go 反射信息，只用 DWARF 中的函数 DIE 命名约定；它列出的是符号存在的方法，不区分接收者是否指针（类型详情中会保留“可从名字看出”的原始形式）。

命令入口 `cmd/debug/ptypes.go` 把命令名改为 `ptype`，保留 `ptypes` 作为兼容别名。之前该文件是“打印 TODO”的桩；现在它调用 `Client.PType` 并返回结果。

### 示例

```text
godbg> break main.compute
godbg> continue
godbg> ptype Point
type main.Point (16 bytes) struct {
  X int (offset 0)
  Y int (offset 8)
}
```

`testdata/script/ch9.2.39.txt` 验证短类型名解析与字段输出。

### 能力边界

- 类型模型没有完整覆盖 map/interface/channel/func；这些类型在 `describeType` 中只能显示外层名字与大小，字段展开会返回“unsupported type”或省略；
- 方法集靠符号名启发式发现，无法显示接口满足关系、方法签名与泛型实例化名称；
- `ptype` 只读，不修改目标进程状态。
