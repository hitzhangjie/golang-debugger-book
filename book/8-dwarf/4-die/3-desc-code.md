## 描述可执行代码

前面介绍了DIE如何描述数据和类型的，也了解了如何对数据位置进行描述，这个小节继续看下如何描述可执行代码。这部分我们主要介绍下对函数和编译单元的描述。

### 描述函数

不同编程语言、开发者对函数的叫法也不完全一致，带返回值的函数（function)和不带返回值的例程（subroutine)，我们将其视作同一个事物的两个不同变体，DWARF中使用DW_TAG_subprogram来描述它们。该DIE具有一个名称，一个三元组表示的源代码中的位置(DW_AT_decl_file, DW_AT_decl_line, DW_AT_decl_column)，还有一个指示该子程序是否在外部（编译单元）可见的属性(DW_AT_external)。

> 在不同的编程语言中，函数有不同的术语表示，如routine, subroutine, subprogram, function, method or procedure，参考：https://en.wikipedia.org/wiki/Subroutine。这里不深究细节上的差异，明白DW_AT_subprogram是用来描述函数的就可以。

#### 函数地址范围

函数DIE具有属性 `DW_AT_low_pc`、`DW_AT_high_pc`，以给出函数占用的内存地址空间的上下界。 在某些情况下，函数的内存地址可能是连续的，也可能不是连续的。如果不连续，则会有一个地址范围列表。一般DW_AT_low_pc的值为函数入口点地址，除非明确指定了另一个地址。

#### 函数返回值类型

函数的返回值类型由属性 `DW_AT_type` 描述。 如果没有返回值，则此属性不存在。如果在此函数的相同范围内定义了返回类型，则返回类型DIE将作为此函数DIE的兄弟DIE。

下图展示的是C语言中采取的方式，C语言编译器采取了这里DWARF标准推荐的方式，如**形参列表通过DW_TAG_formal_parameter来说明，返回值类型通过DW_AT_type来说明，如果没有返回值则无此属性**。

<img alt="dwarf_desc_func" src="assets/dwarf-c.png" width="640px" />

但是，Go语言和C相比有特殊之处，**Go需要支持多值返回**，所以仅用DW_AT_type无法对返回值列表充分描述。我们可以写测试程序验证，golang v1.15中并没有使用DWARF规范中推荐的DW_AT_type来说明返回值类型。golang中对返回值的表示，和参数列表中参数一样，仍然是通过DW_TAG_formal_parameter来描述的，但是会通过属性DW_AT_variable_parameter来区分参数属于形参列表或返回值列表，为0(false)表示是形参，为1(true)表示是返回值。

#### 函数形参列表

函数可能具有零个或多个形式参数，这些参数由DIE `DW_TAG_formal_parameter` 描述，这些形参DIE的位置被安排在函数DIE之后，并且各形参DIE的顺序按照形参列表中出现的顺序，尽管参数类型的DIE可能会散布。 通常，这些形式参数存储在寄存器中。

#### 函数局部变量

函数主体可能包含局部变量，这些变量由DIE `DW_TAG_variables` 在形参DIE之后列出。通常这些局部变量在栈中分配。

#### 词法块

大多数编程语言都支持词法块，函数中可能有一些词法块，可以用DIE `DW_TAG_lexcical_block` 来描述。 词法块也可以包含变量和词法块DIE。

#### 示例说明

下面是一个描述C语言函数的示例，可以看到有个名字为strndup的类型为DW_TAG_subprogram的 `DIE <5>`，这个DIE就是描述函数strndup的DIE；这个C函数的返回值类型由DW_AT_type属性最终确定为*char，1个4字节的指针；继续看下去我们看到了两个形参s、n各自对应的类型为DW_TAG_formal_parameter的DIEs，其中s最终由属性可以确定是const char *类型，而n是unsigned int类型，s、n在内存中的位置分别为fbreg+0，fbreg+4的位置。

<img alt="dwarf_desc_code" src="assets/clip_image009.png" width="480px" />

生成的DWARF调试信息如下所示：

<img alt="dwarf_4_func" src="assets/clip_image010.png" width="480px"/>

该示例取自DWARF v4中章节5.3.3.1.1~5.3.3.1.6，这个示例并不复杂，作者也已经对关键信息做了高亮，结合前面讲的内容，读者理解起来应该也不困难。如果您确实没看懂，可以看下DWARF v4中相关章节的详细描述。

