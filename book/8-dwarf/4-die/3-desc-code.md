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

### godbgv2 设计实现

前面的内容从 DWARF 规范的角度说明函数和编译单元的 DIE 有哪些属性；下面从调试器的角度，看这些 DIE 在树中怎样遍历、地址范围怎样计算，以及函数索引怎样建立。`Reader` 包装标准库的 `*debug/dwarf.Data`（`pkg/dwarf/reader.go`）：标准库把 `.debug_info` 解码成 `dwarf.Entry` 流，godbgv2 在流上提供语义化的遍历入口。

#### DIE 树上的 subprogram 与 inlined_subroutine

在 DIE 树里，这两类条目是“调用者与被内联者”的包含关系：

- `DW_TAG_subprogram` 描述一个函数或过程。带代码的定义会给出地址范围（`DW_AT_low_pc`/`DW_AT_high_pc`，不连续时用 `DW_AT_ranges`），还可以带返回值类型、声明位置、外部可见性等属性；只用于描述内联声明的抽象实例带 `DW_AT_inline`，没有代码范围。函数 DIE 的子条目里可以有形参、局部变量、词法块，也可以有内联展开出来的 `DW_TAG_inlined_subroutine`。
- `DW_TAG_inlined_subroutine` 描述一次内联展开，嵌在调用方的 subprogram DIE（或其子条目）下面。它一般不带自己的 `DW_AT_name`，名称和声明位置要通过 `DW_AT_abstract_origin` 指向的被内联函数 DIE 获得；调用点由 `DW_AT_call_file`/`DW_AT_call_line`/`DW_AT_call_column` 记录，展开后的代码范围由 `DW_AT_low_pc`/`DW_AT_high_pc`（或 `DW_AT_ranges`）给出。

因此，“遍历 subprogram”和“遍历 inlined_subroutine”都只需要沿 DIE 树的父子关系走：前者在每个编译单元子树里找 `TagSubprogram`，后者在某个函数 DIE 的子树里找 `TagInlinedSubroutine`。godbgv2 的这两个入口只按标签收集条目，不解析 `DW_AT_abstract_origin`，也不把内联实例归并回被内联函数；需要被内联函数的名称、声明位置或调用点时，由调用方继续读取相应属性。

#### Subprograms()：枚举全部函数

```go
// Subprograms 返回全部函数条目（DW_TAG_subprogram）。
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

做法分两步：

1. 调用 `CompileUnits()` 得到所有编译单元条目。它顺序执行 `reader.Next()`，把 `DW_TAG_compile_unit` 收进切片，不做按名字查找。
2. 对每个编译单元新建一个 `debug/dwarf.Reader`，用 `Seek(cu.Offset)` 回到该 CU 的起始条目，再用 `walkEntry` 深度优先遍历 CU 的整棵子树；遇到 `DW_TAG_subprogram` 就追加到结果。

有两点会影响调用方：

- **不做地址范围过滤**。只要标签是 `TagSubprogram` 就收集，不管这个 DIE 有没有代码地址。同一个函数可能既有带 `DW_AT_inline`、没有 `low_pc` 的抽象实例，又有带代码的具体实例，`Subprograms()` 会把它们都返回。调用方需要自己用 `EntryRange` 判断某个条目是否有可用的 `[start, end)`。
- **不排序、不去重**。返回顺序就是 `CompileUnits()` 的 CU 顺序加上每个 CU 内的深度优先顺序。按入口地址排序、建立按 PC 查询的函数表，是调用方的事，见后面的“FindFunction() 与函数索引”。

#### InlinedSubroutines()：收集内联实例

```go
// InlinedSubroutines 返回函数内被内联的子程序
// （DW_TAG_inlined_subroutine）。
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
- 返回的只是 DIE 条目本身。被内联函数的名称、声明位置（`DW_AT_decl_*`）以及调用点（`DW_AT_call_*`）都要由调用方继续读属性获得，其中名称通常还要经 `DW_AT_abstract_origin` 解析。
- 函数本身不校验 `fn` 是不是 `TagSubprogram`；它只按 `fn.Offset` 定位并遍历该条目的子树。

Go 编译器默认会内联小函数，`-l` 可以关闭内联。理解这一点有助于判断目标程序的调试信息里为什么会出现或缺少 `DW_TAG_inlined_subroutine`。

#### walkEntry()：只遍历指定条目的子树

