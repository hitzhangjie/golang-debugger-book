## 位置数据

调试信息必须为调试器提供一种方法，使其能够查找程序变量的位置、确定动态数组和字符串的范围，以及能找到函数栈帧的基地址或函数返回地址的方法。此外，为了满足最新的计算机体系结构和优化技术的需求，调试信息必须能够描述对象的位置，还需要注意的是，在对象的生命周期内，编译器可能在不同代码区间把它放在不同的存储位置，这时要用不同的位置表达式来描述。

DWARF提供了一种非常通用的机制描述如何确定变量在内存中的实际位置，就是通过属性**DW_AT_location**，该属性允许指定一个操作序列，来告知调试器如何确定变量的地址。

### 多种寻址方式

下面是DWARF v2官方示例中的demo，展示了如何使用属性 `DW_AT_location`来定位变量的地址。变量可以定义在寄存器中、内存中（堆、栈、全局存储区），对应的寻址规则也有差异（兼顾寻址的正确性、效率等）。

<img alt="location" src="assets/clip_image006.png" width="480px"/>

Figure 7这个示例中：

- 变量b定义在寄存器中， `DW_AT_location = (DW_OP_reg0)`，直接存储在reg0对应的寄存器中；
- 变量c存储在栈上，`DW_AT_location = (DW_OP_fbreg: -12)`，EA=fbreg-12,fbreg (framebase register)，表示该变量位置在当前 `栈基址-12` 这个位置；
- 变量a存储在固定地址（.data section中），`DW_AT_location = (DW_OP_addr: 0)`，存储在.data开头；

描述位置信息的方法，主要可以分为两类：

- **位置表达式（Location Expressions）**，是与语言无关的寻址规则表示形式，它是由一些基本构建块、操作序列组合而成的任意复杂度的寻址规则。 只要对象的生命周期是静态的（static）或与拥有它的词法块相同，并且在整个生命周期内都不会移动，它们就足以描述任何对象的位置。
- **位置列表（Location Lists）**，用于描述生命周期有限的对象或在整个生命周期内对象的地址可能会发生变动的对象。

### “位置表达式”描述单一位置

变量在整个生命周期内，其位置都不会发生变化，此时只需要一个单一的位置表达式即可，用DWARF表达式直接描述变量的存储位置，比如“在寄存器X”或“在栈偏移量Y处”。位置表达式由0个或者多个位置操作组成，可以划分为“寄存器名” 和 “地址操作”两种寻址方式。

> ps: 如果没有位置运算表达式，则表示该对象在源代码中存在、在目标文件中不存在，被编译器给优化掉了。

#### 寄存器名

寄存器名（寄存器号），始终是单独出现的，并指示所引用的对象包含在特定寄存器中。请注意，寄存器号是DWARF中特定的数字到给定体系结构的实际寄存器的映射。`DW_OP_reg${n} (0<=n<=31)` 操作编码了32个寄存器, 该对象地址在寄存器n中. `DW_OP_regx` 操作有一个无符号LEB128编码的操作数，该操作数代表寄存器号。

#### 地址操作

地址操作是针对内存地址的计算规则，所有位置操作的操作码（opcode）和操作数（operand），被编码在同一个操作流里，每个操作码后跟0个或多个操作数，操作数的数量由操作码决定。类似这样 `[opcode1][operand1][operand2][opcode2][opcode3][operand3]...`。

ps：前面查看变量地址时，我们介绍过DW_AT_location是一个byte数组，解码时是从这个byte数组中一起解码的。

每个寻址操作都表示 "**基于栈架构机器上的后缀操作**"，这里的栈，通常称为 “位置栈（Location Stack）” 或 “寻址栈（Addressing Stack）”：

- 栈上每个元素，是一个目标机器上的地址的值（或表达式计算过程中的中间结果）；
- 执行位置表达式之后，栈顶元素的值就是计算结果（对象的地址，或者数组长度，或者字符串长度）。

**位置表达式中的地址计算方式，主要包括如下几种：**

1. **寄存器寻址**

   寄存器寻址方式， 计算目标寄存器中的值与指定偏移量的和，结果push到栈上：

   - DW_OP_fbreg \$offset, 计算栈基址寄存器 (rbp)中的值 与 偏移量 $offset的和；
   - DW_OP_breg\${n} \${offset}, 计算编号n的寄存器中的值 与 偏移量$offset（LEB128编码）的和；
   - DW_OP_bregx \${n} \${offset}, 计算编号n（LEB128编码）的寄存器中的值 与 偏移量 $offset（LEB128编码）的和；
