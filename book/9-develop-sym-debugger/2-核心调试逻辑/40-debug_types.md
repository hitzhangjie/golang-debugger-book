## godbg> types：打印类型列表

`types [regexp]` 列出调试信息中带名字的类型 DIE，支持正则过滤。它常用于确认 `whatis`/`ptype` 应使用的全名（例如 `main.Point` 而不是 `Point`）。

### 实现目标与实现

`pkg/dwarf/reader.go` 的 `TypeEntries()` 遍历每个编译单元，收集 `isTypeTag` 且 `DW_AT_name` 非空的条目。`pkg/proc/variables.go` 的 `ListTypes(pattern)`：

- 编译可选正则；
- 去重名称并排序；
- 返回 `[]string` 给前端，`cmd/debug/types.go` 逐行输出。

因为 Go 程序会链接大量 runtime 类型，不带过滤的 `types` 输出很长；命令的可选参数就是为此设计的。`testdata/script/ch9.2.40.txt` 使用 `types ^main\.` 只列出用户包的类型。

### 示例

```text
godbg> types ^main\.
main.Point
```

### 能力边界

- 只列 ELF/DWARF 中存在的类型，不包含编译器已消除、未实例化的泛型类型；
- 名称去重后只按字符串保留，不能区分不同包中的同名类型（它们全名本来不同）；
- `types` 只打印名字，不替代 `ptype` 的字段详情；`libraries` 是本书明确不实现的命令。