### 编译单元

大多数程序包含多个源文件。 在生成程序时，每个源文件都被视为一个独立的编译单元，并被编译为独立的*.o文件（例如C），然后链接器会将这些目标文件、系统特定的启动代码、系统库链接在一起以生成完整的可执行程序 。

> 注：go中就不是每个源文件作为一个编译单元，而是将package作为一个编译单元。

DWARF中采用了C语言中的术语“编译单元（compilation unit）”作为DIE的名称 `DW_TAG_compilation_unit`。 DIE包含有关编译的常规信息，包括源文件对应的目录和文件名、使用的编程语言、DWARF信息的生产者，以及有助于定位行号和宏信息的偏移量等等。

如果编译单元占用了连续的内存（即，它会被装入一个连续的内存区域），那么该单元的低内存地址和高内存地址将有值，即属性：低地址DW_AT_low_pc，高地址DW_AT_high_pc。 这有助于调试器更轻松地确定特定地址处的指令是由哪个编译单元生成的。如果编译单元占用的内存不连续，则编译器和链接器将提供代码占用的内存地址列表。

### godbgv2 实现：遍历函数与内联子程序

> 本节引用的 `pkg/dwarf/reader.go`、`pkg/dwarf/reader_test.go` 代码和行号均以 godbgv2 的 tag `ch8.4.3` 为准。ch8.4.3 只新增了 `Subprograms()` 和 `InlinedSubroutines()` 两个遍历入口；它们依赖的 `CompileUnits()`、`FindFunction()`、`walkEntry()`、`EntryRange()` 在 ch8.4.1 的快照里已经存在，这里一并引用，以便把“从编译单元到函数、再到内联实例”的链路讲完整。`Reader` 仍然包装标准库的 `*debug/dwarf.Data`（`pkg/dwarf/reader.go:15-17`，tag `ch8.4.3`）：标准库负责把 `.debug_info` 解码成 `dwarf.Entry` 流，godbgv2 在流上补语义化遍历。

前面从规范角度介绍函数、形参、局部变量、词法块和编译单元时，重点在“这些信息都有哪些属性”；下面换成调试器实现的视角，看这些 DIE 在树里怎么走、函数地址范围怎么取。范围限定在 DWARF 层的数据读取，第9章 `funcs` 命令如何展示、如何和人交互，不在这里展开。

理论概念与实现的对应关系：

| 理论/主题 | ch8.4.3 中的对应实现 | 位置（tag `ch8.4.3`） |
|---|---|---|
| 函数、例程 | 遍历 `DW_TAG_subprogram` 条目 | `Subprograms()`，`pkg/dwarf/reader.go:94-117` |
| 按名称找函数 | 遍历各编译单元、匹配 `DW_AT_name` | `FindFunction()`，`pkg/dwarf/reader.go:43-67` |
| 内联展开出来的子程序 | 在函数 DIE 子树中匹配 `DW_TAG_inlined_subroutine` | `InlinedSubroutines()`，`pkg/dwarf/reader.go:119-138` |
| 函数地址范围 | 取 `DW_AT_low_pc`/`DW_AT_high_pc`，兼容两种 `high_pc` 编码 | `EntryRange()`，`pkg/dwarf/reader.go:167-185` |
| DIE 树的深度优先遍历 | 带子树边界的 visitor 遍历 | `walkEntry()`，`pkg/dwarf/reader.go:187-228` |
| 编译单元 | 收集所有 `DW_TAG_compile_unit` 条目 | `CompileUnits()`，`pkg/dwarf/reader.go:24-41` |
| 已有测试 | `TestFindFunction` | `pkg/dwarf/reader_test.go:29-44` |

#### DIE 树上的 subprogram 与 inlined_subroutine

在 DIE 树里，这两类条目的关系是“调用者与被内联者”的包含关系：