2. **栈操作**

   以下操作执行后都会push一个值到Location Stack上：

   - DW_OP_lit\${n} (0<=n<=31), 编码一个无符号字面量值\${n}；
   - DW_OP_addr, 编码一个与目标机器匹配的机器地址；
   - DW_OP_const1u/1s/2u/2s/4u/4s/8u/8s, 编码一个1/2/4/8 字节 无符号 or 有符号整数；
   - DW_OP_constu/s, 编码一个 LEB128 无符号数 or 有符号整数.

   以下操作会操作Location Stack，栈顶索引值为0：

   - DW_OP_dup, 复制栈顶entry并重新入栈;
   - DW_OP_drop, 弹出栈顶entry；
   - DW_OP_pick, 使用1字节索引值\${index}，从栈中根据\${index}找到对应entry并重新入栈；
   - DW_OP_over, 复制index==2的entry并重新入栈；
   - DW_OP_swap, 指定两个索引值index1\index2，交换这两个索引值对应的entries；
   - DW_OP_rot, 旋转滚动栈顶的的3个entries；
   - DW_OP_deref, 弹栈获取到的值作为有效地址，从这个地址处读取sizeof(ptrOfTargetMachine)大小的数据，并将数据入栈；
   - DW_OP_deref_size, 类似于DW_OP_deref，不同之处在于，要读取的数据量由1-byte操作数来指定, 然后读取到的数据入栈前将被0填充到sizeof(ptrOfTargetMachine)大小；
   - DW_OP_xderef & DW_OP_xderef_size, 类似于DW_OP_deref，不同之处在于，扩展了解引用的机制。解引用时, 弹出的栈顶entry数据作为地址；继续弹栈得到次栈顶数据作为地址空间标志符。执行一点计算得到有效地址，并从中读取数据，并入栈；
3. **算术和逻辑运算**

   DW_OP_abs, DW_OP_and, DW_OP_div, DW_OP_minus, DW_OP_mod, DW_OP_mul, DW_OP_neg, DW_OP_not, DW_OP_or, DW_OP_plus, DW_OP_plus_uconst, DW_OP_shl, DW_OP_shr, DW_OP_shra, DW_OP_xor, 这些操作工作方式类似，都是从栈里面pop操作数然后计算，并将结果push到栈上。
4. **控制流操作**

   以下操作提供对位置表达式流程的简单控制：

   - 关系运算符，这六个运算符分别弹出顶部的两个堆栈元素，并将顶部的第一个与第二个条目进行比较，如果结果为true，则push值1；如果结果为false，则push值0；
   - DW_OP_skip，无条件分支，其操作数是一个2字节常量，表示要从当前位置表达式跳过的位置表达式的字节数，从2字节常量之后开始；
   - DW_OP_bra，条件分支，此操作从栈上pop一个元素，如果弹出的值不为零，则跳过一些字节以跳转到位置表达式。
     要跳过的字节数由其操作数指定，该操作数是一个2字节的常量，表示从当前定位表达式开始要跳过的位置表达式的字节数（从2字节常量开始）；
5. **特殊操作**

   DWARF v2中有两种特殊的操作（DWARF v4中是否有新增，暂时先不关注）：

   - DW_OP_piece, 许多编译器将单个变量存储在一组寄存器中，或者部分存储在寄存器中，部分存储在内存中。 DW_OP_piece提供了一种描述特定地址位置所指向变量的哪一部分、该部分有多大的方式；
   - DW_OP_nop, 它是一个占位符，它对位置堆栈或其任何值都没有影响；

> ps: 对于结构体成员地址的计算，在执行位置表达式之前，需要先将包含该成员的结构体的起始地址push到栈上。

#### 操作示例

上面提到的寻址操作都是些常规描述，下面是一些示例。

- 栈操作示例

`<img alt="location rules" src="assets/clip_image007.png" width="480px"/>`

- 位置表达式示例

  以下是一些有关如何使用位置运算来形成位置表达式的示例。

  ![img](assets/clip_image008.png)

### “位置列表”可描述多个位置

