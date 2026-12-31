## DWARF解析与对照实验

8.8 介绍了 godbgv2 的 `pkg/dwarf` 如何分层：标准库负责读取 ELF 和 DIE 流，`pkg/dwarf` 负责把 DWARF 数据解释成类型、位置、行号表和 CFI 规则。这一节直接用 godbgv2 自己的测试和 walkthrough，把“从 ELF 到调试信息”的链路走一遍。

本节所有代码都来自 godbgv2 当前 master 的 `pkg/dwarf` 测试；需要复现时先构建 fixtures：

```bash
cd godbgv2
make fixtures
go test -v ./pkg/dwarf
```

测试用的调试目标是 `_fixtures/loop` 等示例程序，测试代码直接打开这些 ELF 文件，读取 `.debug_info`、`.debug_line`、`.debug_frame` 等节。

### 实验准备：打开 ELF 和 DWARF 数据

`pkg/dwarf` 的测试不会自己解析 ELF，而是复用标准库 `debug/elf` 打开文件，再用 `debug/dwarf` 拿到 DWARF 数据。`reader_test.go` 里的 `openLoop` 是几个实验共用的入口：

```go
// pkg/dwarf/reader_test.go:10-27
func openLoop(t *testing.T) (*Reader, func()) {
	t.Helper()
	bin := "../../_fixtures/loop"
	if _, err := exec.LookPath(bin); err != nil {
		t.Skipf("fixture %s not built, run `make fixtures` first", bin)
	}

	f, err := elf.Open(bin)
	if err != nil {
		t.Fatalf("elf open error: %v", err)
	}
	d, err := f.DWARF()
	if err != nil {
		f.Close()
		t.Fatalf("dwarf error: %v", err)
	}
	return NewReader(d), func() { f.Close() }
}
```

这里能看清 `pkg/dwarf` 的边界：

- `elf.Open` 和 `f.DWARF()` 来自标准库，负责 ELF 节读取、压缩节处理、`.debug_info` 解析；
- `NewReader(d)` 是 godbgv2 的 `pkg/dwarf.Reader`，它接收标准库已经解析好的 `*dwarf.Data`；
- 之后所有查询都通过 `Reader` 完成，不再直接操作 ELF。

### 实验一：读取类型定义

`TestFindVariableAndType` 先找局部变量 `main.main` 中的 `i`，再通过变量 DIE 的 `DW_AT_type` 解析它的类型：

```go
// pkg/dwarf/reader_test.go:46-66（节选）
v, err := r.FindVariable("main.main", "i")
if err != nil {
	t.Fatalf("FindVariable error: %v", err)
}

typ, err := r.TypeOfEntry(v)
if err != nil {
	t.Fatalf("TypeOfEntry error: %v", err)
}
bt, ok := typ.(*BasicType)
if !ok || bt.Name != "int" {
	t.Fatalf("expect variable i of type int, got %s (%T)", typ.String(), typ)
}
```

这个实验把 8.4.1 的几条线串起来了：`FindVariable` 找到 `DW_TAG_variable` DIE，`TypeOfEntry` 读它的 `DW_AT_type`，最后得到 godbgv2 自己的 `*BasicType{Name: "int"}`，而不是标准库的类型对象。

`TestFindType` 则直接按类型名查 `int`：

```go
// pkg/dwarf/reader_test.go:68-89（节选）
entry, err := r.FindType("int")
typ, err := r.TypeFromDIE(entry)
bt, ok := typ.(*BasicType)
// bt.Name == "int", bt.ByteSize == 8
```

`TestStructType` 用来验证结构体字段和偏移解析；`loop` 示例没有引用 Go 标准库的 `debug/dwarf.StructField`，该测试会跳过。这也说明 Go 链接器通常只保留被引用到的类型调试信息。

### 实验二：读取变量和位置表达式

变量类型只回答了“它是什么”，位置表达式回答“它在哪”。`op_test.go` 用最小字节序列验证 `OpContext.Eval` 的栈机行为：

```go
// pkg/dwarf/op_test.go:7-18
func TestOpArith(t *testing.T) {
	c := &OpContext{}
	v, err := c.Eval([]byte{0x44, 0x46, 0x22}) // lit20 lit22 plus
	if err != nil {
		t.Fatalf("Eval error: %v", err)
	}
	if v != 42 {
		t.Fatalf("expect 42, got %d", v)
	}
}
```

`lit20` 把 20 压栈，`lit22` 把 22 压栈，`plus` 弹出两数相加，栈顶得到 42。真实调试时，`OpContext` 还需要运行时上下文：