- `DW_TAG_subprogram` 描述一个函数或过程。带代码的定义会给出代码范围（`DW_AT_low_pc`/`DW_AT_high_pc`，不连续时用 `DW_AT_ranges`），还可以带返回值类型、声明位置、外部可见性等属性；只用于描述内联声明的抽象实例（abstract instance）带 `DW_AT_inline`，没有代码范围。函数 DIE 的子条目里可以有形参、局部变量、词法块，也可以有内联展开出来的 `DW_TAG_inlined_subroutine`。
- `DW_TAG_inlined_subroutine` 描述一次内联展开，它嵌在调用方的 subprogram DIE（或其子条目）下面。它一般不带自己的 `DW_AT_name`，名称和声明位置要通过 `DW_AT_abstract_origin` 指向的被内联函数 DIE 获得；它用 `DW_AT_call_file`/`DW_AT_call_line`/`DW_AT_call_column` 记录调用点，用 `DW_AT_low_pc`/`DW_AT_high_pc`（或 `DW_AT_ranges`）记录展开后代码的范围。

所以“遍历 subprogram”和“遍历 inlined_subroutine”都只需要沿 DIE 树的父子关系走：前者在每个编译单元子树里找 `TagSubprogram`，后者在某个函数 DIE 的子树里找 `TagInlinedSubroutine`。godbgv2 在这两个入口里没有解析 `DW_AT_abstract_origin`，也没有把内联实例归并回被内联函数；这些是更高层实现（栈回溯、内联帧展示等）才需要做的进一步工作。

#### Subprograms()：在全部编译单元中枚举函数 DIE

**代码来源**：godbgv2 tag `ch8.4.3`，`pkg/dwarf/reader.go:94-117`。

```go
// Subprograms 返回全部函数条目（DW_TAG_subprogram，ch8.4.3）。
//
// 依据 DWARF v4 §3.3.1：每个编译后的函数对应一个 subprogram DIE，
// 其 DW_AT_low_pc/DW_AT_high_pc 描述函数的地址范围。
func (r *Reader) Subprograms() ([]*stddwarf.Entry, error) {
	fns := []*stddwarf.Entry{}
	cus, err := r.CompileUnits()
	if err != nil {
		return nil, err
	}
	for _, cu := range cus {
		reader := r.d.Reader()
		reader.Seek(cu.Offset)
		if err := walkEntry(reader, false, func(e *stddwarf.Entry) bool {
			if e.Tag == stddwarf.TagSubprogram {
				fns = append(fns, e)
			}
			return false
		}); err != nil {
			return nil, err
		}
	}
	return fns, nil
}
```

它的做法分两步：

1. 调用 `CompileUnits()` 得到所有编译单元条目。`CompileUnits()` 只是顺序执行 `reader.Next()`，把 `DW_TAG_compile_unit` 条目收进切片（`pkg/dwarf/reader.go:24-41`，tag `ch8.4.3`），不做按名字查找。
2. 对每个编译单元，新建一个 `debug/dwarf.Reader`，用 `Seek(cu.Offset)` 回到该 CU 的起始条目，再用 `walkEntry` 深度优先遍历 CU 的整棵子树；遇到 `DW_TAG_subprogram` 就追加到结果。

有两点会影响调用方怎么用：

- **不做地址范围过滤**。只要标签是 `TagSubprogram` 就收集，不管这个 DIE 有没有代码地址。DWARF 中同一个函数可能既有抽象实例（带 `DW_AT_inline`、没有 `low_pc`），又有带代码的具体实例；`Subprograms()` 会把它们都返回。调用方需要自己用 `EntryRange` 判断某个条目是否有可用的 `[start, end)`。
- **不排序、不去重**。返回顺序就是 `CompileUnits()` 的 CU 顺序加上每个 CU 内的深度优先顺序。按入口地址排序、建立二分查找用的函数表，是调用方的事（见后面的“FindFunction 与函数索引”）。

#### InlinedSubroutines()：在函数 DIE 的子树里收集内联实例

**代码来源**：godbgv2 tag `ch8.4.3`，`pkg/dwarf/reader.go:119-138`。

```go
// InlinedSubroutines 返回函数内被内联的子程序
// （DW_TAG_inlined_subroutine，ch8.4.3）。
//
// 编译器启用内联（未指定 -l）时，被内联函数的调试信息以
// inlined_subroutine 条目并入调用方，其 DW_AT_abstract_origin
// 指向被内联函数的声明。
func (r *Reader) InlinedSubroutines(fn *stddwarf.Entry) ([]*stddwarf.Entry, error) {
	subs := []*stddwarf.Entry{}
	reader := r.d.Reader()
	reader.Seek(fn.Offset)
	if err := walkEntry(reader, false, func(e *stddwarf.Entry) bool {
		if e.Tag == stddwarf.TagInlinedSubroutine {
			subs = append(subs, e)
		}
		return false
	}); err != nil {
		return nil, err
	}
	return subs, nil
}
```

