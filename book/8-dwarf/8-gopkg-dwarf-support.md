## 从标准库到自研：godbgv2 的 DWARF 解析库

8.7 用标准库读了一遍 DWARF：`debug/dwarf` 能读 `.debug_info`、`.debug_line`，但对 `.debug_frame`、`.debug_loc`、位置表达式、类型语义等能力覆盖不完整。到了写符号级调试器时，我们会反复遇到这些缺口：要按名字查函数和变量、要把 `DW_AT_location` 求值成地址、要从 PC 反查源码行、要根据 CFI 展开调用栈。

这一节直接看 godbgv2 自己怎么解决这些缺口：`pkg/dwarf` 在标准库之上补了哪些层，各文件负责什么，核心数据结构之间是什么关系。实现上以 DWARF v4 标准章节为依据；设计时也参考过 Go 生态里已有的 DWARF 实现思路，但 godbgv2 不依赖第三方 DWARF 库。

### 为什么还要自研

先明确一个容易误解的点：**godbgv2 的 `pkg/dwarf` 没有抛弃标准库。**

- ELF 文件、节区（`.debug_info`、`.debug_line`、`.debug_frame` 等）的打开与读取仍然用 `debug/elf`，但这一步发生在 `pkg/proc` 和测试里；`pkg/dwarf` 生产代码本身只 import `debug/dwarf`；
- `.debug_info` 中的编译单元、DIE 流、缩写表、属性原始值解码仍然用 `debug/dwarf.Data` 和 `debug/dwarf.Reader`；
- godbgv2 自研的是标准库没有提供、或者只提供了半套的“语义层”和独立解析器：
  - 按名字/地址查找 DIE，并把 DIE 解析成类型模型；
  - `DW_OP_*` 位置表达式求值和 `.debug_loc` 位置列表解析；
  - `.debug_line` 行号表状态机，以及 PC↔源码行双向转换；
  - `.debug_frame` 的 CFI/CFA 规则解析；
  - `.debug_aranges`、压缩节解压等辅助能力；
  - 后续第9章还会用到 `.debug_ranges` 的地址区间解析。

这样分层的好处是：标准库负责“把节字节读出来、把 DIE 流解码出来”，`pkg/dwarf` 负责“把调试信息解释成调试器能直接查询的结构”。第9章的 `pkg/proc` 再在 `pkg/dwarf` 之上接入运行时寄存器、内存、线程和断点。

### 职责边界

下面这张图是 godbgv2 里与 DWARF 解析相关的包依赖关系：

![godbgv2 pkg/dwarf 包依赖](assets/pkg-dwarf-modules.png)

图的 PlantUML 源码在 `assets/pkg-dwarf-modules.puml`：

```plantuml
@startuml
skinparam packageStyle rectangle
skinparam shadowing false
left to right direction

package "godbgv2" {
  [pkg/service/debugger] as service
  [pkg/proc] as proc
  [pkg/dwarf] as pkgdwarf
  [pkg/locspec] as locspec
}

package "Go standard library" {
  [debug/elf] as elf
  [debug/dwarf] as stddwarf
}

service --> proc
proc --> pkgdwarf
proc --> locspec
proc --> elf
proc --> stddwarf
pkgdwarf --> stddwarf : Data / Entry / Reader
@enduml
```

其中：

- `pkg/service/debugger` 在服务层持有调试会话并调用 `pkg/proc`；`cmd` 只负责命令行和展示，不解析 DWARF；
- `pkg/proc` 持有 `BinaryInfo`，负责打开 ELF、缓存行号表/帧表、把寄存器/内存上下文交给 DWARF 求值器；
- `pkg/dwarf` 处理的是“section 字节 → 结构化调试信息”，不依赖正在运行的进程；
- `pkg/locspec` 负责用户输入的位置描述（函数名、`file:line`、`*addr` 等），与 DWARF 解析解耦；
- `debug/elf` 负责 ELF/节区读取；`debug/dwarf` 负责 `.debug_info` 的 DIE 流和属性原始值解码。

### 文件与职责

`pkg/dwarf` 不是照搬某个第三方库，而是按职责拆成几块，每个文件对应 DWARF 的一个概念：