```go
// pkg/dwarf/op_test.go:20-43（节选）
c := &OpContext{Regs: map[uint64]uint64{1: 0x1000}}
v, err := c.Eval([]byte{0x71, 0x08}) // breg1 +8
// v == 0x1008

v, err = c.Eval([]byte{0x71, 0x78}) // breg1 -8
// v == 0x0ff8
```

`DW_OP_breg1` 用寄存器 1 的值加一个 SLEB128 偏移；`0x78` 要按 SLEB128 解成 -8。`TestOpDeref` 则把 `addr(0x2000)` 和 `deref` 组合起来，通过 `OpContext.Mem` 回调读取内存；`TestOpCallFrameCFA` 验证 `DW_OP_call_frame_cfa` 直接返回上下文传入的 CFA。

位置列表的实验在 `loclist_test.go`。测试构造两条记录：

- `[0x1000, 0x2000)`：`lit20 lit22 plus`（结果是 42）；
- `[0x2000, 0x3000)`：`call_frame_cfa`。

```go
// pkg/dwarf/loclist_test.go:48-59（节选）
e := l.EntryFor(0x1500)
// e.Expr 是 lit20 lit22 plus
e = l.EntryFor(0x2500)
// e.Expr 是 call_frame_cfa
if e := l.EntryFor(0x5000); e != nil {
	t.Fatalf("expect no entry at 0x5000")
}
```

把 `EntryFor(0x1500).Expr` 交给同一个 `OpContext.Eval`，就能得到 42（见 `TestLoclistEval`）。真实 `pkg/proc/variables.go` 里的链路正是：`ParseLoclist` → 按 PC 找 `LoclistEntry` → `OpContext.Eval`，只是寄存器值和内存由调试会话提供。

### 实验三：读取函数定义

`reader_test.go` 用 `FindFunction("main.main")` 验证函数查询：

```go
// pkg/dwarf/reader_test.go:29-44
fn, err := r.FindFunction("main.main")
if err != nil {
	t.Fatalf("FindFunction error: %v", err)
}
if fn.Val(0x03) == nil { // DW_AT_name
	t.Fatalf("expect main.main DIE with name")
}
if fn.Val(0x11) == nil { // DW_AT_low_pc
	t.Fatalf("expect main.main DIE with low_pc")
}
```

`FindFunction` 按 `DW_TAG_subprogram` 和 `DW_AT_name` 遍历 DIE 树；拿到 DIE 后，`EntryRange` 可以取函数的 `[low_pc, high_pc)`。`ch8.4.3` 的 `Subprograms`/`InlinedSubroutines` 则把这条查询推广为“列出全部函数”和“列出某函数内被内联的子程序”；第9章 `funcs` 和栈帧显示会用到这些能力。

### 实验四：读取行号表

行号表实验直接读 `.debug_line`，不经过 `debug/dwarf` 的 LineReader，而是交给 godbgv2 的 `ParseLine`：

```go
// pkg/dwarf/line_test.go:14-63（节选）
data, err := f.Section(".debug_line").Data()
lt, err := ParseLine(data, 8)
if len(lt.Rows()) == 0 {
	t.Fatalf("expect non-empty line table")
}

// main.main 的入口地址（经 gosym 获取）
// ...
file, line, err := lt.LineForPC(uint64(fn.Entry))
// line_test.go 的输出示例：
//   line table has 39157 rows
//   main.main @ 0x4b3940 → .../examples/debuggee/loop/main.go:13
```

这里的 `0x4b3940` 是测试环境里 `main.main` 的入口地址（取决于具体构建和 Go 版本，不应在书里当成固定常量）；能看到行号表有 39157 行记录，`LineForPC` 能把入口 PC 映射到 `loop/main.go` 的第 13 行。这与第 9 章的 `list`、断点位置换算使用的是同一张表。

`LineToPC` 则完成反方向的查询：给定文件名和行号，返回对应的地址。

`TestParseLineMultiUnit` 验证 `.debug_line` 里多个编译单元的行号程序可以连续解析；`TestParseLineV5` 还用手工构造的最小 v5 行号表验证目录表/文件表的新格式，期望 `LineForPC(0x1000)` 得到 `/proj/hello.go:12`，并验证 `LineToPC("hello.go", 12)` 能反查到 `0x1000`。

### 实验五：读取 CFI 栈帧信息

`frame_test.go` 读取 `.debug_frame`，交给 `ParseFrame` 解析，再按 `main.main` 的入口地址查 CFA 规则：

```go
// pkg/dwarf/frame_test.go:13-57（节选）
data, err := f.Section(".debug_frame").Data()
ft, err := ParseFrame(data, 8)
// ...
cfa, err := ft.CFAForPC(uint64(fn.Entry))
if err != nil {
	t.Fatalf("CFAForPC error: %v", err)
}
// 测试输出：
//   main.main CFA: reg=7 offset=8
//   main.main CFA: rsp+8
```