`fn` 是调用方已经拿到的函数 DIE，可以来自 `FindFunction`，也可以来自 `Subprograms` 返回的切片。函数执行 `Seek(fn.Offset)` 后，仍然复用 `walkEntry` 做深度优先遍历，把子树里所有 `DW_TAG_inlined_subroutine` 收集出来。由此可以看出它的边界：

- 只要内联实例位于 `fn` 的子树里，无论嵌套多少层都会被收集，调用方不需要自己写递归。
- 返回的只是 DIE 条目本身，不解析 `DW_AT_abstract_origin`；被内联函数的名称、声明位置（`DW_AT_decl_*`）以及调用点（`DW_AT_call_*`）都要由调用方继续读属性获得。
- 函数本身不校验 `fn` 是不是 `TagSubprogram`；它只按 `fn.Offset` 定位并遍历该条目的子树。

Go 编译器默认会内联小函数，`-l` 可以关闭内联。godbgv2 的调试目标构建脚本使用 `-gcflags "all=-N -l"`（`scripts/build-fixtures.sh:21`，tag `ch8.4.3`），既禁用优化也禁用内联，因此这些 fixture 里不会有 `DW_TAG_inlined_subroutine`。

#### walkEntry()：只遍历指定条目的子树

**代码来源**：godbgv2 tag `ch8.4.3`，`pkg/dwarf/reader.go:187-228`。

```go
// walkEntry 深度优先遍历 DIE 树，直到 visitor 返回 true
func walkEntry(reader *stddwarf.Reader, skipChildren bool, visitor func(*stddwarf.Entry) bool) error {
	// 起始条目的子树边界：DIE 树以 Tag==0 的空条目标记兄弟链
	// 结束，深度回到 0 即子树遍历完毕（ch9.2.36 修复：此前
	// 会一路走到文件尾，越界匹配到其他编译单元的同名 DIE）
	depth := 0
	for {
		entry, err := reader.Next()
		if err != nil {
			return err
		}
		if entry == nil {
			return nil
		}
		if skipChildren {
			// 跳过当前条目的子节点
			reader.SkipChildren()
			skipChildren = false
			continue
		}
		if entry.Tag == 0 {
			if depth == 0 {
				return nil
			}
			depth--
			if depth == 0 {
				// 回到起始条目的层级：其子树遍历完毕（起始条目
				// 为编译单元时即整个 CU），不再继续兄弟条目与
				// 后续编译单元（ch9.2.36 修复的补齐：此前子树
				// 结束后仍会越界读到兄弟函数/其他 CU 的 DIE）
				return nil
			}
			continue
		}
		if visitor(entry) {
			return nil
		}
		if entry.Children {
			depth++
		}
	}
}
```

`walkEntry` 封装标准库 `debug/dwarf.Reader` 的读取循环，核心是“深度优先读取，但只在起始条目的子树内活动”：

- 每读到一个非空条目，先调用 `visitor`；`visitor` 返回 true 时立即结束并返回 nil（`FindFunction` 利用这一点在命中后提前退出）。`visitor` 返回 false 时继续。
- 条目带 `Children` 标志时把 `depth` 加一；读到 `Tag == 0` 的空条目表示一层子条目列表结束，把 `depth` 减一。`depth` 回到 0 时，说明已经从起始条目的子树回到起点，立即返回；这样不会越过起始条目去扫描后面的兄弟条目或其他编译单元。
- 参数 `skipChildren` 在文件里的三个调用点（`FindFunction`、`Subprograms`、`InlinedSubroutines`）都传 `false`，所以这些遍历都会完整走过子树；标准库的 `Reader.SkipChildren()` 可以在不需要子节点时跳过整棵子树。

这个深度边界是必要的：标准库的 `Reader.Next()` 会一直把整个 `.debug_info` 读到底，如果没有 `depth` 判断，从某个 CU 开始的遍历就可能把后面 CU 里的同名 DIE 也匹配进来。代码注释里“ch9.2.36 修复”记的就是这个边界；以 tag `ch8.4.3` 的快照为准，该修复已经在 `walkEntry` 里。

#### EntryRange()：把 low_pc/high_pc 统一成半开区间