| 文件 | 主要内容 | 对应 tag |
|---|---|---|
| `doc.go` | 包说明、DWARF v4 章节索引和净室声明 | `ch8.4.1` 起 |
| `reader.go` | `Reader`：编译单元、函数、变量、类型查询；DIE 遍历和地址范围判断 | `ch8.4.1` / `ch8.4.3` |
| `type.go` | 类型模型：`Type`、`BasicType`、`PointerType`、`StructType`、`ArrayType` | `ch8.4.1` |
| `op.go` / `opcodes.go` | `DW_OP_*` 栈机求值，`OpContext`，操作码名称 | `ch8.4.2` |
| `loclist.go` | `.debug_loc` 位置列表解析与按 PC 查条目 | `ch8.4.2` |
| `leb128.go` | ULEB128/SLEB128 编解码 | `ch8.4.4` |
| `section.go` | `.debug_aranges` 解析，SHF_COMPRESSED/`.zdebug` 解压 | `ch8.5.1` / `ch8.5.6` |
| `line.go` | `.debug_line` 行号表状态机，`LineForPC`/`LineToPC` 查询 | `ch8.5.2` 起 |
| `frame.go` | `.debug_frame` CFI 状态机，`FDE`/`CfaRule`/`FrameTable` | `ch8.5.3` |
| `ranges.go` | `.debug_ranges` 地址区间解析（`RangesEntry`/`ParseRangesAt`），后续第9章使用 | `ch9.2.23` |

测试文件和实现放在同一个包里：`reader_test.go`、`op_test.go`、`loclist_test.go`、`leb128_test.go`、`section_test.go`、`section_compress_test.go`、`line_test.go`、`frame_test.go`，以及端到端走读示例 `walkthrough_test.go`。后面 8.9 会直接使用这些测试和示例。

### 核心数据结构

`pkg/dwarf` 的核心类型可以分成三组：DIE 查询、位置求值、表结构。

![godbgv2 pkg/dwarf 核心数据结构](assets/pkg-dwarf-classes.png)

图的 PlantUML 源码在 `assets/pkg-dwarf-classes.puml`：

```plantuml
@startuml
skinparam classAttributeIconSize 0
skinparam shadowing false

class "Reader" as Reader {
  - d *stddwarf.Data
  + CompileUnits()
  + FindFunction(name)
  + FindVariable(fn, name)
  + FindType(name)
  + TypeFromDIE(entry)
  + TypeOfEntry(entry)
  + Subprograms()
  + InlinedSubroutines(fn)
}

interface Type {
  + String()
  + Size()
}

class BasicType
class PointerType
class StructType
class StructField
class ArrayType

class LineTable {
  + LineForPC(pc)
  + LineToPC(file, line)
  + Rows()
}
class LineEntry

class FrameTable {
  + FDEForPC(pc)
  + CFAForPC(pc)
}
class FDE
class CfaRule

class Loclist {
  + EntryFor(addr)
  + Entries()
}
class LoclistEntry

class OpContext {
  + Eval(expr)
  + Regs
  + Mem
  + CFA
  + Pieces
}
class Piece

Reader ..> Type : parses DIE type
Type <|.. BasicType
Type <|.. PointerType
Type <|.. StructType
Type <|.. ArrayType
StructType *-- StructField
StructField --> Type
PointerType --> Type
ArrayType --> Type

LineTable *-- LineEntry
FrameTable *-- FDE
FDE --> CfaRule
Loclist *-- LoclistEntry
OpContext ..> LoclistEntry : Eval(entry.Expr)
OpContext *-- Piece
@enduml
```

图中只列出核心类型，`RangeEntry`、`RangesEntry` 等辅助类型见上面的文件职责表。

几个关键关系：

- `Reader` 包着标准库解析出的 `*stddwarf.Data`。进入 `Reader` 的入口是 `NewReader`，它只负责“在 DIE 树上做语义查询”，不负责 ELF 读取；
- `Type` 是 godbgv2 自定义的类型模型，包含基本类型、指针、结构体、数组四种；`TypeFromDIE` 通过 `DW_AT_type` 引用的 DIE offset 递归解析，并用 `seen` 集合跟踪已访问的 DIE，避免自引用类型造成无限递归；
- `LineTable`、`FrameTable`、`Loclist` 都是由原始 `.debug_*` 节字节解析出来的表，查询时不再访问 ELF；
- `OpContext` 是位置表达式的求值上下文。表达式本身是静态的，但求值需要运行时寄存器、内存和 CFA，这些由第9章的 `pkg/proc` 准备好后传进来。