寄存器编号 7 在 DWARF 的 x86-64 寄存器表中是 `rsp`，所以这里得到 `CFA = rsp + 8`。`TestFrameFDEForPC` 还验证了按 PC 找到覆盖它的 FDE，以及越界 PC 返回错误。

`CFA = rsp+8` 和 x86-64 的调用约定正好对得上：`.debug_frame` 中函数入口对应的 CFI 规则描述的是 `call` 指令执行完之后的寄存器状态，此时 `rsp` 已经减 8，返回地址也已经压入 `[rsp]`。因此这里的 `rsp` 是 `main.main` 刚入口时的值，`CFA = rsp+8` 回到的是 caller 执行 `call` 之前的 `rsp`，也就是 CFA 所定义的上一帧调用点的栈指针；返回地址本身在 `[rsp]`，即 `CFA-8`。所以 `CFA = rsp+8` 是符合预期的，并不是把返回地址当成了 CFA。8.5.3 在介绍 CFA 时也结合 `call` 压栈解释过这一点，想了解更完整的推导可以回看 8.5.3。

这就是 8.5.3 讲的 CIE/FDE 和状态机在代码里的落脚点：`ParseFrame` 读完所有 FDE 的规则变化后，`CFAForPC` 只需要找到覆盖 PC 的 FDE，再取 `loc <= PC` 的最近一条规则。第 9 章的栈回溯会用这个 CFA 加上栈内存布局，逐帧找返回地址。

### 综合走读：从 ELF 到源码和 CFA

`walkthrough_test.go` 的 `TestDWARFWalkthrough` 把前面的能力串成一条链：

1. `debug/elf` 打开 `_fixtures/loop`，确认 `.debug_info`、`.debug_line`、`.debug_frame` 存在；
2. 用 `debug/gosym` 从 `.gopclntab` 找到 `main.main` 的入口地址；
3. 用 `debug/dwarf` 拿到 `*dwarf.Data`，再用 `NewReader` 找到 `main.main` 的局部变量 `i`；
4. `TypeOfEntry` 把 `i` 的类型解析成 `int`；
5. `ParseLine` + `LineForPC` 把入口地址映射到 `loop/main.go:13`（行号取决于 fixture 构建）；
6. `ParseFrame` + `CFAForPC` 得到入口处 `CFA = rsp+8`。

实际运行 `go test -v ./pkg/dwarf -run TestDWARFWalkthrough` 的输出（`...` 表示测试机上的路径前缀）：

```text
① ② ELF+gosym: main.main @ 0x4b3940
③ ④ DIE: 58 CUs, main.main.i : int
⑤ line: 0x4b3940 → .../examples/debuggee/loop/main.go:13
⑥ CFI: CFA = rsp+8
PASS
```

这里的入口地址、CU 数和行号都随 Go 版本、fixture 构建方式变化，正文只是本次运行环境的示例值。

这段走读对应 godbgv2 的综合实践代码。ELF 读取、DIE 流由标准库完成，类型、行号表、CFI 和查询入口由 `pkg/dwarf` 实现。

### 这些实验的对应关系

| 实验 | godbgv2 代码/测试 | 书稿小节 |
|---|---|---|
| 打开 ELF、拿 DWARF 数据 | `reader_test.go: openLoop` | 8.8 / 8.9 |
| 类型与变量查询 | `reader_test.go: TestFindVariableAndType` 等 | 8.4.1 |
| 位置表达式 / loclist | `op_test.go`、`loclist_test.go` | 8.4.2 |
| Subprograms / 内联子程序 | `reader_test.go`、`reader.go` | 8.4.3 |
| 行号表 | `line_test.go` | 8.5.2 |
| CFI | `frame_test.go` | 8.5.3 |
| 综合链路 | `walkthrough_test.go` | 8.9 |

### 本节小结

本节用 `_fixtures/loop` 把前面几节的解析能力串了一遍：`openLoop` 从 ELF 拿到 `*dwarf.Data`；`Reader` 负责定位类型、变量和函数；`OpContext` 和 `Loclist` 处理位置表达式与位置列表；`ParseLine`/`LineForPC` 把 PC 映射到源码行；`ParseFrame`/`CFAForPC` 把 PC 映射到 CFA 规则。最后的 `TestDWARFWalkthrough` 把这些步骤合成一条从 ELF 到 DIE、再到源码位置和 CFA 的链路。读这些测试时，重点不在某个具体地址或行号，而在每一层的输入、输出，以及标准库和 `pkg/dwarf` 的分工。

这些实验是第9章符号层后续会真正调用的 API 的最小验证。下一章会在这个解析层之上，继续接入目标进程、寄存器、内存和调试命令。