如果一个对象的位置在其生命周期内可能会发生改变，或者生命周期有限，就可以使用位置列表代替位置表达式来描述其位置。实际上，就是用一组区间（PC范围）和对应的DWARF表达式，描述变量在不同代码区间时的存储位置。什么情况下会发生“变量的存储位置在不同的代码区间时会发生变化”呢？比如由于优化、寄存器分配、变量溢出到栈等。

举个例子，比如变量b在函数的前半段保存在寄存器rbx，后半段被溢出到栈上（比如rbp-8），此时就应该用位置列表来跟踪对象地址的变化。

```
[0x100, 0x120): DW_OP_reg3         // 在0x100到0x120之间，b在rbx
[0x120, 0x140): DW_OP_fbreg -8     // 在0x120到0x140之间，b在rbp-8
```

> ps: 有读者会想到有些编程语言里面的移动式GC，那个跟这个完全是两码事，也不能用这种方式来解决。

位置列表 (.debug_loc section) 中的每一项包括:

- 起始地址，相对于引用此位置列表的编译单元的基址，它标记该位置有效的地址范围的起始位置；
- 结束地址，它还是相对于引用此位置列表的编译单元的基址而言的，它标记了该位置有效的地址范围的结尾；
- 一个位置表达式，它描述PC在起始地址和结束地址指定的范围内时，对象在内存中的位置表达式；

位置列表以一个特殊的list entry标识列表的结束，该list entry中的起始地址、结束地址都是0，并且没有位置描述。
DWARF v5会将.debug_loc和.debug_ranges替换为.debug_loclists和.debug_rnglists，从而实现更紧凑的数据表示，并消除重定位。

### 位置信息的生成

DWARF 位置表达式的设计确实相对直观，编译器在生成调试信息时，能够根据变量的存储安排（如寄存器、栈、全局存储区等）直接生成对应的位置表达式。具体来说：

1. 编译器已知变量位置：编译器在编译过程中会进行语法分析、符号表管理、存储分配等工作，因此它能够确定每个变量的存储位置（例如，局部变量在栈上的偏移量、全局变量在 .data 段的地址、寄存器分配等）。
2. 位置表达式的生成：编译器可以根据这些已知信息，直接生成 DWARF 位置表达式。例如：

   * 如果变量 a 存储在全局数据段，编译器会生成 DW_OP_addr: 0 这样的位置表达式。
   * 如果变量 b 存储在寄存器 reg0 中，编译器会生成 DW_OP_reg0。
   * 如果变量 c 存储在栈上，编译器会生成 DW_OP_fbreg: -12，表示栈基址寄存器（如 rbp）减去偏移量 12。
3. 位置表达式的简单性：DWARF 位置表达式的设计是基于栈的后缀操作，这种设计使得表达式能够灵活地描述复杂的地址计算，同时保持简洁。编译器只需要根据变量的存储安排，生成对应的操作码和操作数即可。
4. 当然了，编译器也知道做了哪些优化、寄存器分配、什么情况下会发生变量溢出到栈的情况，自然也可以知道PC处于不同范围时应该生成不同的位置信息（位置列表）；

这个过程属于编译器的工作范畴，并没有那么复杂，这部分了解到这里就可以了。

### godbgv2 设计实现

godbgv2 把位置描述分成两层：`pkg/dwarf/op.go` 中的 `OpContext` 把一段 DW_OP 表达式求值为地址或值，`pkg/dwarf/loclist.go` 中的 `Loclist` 解析 `.debug_loc` 并按 PC 选出当前有效的表达式。两层都不直接访问进程：寄存器、内存和 CFA 由上层注入，因此可以独立测试，也可以复用在别的调试上下文中。

#### DW_OP 栈机

`OpContext` 是求值器的运行时上下文：

```go
type OpContext struct {
	Regs   map[uint64]uint64                 // DWARF 寄存器编号 → 值
	Mem    func(addr uint64) ([]byte, error) // 目标进程内存读取
	CFA    uint64                            // 当前栈帧的 CFA（DW_OP_call_frame_cfa）
	Pieces []Piece                           // 复合位置的片段（DW_OP_piece）
}

// Piece 复合位置的一个片段
type Piece struct {
	Kind  byte // 'r' 寄存器 / 'm' 内存 / 'v' 立即值
	Val   uint64
	Bytes int // 片段大小（字节）
}
```