**代码来源**：godbgv2 tag `ch8.4.3`，`pkg/dwarf/reader.go:167-185`。

```go
// EntryRange 返回 DIE 的地址范围 [start, end)（DWARF v4 §3.3.1）。
//
// DW_AT_high_pc 有两种取值形式：绝对地址（address class），或相对
// DW_AT_low_pc 的偏移（constant class）——go1.24（DWARF4）输出绝对
// 地址，go1.25+（DWARF5）输出偏移，两种都要兼容。
// 无 DW_AT_low_pc 或地址范围不连续（DW_AT_ranges）时返回 ok=false。
func EntryRange(e *stddwarf.Entry) (start, end uint64, ok bool) {
	low, ok := e.Val(stddwarf.AttrLowpc).(uint64)
	if !ok {
		return 0, 0, false
	}
	switch v := e.Val(stddwarf.AttrHighpc).(type) {
	case uint64:
		return low, v, true
	case int64:
		return low, low + uint64(v), true
	}
	return 0, 0, false
}
```

DWARF 规范允许 `DW_AT_high_pc` 以两种类别编码：一是地址（address class），也就是绝对结束地址；二是常量（constant class），也就是相对 `DW_AT_low_pc` 的偏移，值为函数的长度。标准库 `debug/dwarf` 按属性类别解码：地址类的值返回 `uint64`，常量类的值返回 `int64`。`EntryRange` 因此按 `Val` 返回值的动态类型分支：

- `uint64`：`high_pc` 是绝对地址，范围是 `[low, high_pc)`；
- `int64`：`high_pc` 是相对偏移，范围是 `[low, low+high_pc)`；
- 取不到 `DW_AT_low_pc`（不是 `uint64`），或者 `high_pc` 不是上述两种类型：返回 `ok=false`。

`pkg/dwarf/reader.go` 的注释记录了一个实际差异：go1.24 生成的 DWARF4 中 `high_pc` 是绝对地址，go1.25+ 生成 DWARF5 时改成了相对偏移。`EntryRange` 把两种都归一成半开区间，调用方用 `start <= pc && pc < end` 判断即可，不需要知道目标程序由哪个 Go 版本构建。

两个边界需要注意：

- `EntryRange` 只认 `DW_AT_low_pc` + `DW_AT_high_pc`，不解析 `DW_AT_ranges`。用 `DW_AT_ranges` 表示不连续地址范围的函数和内联实例，在这个 tag 会返回 `ok=false`；没有 `low_pc` 的抽象 subprogram 也返回 `ok=false`。
- `ok=false` 表示“没有可用于这个查询的连续地址区间”，并不等于“函数不存在”。建立函数表时据此跳过没有连续区间的条目，是一个有意的取舍；要支持 `DW_AT_ranges` 需要另外解析 `.debug_ranges`/`.debug_rnglists`，不属于 ch8.4.3 的范围。

#### FindFunction() 与函数索引

`FindFunction` 不是 ch8.4.3 新增的（它在 ch8.4.1 已有），但它和本节的遍历共用同一套底座，放在一起便于看清“按名字查”和“枚举全部”的区别。

**代码来源**：godbgv2 tag `ch8.4.3`，`pkg/dwarf/reader.go:43-67`。

```go
// FindFunction 按名称查找函数（DW_TAG_subprogram）
func (r *Reader) FindFunction(name string) (*stddwarf.Entry, error) {
	cus, err := r.CompileUnits()
	if err != nil {
		return nil, err
	}
	for _, cu := range cus {
		reader := r.d.Reader()
		reader.Seek(cu.Offset)
		var found *stddwarf.Entry
		if err := walkEntry(reader, false, func(e *stddwarf.Entry) bool {
			if e.Tag == stddwarf.TagSubprogram && e.Val(stddwarf.AttrName) == name {
				found = e
				return true
			}
			return false
		}); err != nil {
			return nil, err
		}
		if found != nil {
			return found, nil
		}
	}
	return nil, fmt.Errorf("function %q not found", name)
}
```

`FindFunction` 先调用 `CompileUnits()`，对每个 CU `Seek` 后 `walkEntry`，匹配 `TagSubprogram` 且 `DW_AT_name` 等于目标名字的 DIE；visitor 返回 true 让 `walkEntry` 立即结束，因此找到第一个就返回，遍历完所有 CU 还没有找到则返回错误。它有几个特点：