### 一次调试查询如何穿过 `pkg/dwarf`

举几条第9章里会实际发生的查询链：

- **查函数**：`pkg/proc` 调 `dwarf.NewReader(bi.DWARF()).FindFunction("main.main")`。`FindFunction` 遍历 DIE 树，按 `DW_TAG_subprogram` 和 `DW_AT_name` 找匹配项；`*stddwarf.Entry` 返回后，`pkg/proc` 再根据 `EntryRange` 取入口地址和范围；
- **查局部变量和类型**：`FindVariable("main.main", "i")` 找到 `DW_TAG_variable`，`TypeOfEntry` 沿 `DW_AT_type` 解析出 `int`，后续打印时再用变量 DIE 的 `DW_AT_location` 求地址；
- **查全局变量**：`FindGlobalVariableInPC` 先判断 PC 属于哪个编译单元，再在该 CU 中找包级变量，避免不同包的全局变量重名；
- **求变量位置**：`pkg/proc/variables.go` 取 `.debug_loc` 数据，调 `ParseLoclist`，再根据 PC 找到 `LoclistEntry`，最后构造带寄存器/内存/CFA 的 `OpContext` 并调用 `Eval` 执行 `DW_OP_*` 表达式；
- **查源码位置**：`BinaryInfo.LineTable()` 调 `ParseLine`；`LineForPC` 负责 PC→源码行（`list`、栈帧显示），`LineToPC` 负责 `file:line`→地址（断点位置解析、`SourceList`）；
- **展开调用栈**：`BinaryInfo.FrameTable()` 调 `ParseFrame`，`CFAForPC` 给出当前 PC 的 CFA 规则；`pkg/proc` 再结合栈内存和返回地址逐帧回溯。

这条分工线就是第8章和第9章的边界：第8章解释“DWARF 如何被读成表/类型/表达式”，第9章解释“调试器如何用这些表实现命令”。

### 实现范围与设计取舍

godbgv2 的 `pkg/dwarf` 围绕本书示例和第9章调试器的需要组织：

- 负责读取，不负责生成 DWARF（生成过程在 8.6 已经讲完，代码在 Go 编译器中）；
- 类型模型覆盖 `BasicType`/`PointerType`/`StructType`/`ArrayType`，支持字段偏移解析与环检测，服务 `print`/`ptype` 等命令；
- 位置表达式覆盖常用 `DW_OP_*` 指令，并用 `Pieces` 记录 `DW_OP_piece` 片段；
- CFI 解析围绕 `CfaRule` 和 FDE 展开，直接服务调用栈展开；
- `.debug_aranges` 有独立解析器，但 Go 二进制通常没有这个节，Go 运行时和 `debug/gosym` 更多使用 `pclntab`；
- 压缩节解压辅助函数用于处理原始 section 字节；在正常 ELF 读取路径中，`debug/elf.Section.Data()` 已经会处理 `SHF_COMPRESSED`/`.zdebug`，调用方不需要重复解压。

godbgv2 的 `pkg/dwarf` 按 DWARF 标准自研，设计时参考过 Go 生态里已有实现的思路，但代码不依赖也不复制第三方 DWARF 库。阅读本章时，重点看它如何把 DWARF 概念映射成 Go 代码；如果要在自己的项目里处理全部 DWARF 特性，可以直接使用标准库 `debug/dwarf` 或成熟的开源实现。

### 本节小结

- `pkg/dwarf` 是“标准库负责读原始数据，自研负责解释语义”的分层，不是另起炉灶重写 ELF/DIE 基础层；
- 它的文件按 DWARF 概念划分：DIE/类型、位置表达式、行号表、CFI、aranges/压缩；
- `Reader` 把 DIE 流变成可按名称查询的函数/变量/类型，`OpContext` 把位置表达式变成可求值的地址，`LineTable`/`FrameTable` 把行号表和 CFI 变成可直接查询的规则；
- 具体怎么用这些 API，下一节 8.9 会拿 godbgv2 的真实测试和 walkthrough 一步步走一遍。