`Regs` 的键是 DWARF 寄存器编号，不是目标机器的寄存器名；`Mem` 是读目标进程内存的回调；`CFA` 是当前栈帧的规范帧地址（Canonical Frame Address）；`Pieces` 记录求值过程中产生的寄存器和复合位置片段。

`Eval` 只接收表达式字节，在内部维护一个操作数栈，并把栈操作封装成 `pop`、`push` 两个闭包。下面的代码只展示函数开头，省略了 `readByte`、`readUint`、主循环和返回路径：

```go
func (c *OpContext) Eval(expr []byte) (uint64, error) {
	if c.Regs == nil {
		c.Regs = map[uint64]uint64{}
	}

	var stack []uint64
	pop := func() (uint64, error) {
		if len(stack) == 0 {
			return 0, fmt.Errorf("stack underflow")
		}
		v := stack[len(stack)-1]
		stack = stack[:len(stack)-1]
		return v, nil
	}
	push := func(v uint64) { stack = append(stack, v) }

	// ...（省略 readByte、readUint、主循环与返回路径）
```

主循环按 `expr` 的顺序读取操作码，再根据操作码读取操作数并操作栈。`readByte`、`readUint` 负责从同一个字节流取操作码和定长整数（小端）；`pkg/dwarf/leb128.go` 的 `readULEB`、`readSLEB` 负责变长整数，`DW_OP_breg*` 的负偏移在 SLEB128 解码时完成符号扩展。求值模型可以概括为：

- 栈元素统一是 `uint64`，运算按 64 位进行；
- 操作码和操作数来自同一段表达式字节流；表达式结束时通常取栈顶，栈为空时则从 `Pieces` 的寄存器片段取值；
- 运行时所需的值（寄存器、内存、CFA）全部来自 `OpContext`，`Eval` 自身不读进程状态。

本节实现围绕 Go 编译器常见的位置表达式。`Eval` 已经实现的分支包括：常量与地址（`DW_OP_lit0..31`、`DW_OP_const*`、`DW_OP_addr`），寄存器与帧基址（`DW_OP_reg0..31`、`DW_OP_regx`、`DW_OP_breg0..31`、`DW_OP_bregx`、`DW_OP_fbreg`、`DW_OP_call_frame_cfa`），解引用（`DW_OP_deref`），栈操作（`DW_OP_dup`、`DW_OP_drop`、`DW_OP_over`、`DW_OP_pick`、`DW_OP_swap`），算术与逻辑（`DW_OP_plus`、`DW_OP_minus`、`DW_OP_mul`、`DW_OP_plus_uconst`、`DW_OP_shl`、`DW_OP_shr`、`DW_OP_and`），比较与跳转（`DW_OP_eq`、`DW_OP_bra`、`DW_OP_skip`），以及复合位置与值（`DW_OP_piece`、`DW_OP_stack_value`）。未写到的操作码走 `default` 分支，返回 `unsupported DW_OP` 错误。

一次求值的结果有两种形态。内存位置表达式在栈顶给出变量地址，例如 `DW_OP_lit20 DW_OP_lit22 DW_OP_plus` 依次压入 20、22，弹出相加后返回 42；`DW_OP_breg1` 通过 `Regs` 计算寄存器值与偏移之和，`DW_OP_deref` 通过 `Mem` 读取指针指向的内容。寄存器位置表达式 `DW_OP_regN`/`DW_OP_regx` 按 DWARF 语义不向栈上压入地址，而是把寄存器号记入 `Pieces`。表达式结束后，`Eval` 的返回路径分两种情况：栈非空时返回栈顶；栈为空时（例如只有 `DW_OP_regN`/`DW_OP_regx` 的表达式）从 `Pieces` 中取最后一个寄存器片段并返回 `Regs[编号]`。对应代码如下（省略了主循环）：

```go
	// ...（省略主循环）

	if len(stack) == 0 {
		for i := len(c.Pieces) - 1; i >= 0; i-- {
			if c.Pieces[i].Kind == 'r' {
				return c.Regs[c.Pieces[i].Val], nil
			}
		}
		return 0, fmt.Errorf("expression produced no result")
	}
	return stack[len(stack)-1], nil
```

调用方由此可以根据返回值和 `Pieces` 判断结果是变量值还是变量地址。`DW_OP_fbreg` 所需的帧基址有一个约定：它从 `Regs[0x7fffffff]` 取，而不是从真实寄存器编号取；调用方需要事先把 `DW_AT_frame_base` 的求值结果放进这个槽位。