```go
// walkEntry 深度优先遍历 DIE 树，直到 visitor 返回 true
func walkEntry(reader *stddwarf.Reader, skipChildren bool, visitor func(*stddwarf.Entry) bool) error {
	// depth 记录当前仍在起始条目的子树内；DIE 树以 Tag==0 的空条目标记
	// 兄弟链结束，深度回到 0 即子树遍历完毕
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
				// 回到起始条目的层级：其子树遍历完毕（起始条目为编译单元时即整个 CU）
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

- 每读到一个非空条目，先调用 `visitor`；`visitor` 返回 true 时立即结束并返回 nil（`FindFunction` 利用这一点在命中后提前退出）。返回 false 时继续。
- 条目带 `Children` 标志时把 `depth` 加一；读到 `Tag == 0` 的空条目表示一层子条目列表结束，把 `depth` 减一。`depth` 回到 0 时，说明已经回到起始条目的子树边界，立即返回，不再扫描后面的兄弟条目或其他编译单元。
- `skipChildren` 为 true 时，循环对当前条目调用标准库的 `Reader.SkipChildren()`，跳过整棵子树；本节几个遍历入口都传 false，完整遍历子树。

这个深度边界是必要的：标准库的 `Reader.Next()` 会一直把整个 `.debug_info` 读下去，如果没有 `depth` 判断，从某个 CU 开始的遍历就会把后面 CU 里的同名 DIE 也匹配进来。

#### EntryRange()：把 low_pc/high_pc 统一成半开区间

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

DWARF 规范允许 `DW_AT_high_pc` 以两种类别编码：地址（address class），即绝对结束地址；常量（constant class），即相对 `DW_AT_low_pc` 的偏移，值为函数的长度。标准库 `debug/dwarf` 按属性类别解码：地址类的值返回 `uint64`，常量类的值返回 `int64`。`EntryRange` 因此按 `Val` 返回值的动态类型分支：

- `uint64`：`high_pc` 是绝对地址，范围是 `[low, high_pc)`；
- `int64`：`high_pc` 是相对偏移，范围是 `[low, low+high_pc)`；
- 取不到 `DW_AT_low_pc`（不是 `uint64`），或者 `high_pc` 不是上述两种类型：返回 `ok=false`。

不同目标程序可能由不同版本的 Go 工具链构建，`high_pc` 的编码形式因此可能不同。`EntryRange` 把两种形式都归一成半开区间，调用方用 `start <= pc && pc < end` 判断即可，不需要关心目标程序用的是哪种编码。

两个边界需要注意：

- `EntryRange` 只认 `DW_AT_low_pc` + `DW_AT_high_pc`，不解析 `DW_AT_ranges`。用 `DW_AT_ranges` 表示不连续地址范围的函数和内联实例会返回 `ok=false`，没有 `low_pc` 的抽象 subprogram 也返回 `ok=false`。
- `ok=false` 表示“没有可用于这个查询的连续地址区间”，并不等于“函数不存在”。建立函数表时据此跳过没有连续区间的条目。要支持 `DW_AT_ranges`，需要另外解析 `.debug_ranges`/`.debug_rnglists`。

#### FindFunction() 与函数索引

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
- 它不在某个函数的子树里找，而是对每个 CU 的全树找；这与 `InlinedSubroutines()` 只在传入函数的子树里查找不同。

按 PC 找所属函数则走另一条路径。godbgv2 的 `BinaryInfo.Functions()`（`pkg/proc/funcs.go`）调用 `Subprograms()` 取得全部条目，逐个交给 `EntryRange`，跳过 `ok=false` 的条目，按入口地址升序排序，并用 `sync.Once` 缓存结果。`FuncForPC(pc)` 在这张表上用 `sort.Search` 找到第一条 `Entry > pc` 的记录，再从后向前检查 `pc < End`，命中即返回；函数之间的填充区域不属于任何函数。

因此，`FindFunction` 提供的是“名字 → DIE”的路径，适合断点、符号查找等按名字的查询；`Subprograms()` 配合 `EntryRange` 建立的是“地址 → 函数”的函数索引。`InlinedSubroutines` 收集的是函数内部的更细粒度条目，不进入顶层函数表；需要判断某个 PC 是否落在内联实例里时，可以从所属函数出发取得这些条目，再用 `EntryRange` 核对范围。

### 本节小结

本节介绍了DWARF如何对可执行代码相关的程序构造进行描述，如函数、编译单元等，并指出了Go语言函数支持多值返回时返回值描述的特殊之处。读到这里，相信读者已经对DWARF如何描述可执行程序有了更深入的认识。