- **按名字线性查找**，不是哈希索引；名字必须与 DWARF 中的 `DW_AT_name` 完全一致，Go 程序里通常是 `main.main` 这种带包路径的链接名。
- **不做地址范围过滤**；如果目标 DIE 是没有代码的抽象 subprogram，也会被返回。调用方要判断有没有代码，仍需 `EntryRange`。
- 与 `Subprograms()` 的“收集全部”不同，它只关心名字匹配；与 `InlinedSubroutines()` 不同，它不在某个函数的子树里找，而是对每个 CU 的全树找。

那么“函数索引”怎么用？在调试器里，按 PC 找所属函数通常是：把 `Subprograms()` 的条目逐个交给 `EntryRange`，只保留 `ok=true` 的条目，按 `start`（入口地址）排序，形成一张顺序表；命中时在表上二分（`sort.Search`）定位，再用 `start <= pc && pc < end` 确认。`FindFunction` 提供的是“名字 → DIE”的另一条路，适合断点、符号查找等按名字的查询；`InlinedSubroutines` 收集的是函数内部的更细粒度条目，不进入顶层函数表，它是判断“这个 PC 是否落在某个内联实例里”的原料。

不过要说清楚版本边界：在 tag `ch8.4.3` 的快照里，这几个 DWARF 层函数还没有调用方。`pkg/proc/funcs.go` 当时仍自己遍历 `debug/dwarf`，并保留了一份本地的 `entryRange`（`pkg/proc/funcs.go:28-40`，tag `ch8.4.3`），尚未接到 `Subprograms()`/`EntryRange()` 上。把 `Functions()` 改为使用这两个函数、并缓存排序后的函数表，属于后续（第9章）符号层的改动，届时 `FuncForPC` 才直接在排序结果上做二分。所以本节只讲 DWARF 层提供了什么、它如何支撑上层建立函数索引，不展开第9章 `funcs` 命令的实现。

#### 测试情况

ch8.4.3 的提交只改了 `pkg/dwarf/reader.go`，没有新增或修改测试。和这一节相关的已有测试是 ch8.4.1 留下的 `TestFindFunction`：

**代码来源**：godbgv2 tag `ch8.4.3`，`pkg/dwarf/reader_test.go:29-44`。

```go
// TestFindFunction 验证能按名称查找函数（ch8.4.1）
func TestFindFunction(t *testing.T) {
	r, close := openLoop(t)
	defer close()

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
}
```

这个测试用 `_fixtures/loop` 目标，断言 `FindFunction("main.main")` 能找到 DIE，并且该 DIE 带有 `DW_AT_name`（数值 0x03）和 `DW_AT_low_pc`（数值 0x11）。它覆盖了 `CompileUnits → walkEntry → FindFunction` 的基本链路，但没有直接测试 `Subprograms()`、`InlinedSubroutines()` 和 `EntryRange()`。

需要特别留意两处覆盖缺口。其一，`pkg/proc/funcs_test.go` 的 `TestFunctions`（`pkg/proc/funcs_test.go:8-57`，tag `ch8.4.3`）虽然名字相近，但在该 tag 中测试的是 `pkg/proc` 自己的 `entryRange` 和 DIE 扫描循环，不是 `pkg/dwarf` 新增的导出函数。其二，fixture 用 `-gcflags "all=-N -l"` 构建（`scripts/build-fixtures.sh:21`），内联被关闭，目标里没有 `DW_TAG_inlined_subroutine`，因此 `InlinedSubroutines()` 也无法在现有 fixture 上验证。

如果以后要为 ch8.4.3 补单测，至少应覆盖三类用例：`Subprograms()` 能跨 CU 枚举出 `main.main`，且结果可以用 `EntryRange` 过滤；`EntryRange` 同时处理 `high_pc` 的绝对地址（`uint64`）和相对偏移（`int64`）两种形式，以及没有 `low_pc` 时返回 `ok=false`；用一个开启内联构建的目标验证 `InlinedSubroutines()` 能收集到带 `DW_AT_abstract_origin` 的条目。

### 本节小结

本节介绍了DWARF如何对可执行代码相关的程序构造进行描述，如函数、编译单元等，并指出了Go语言函数支持多值返回时返回值描述的特殊之处。读到这里，相信读者已经对DWARF如何描述可执行程序有了更深入的认识。