#### .debug_loc 位置列表

`.debug_loc` 保存位置列表，`.debug_ranges` 保存地址范围列表。后者由 DIE 的 `DW_AT_ranges` 引用，条目不携带位置表达式，两类数据不能互相替代。`ParseLoclist(data, addrSize)` 解析 DWARF v4 的 `.debug_loc`，返回 `Loclist`：

```go
type LoclistEntry struct {
	Start uint64
	End   uint64
	Expr  []byte
}

type Loclist struct {
	entries []LoclistEntry
}

func (l *Loclist) EntryFor(addr uint64) *LoclistEntry {
	for i := range l.entries {
		e := &l.entries[i]
		if addr >= e.Start && addr < e.End {
			return e
		}
	}
	return nil
}
```

每条普通记录由起始地址、结束地址、2 字节小端的表达式长度和表达式字节组成，`[Start, End)` 为左闭右开区间。解析时维护一个 `base`：`(0, 0)` 是列表结束标记；起始地址为全 1 的记录是基址选择项，把它的结束地址记为新的基址，后续条目的起止地址都加上这个基址。完整实现如下：

```go
func ParseLoclist(data []byte, addrSize int) (*Loclist, error) {
	l := &Loclist{}

	readAddr := func() (uint64, bool, error) {
		if len(data) < addrSize {
			return 0, false, fmt.Errorf("unexpected end of loclist")
		}
		var v uint64
		for i := 0; i < addrSize; i++ {
			v |= uint64(data[i]) << (8 * i)
		}
		data = data[addrSize:]
		return v, true, nil
	}

	var base uint64
	for {
		start, ok, err := readAddr()
		if err != nil {
			return nil, err
		}
		if !ok {
			break
		}
		end, _, err := readAddr()
		if err != nil {
			return nil, err
		}

		if start == 0 && end == 0 {
			break // 列表结束标记
		}
		if start == ^uint64(0) {
			// 基址选择项（DWARF v4 §2.6.2）
			base = end
			continue
		}

		if len(data) < 2 {
			return nil, fmt.Errorf("unexpected end of loclist")
		}
		exprLen := int(binary.LittleEndian.Uint16(data))
		data = data[2:]
		if len(data) < exprLen {
			return nil, fmt.Errorf("unexpected end of loclist")
		}
		l.entries = append(l.entries, LoclistEntry{
			Start: base + start,
			End:   base + end,
			Expr:  data[:exprLen],
		})
		data = data[exprLen:]
	}
	return l, nil
}
```

`readAddr` 按 `addrSize` 字节小端读取地址；变量打印传入 8。`EntryFor` 从前往后线性扫描，返回第一个覆盖 `addr` 的记录，找不到返回 `nil`；`Entries` 返回全部条目，`Expr` 是输入数据上的切片。

`pkg/dwarf/loclist_test.go` 用合成数据验证接口：`[0x1000, 0x2000)` 对应 `DW_OP_lit20 DW_OP_lit22 DW_OP_plus`，`[0x2000, 0x3000)` 对应 `DW_OP_call_frame_cfa`。`EntryFor(0x1500)` 取到的表达式交给 `OpContext.Eval`，结果为 42。

#### 与变量打印的衔接

第9章的变量打印（`godbg> vars`）在 `pkg/proc/variables.go` 的 `EvalVariable` → `evalEntryVariable` 中把本章的组件接到变量值读取上。一次变量求值的路径是：

1. 找到变量 DIE 及其类型 DIE；
2. 读取 `DW_AT_location`：`[]byte` 是内联的位置表达式（exprloc），`int64` 是 `.debug_loc` 中的偏移（loclistptr）；
3. 对 loclistptr，检查偏移后从该偏移切片，调用 `ParseLoclist(data[v:], 8)`，再用当前 PC 调用 `EntryFor` 取出覆盖该 PC 的 `Expr`；
4. 根据 `.debug_frame` 的规则计算当前栈帧的 CFA；用当前线程寄存器构造 `Regs`，把 `readTargetMemory` 作为 `Mem`；再取当前函数的 `DW_AT_frame_base` 求值，把结果写入 `Regs[0x7fffffff]`，供 `DW_OP_fbreg` 使用；
5. 构造 `OpContext` 并调用 `Eval(expr)`；
6. 如果 `Pieces` 中恰好只有一个寄存器片段，说明表达式给出的是寄存器中的变量值，返回 `Variable{Value: value}`；否则把结果当作变量地址，交给 `fillVariableValue` 按类型读取并渲染。

两种 `DW_AT_location` 形式的接法在代码中是一个 `switch`（省略部分错误处理）：

```go
	switch v := entry.Val(stddwarf.AttrLocation).(type) {
	case []byte:
		expr = v
	case int64:
		sec := t.bi.f.Section(".debug_loc")
		...
		if int(v) < 0 || int(v) >= len(data) {
			return nil, fmt.Errorf("variable %q has invalid .debug_loc offset %#x", name, v)
		}
		locs, err := godbgdwarf.ParseLoclist(data[v:], 8)
		...
		e := locs.EntryFor(pc)
		...
		expr = e.Expr
	default:
		return nil, fmt.Errorf("variable %q has no location description", name)
	}
```

第 5、6 步对应的代码如下（前面的类型读取、CFA 与帧基址准备省略）：

```go
	// ...（省略类型读取、CFA 与帧基址计算）

	ctx := &godbgdwarf.OpContext{Regs: dregs, Mem: t.readTargetMemory, CFA: cfa}
	value, err := ctx.Eval(expr)
	if err != nil {
		return nil, fmt.Errorf("eval location of %q: %v", name, err)
	}
	if len(ctx.Pieces) == 1 && ctx.Pieces[0].Kind == 'r' {
		return &Variable{Name: name, Value: value, Type: typ}, nil
	}
	addr := value
	v := &Variable{Name: name, Addr: addr, Type: typ}
	if err := t.fillVariableValue(v, addr, typ); err != nil {
		return nil, fmt.Errorf("read value of %q at %#x: %v", name, addr, err)
	}
	return v, nil
```

这里的 `dregs` 来自 `dwarfRegisters(regs)`，它把 ptrace 寄存器映射为 DWARF 寄存器编号；`cfaForPC` 依据 `.debug_frame` 的 CfaRule 计算 CFA（基准寄存器加偏移，或对一段表达式求值）；`readTargetMemory` 读取 8 字节，正好对应 `DW_OP_deref` 的指针宽度。Go 编译结果的 `DW_AT_frame_base` 通常就是 `DW_OP_call_frame_cfa`，所以帧基址槽位通常等于 CFA。

把这些环节收在一起看：`OpContext` 提供表达式执行规则，`Loclist` 负责按 PC 选出当前有效的表达式，第9章负责把寄存器、内存、CFA 和帧基址填进上下文，再把结果按类型读成变量值。

### 本节小结

本文介绍了 DWARF 中的位置描述机制：位置表达式是一段在栈机上执行的后缀表达式，用于给出变量地址或值；位置列表把地址区间与位置表达式关联起来，用于描述变量生命周期内位置变化的情况。编译器在生成调试信息时，根据变量的存储安排生成这些表达式和列表。

回到 godbgv2：`pkg/dwarf/op.go` 的 `OpContext.Eval` 在寄存器、内存、CFA 的上下文中执行 DW_OP 表达式；`pkg/dwarf/loclist.go` 解析 `.debug_loc` 并按 PC 选择表达式；第9章的变量打印通过 `DW_AT_location`、`EntryFor` 和 `Eval` 把两者接到变量值读取上。

### 参考文献

1. DWARF, https://en.wikipedia.org/wiki/DWARF
2. DWARFv1, https://dwarfstd.org/doc/dwarf_1_1_0.pdf
3. DWARFv2, https://dwarfstd.org/doc/dwarf-2.0.0.pdf
4. DWARFv3, https://dwarfstd.org/doc/Dwarf3.pdf
5. DWARFv4, https://dwarfstd.org/doc/DWARF4.pdf
6. DWARFv5, https://dwarfstd.org/doc/DWARF5.pdf
7. DWARFv6 draft, https://dwarfstd.org/languages-v6.html
8. Introduction to the DWARF Debugging Format, https://dwarfstd.org/doc/Debugging-using-DWARF-2012.pdf
9. dwarfviewer, https://github.com/hitzhangjie/dwarfviewer
10. godbgv2, https://github.com/hitzhangjie/godbgv2
