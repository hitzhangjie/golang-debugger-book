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

### godbgv2 实现：DW_OP 栈机

前面讨论的是 DWARF 规范对位置表达式的抽象描述。godbgv2 在 tag `ch8.4.2` 中给出了一份可运行的、最小化的求值器，代码在 `pkg/dwarf/op.go`，操作码名字表在 `pkg/dwarf/opcodes.go`，测试在 `pkg/dwarf/op_test.go`。它面向 64 位、小端目标上 `.debug_info`/`.debug_loc` 中常见的表达式，目的是给后续第 9 章的变量打印提供“表达式字节 → 地址（或值）”这一步，而不是实现一个完整的 DWARF 表达式引擎。在这个 tag 中，`OpContext` 和 `Eval` 只有测试调用，还没有被 `pkg/proc` 接入。

#### 求值上下文

`pkg/dwarf/op.go:14-26`（tag `ch8.4.2`）：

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

`Eval` 本身不直接读寄存器，也不直接读目标进程内存：它只接收一段表达式字节，寄存器值和内存访问都由 `OpContext` 注入。`Regs` 的键是 DWARF 寄存器编号，不是目标机器寄存器的原始名称；`Mem` 是一个回调，由调试器决定怎样从被调试进程读内存；`CFA` 是当前栈帧的规范帧地址（Canonical Frame Address）。`Pieces` 是输出字段，用来暂存 `DW_OP_reg*`、`DW_OP_piece`、`DW_OP_stack_value` 产生的复合位置片段。

这是教学实现和真实调试器的一个重要区别：`pkg/dwarf` 只懂 DWARF 表达式的规则，不知道寄存器在哪里、内存怎么读；这些运行时信息由上层通过 `OpContext` 填进来。第 9 章正是这样使用它的。

#### 求值模型

`pkg/dwarf/op.go:33-47`（tag `ch8.4.2`）：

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
```

`Eval` 的内部状态很直接：一个局部切片 `stack []uint64`，加上 `pop`、`push` 两个闭包。`DW_OP` 的操作数和操作码都从 `expr` 顺序读取（`readByte`、`readUint`，见 `op.go:49-67`）；`readUint` 按小端读定长整数，`DW_OP_const*`、`DW_OP_addr` 等操作码由它取操作数。循环每轮读出一个操作码，再按操作码执行对应的栈操作（`op.go:69` 开始的主循环）。执行到表达式末尾后，栈顶就是结果（`op.go:364-367`）：

```go
	if len(stack) == 0 {
		return 0, fmt.Errorf("expression produced no result")
	}
	return stack[len(stack)-1], nil
```

因此这里的求值模型可以概括为：

- 栈元素统一是 `uint64`，没有类型标签，也没有位宽信息；算术按 64 位补码进行；
- 操作码从表达式字节流里读，操作数也跟着操作码从同一个流里读；
- 操作码对栈做压栈、弹栈、复制、交换、算术、比较和有限的前向跳转；
- 表达式执行完，取栈顶作为返回值；栈空或有指令不支持时返回错误；
- 运行时所需的值（寄存器、内存、CFA）全部来自 `OpContext`。

LEB128 操作数的读取在 `op.go:371-409` 的 `readULEB`/`readSLEB` 中实现。`readSLEB` 在最后一个字节最高位为 1 时做符号扩展，因此 `DW_OP_breg` 的负偏移可以正确还原成 `int64` 再参与地址计算。

#### 支持哪些操作码

`op.go` 的 `switch` 覆盖了下面这些指令。表中列出的是本章实现实际执行的分支，而不是 DWARF 标准的完整操作码表：

| 类别 | 操作码 | 实现位置与要点 |
| --- | --- | --- |
| 压栈常量 | `DW_OP_lit0..31`、`DW_OP_const1u/2u/4u/8u`、`DW_OP_const1s/2s/4s/8s`、`DW_OP_constu`、`DW_OP_consts` | `op.go:76-77`、`114-158`。定长整数按小端读取，有符号形式做符号扩展；`constu`/`consts` 读 ULEB128/SLEB128；结果统一压成 `uint64` |
| 寄存器与地址 | `DW_OP_reg0..31`、`DW_OP_regx`、`DW_OP_breg0..31`、`DW_OP_bregx`、`DW_OP_fbreg`、`DW_OP_call_frame_cfa`、`DW_OP_addr` | `op.go:79-95`、`314-341`。`reg`/`regx` 只记录 `Piece`，不压栈；`breg`/`bregx` 压 `Regs[n]+偏移`；`fbreg` 从 `Regs[0x7fffffff]` 取帧基址；`addr` 固定读 8 字节 |
| 栈操作 | `DW_OP_dup`、`DW_OP_drop`、`DW_OP_swap`、`DW_OP_over`、`DW_OP_pick` | `op.go:160-191`。栈顶索引为 0；`pick` 读 1 字节索引；`over`/`pick` 的操作码号有问题，见下文 |
| 算术与逻辑 | `DW_OP_plus`、`DW_OP_minus`、`DW_OP_mul`、`DW_OP_plus_uconst`、`DW_OP_shl`、`DW_OP_shr`、`DW_OP_and` | `op.go:193-268`。按 `uint64` 做 64 位运算；`plus_uconst` 读 ULEB128；`shr` 是逻辑右移；`DW_OP_and` 的操作码号有问题 |
| 比较与控制 | `DW_OP_eq`、`DW_OP_bra`、`DW_OP_skip` | `op.go:270-312`。`eq` 压入 0 或 1；`bra` 弹出条件后按 2 字节有符号偏移跳转；`skip` 无条件跳转；偏移为负时报错 |
| 复合位置与值 | `DW_OP_piece`、`DW_OP_stack_value` | `op.go:343-357`。`piece` 读 ULEB128 大小后记录为 `Piece`；`stack_value` 把栈顶记录为 8 字节值片段 |

遇到不支持的操作码时，`default` 分支不会静默跳过，而是返回带操作码号和名字的错误（`op.go:359-360`）：

```go
	default:
		return 0, fmt.Errorf("unsupported DW_OP 0x%02x (%s)", op, opcodeName(op))
```

`opcodes.go` 里的 `opcodeName` 只是一张名字表，供错误信息和调试输出使用，不参与求值；它的名字和 `op.go` 的分支是一一对应的（`opcodes.go:3-85`）。对范围编码的指令，它返回不带具体编号的名字：`0x30-0x4f` 叫 `DW_OP_lit`，`0x50-0x6f` 叫 `DW_OP_reg`，`0x70-0x8f` 叫 `DW_OP_breg`，其余未知值叫 `DW_OP_unknown`。

#### 一次求值的栈变化

`pkg/dwarf/op_test.go:9-18`（tag `ch8.4.2`）：

```go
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

这段测试故意直接用三个裸字节验证栈机：`0x30+20 = 0x44` 是 `DW_OP_lit20`，`0x30+22 = 0x46` 是 `DW_OP_lit22`，`0x22` 是 `DW_OP_plus`。执行过程是：

1. 读 `0x44`，压入 20，栈为 `[20]`；
2. 读 `0x46`，压入 22，栈为 `[20, 22]`；
3. 读 `0x22`，弹出 22 和 20，压入 42，栈为 `[42]`；
4. 表达式结束，返回栈顶 42。

寄存器偏移和内存解引用分别由另外的测试验证。`op_test.go:22-31` 用 `OpContext{Regs: map[uint64]uint64{1: 0x1000}}` 求值 `[]byte{0x71, 0x08}`：`0x71` 是 `DW_OP_breg1`，`0x08` 是 SLEB128 的 `+8`，结果是 `0x1008`；`op_test.go:35-44` 用 `[]byte{0x71, 0x78}` 验证 `0x78` 作为 SLEB128 表示 `-8`，结果是 `0x0ff8`。

`op_test.go:48-61` 则验证 `DW_OP_deref`：

```go
	c := &OpContext{
		Mem: func(addr uint64) ([]byte, error) {
			return []byte{0x78, 0x56, 0x34, 0x12, 0, 0, 0, 0}, nil
		},
	}
	v, err := c.Eval([]byte{0x03, 0x00, 0x20, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x06})
```

`0x03` 是 `DW_OP_addr`，后面跟着 8 字节小端地址 `0x2000`；`0x06` 是 `DW_OP_deref`，它弹出地址并调用 `Mem`，把读到的 8 字节按小端解释为 `0x12345678`。`op_test.go:64-73` 还验证了 `0x9c`（`DW_OP_call_frame_cfa`）直接返回 `OpContext.CFA`，`op_test.go:76-81` 验证 `0xff` 会得到 unsupported 错误。

#### 能力边界

这份实现是明确的裁剪版，读代码时要把下面这些限制和源码里的注释分开看：

- **没有实现完整操作码表。** 前面理论部分列出的 `DW_OP_abs`、`DW_OP_div`、`DW_OP_mod`、`DW_OP_neg`、`DW_OP_not`、`DW_OP_or`、`DW_OP_xor`、`DW_OP_rot`、`DW_OP_xderef`、`DW_OP_xderef_size`、`DW_OP_deref_size`、`DW_OP_shra`，以及六个关系运算里除 `eq` 以外的部分、`DW_OP_nop` 和 `DW_OP_implicit_value`、`DW_OP_entry_value` 等（DW_OP_implicit_value 为 DWARF v4，DW_OP_entry_value 为 DWARF v5），都没有对应的分支。它们会走 `default` 返回 unsupported。
- **有三个操作码的编号与标准表不一致。** 对照 DWARF v4 操作码表：`0x1a` 是 `DW_OP_and`，`0x1b` 是 `DW_OP_div`，`0x27` 是 `DW_OP_xor`。而 `op.go` 把 `0x1a` 解释成 `DW_OP_over`，把 `0x1b` 解释成 `DW_OP_pick`，把 `0x27` 解释成 `DW_OP_and`；标准的 `DW_OP_over`（`0x14`）和 `DW_OP_pick`（`0x15`）反而没有分支。`opcodes.go` 里的名字也沿用了这套映射。这不是“只实现了一部分指令”的有意裁剪，而是编号写错导致的实现 bug：真实表达式里的 `DW_OP_and` 会被当成栈操作，`DW_OP_div` 会被当成带操作数的 `pick` 并消耗后续字节，`DW_OP_xor` 会被按位与。本章的测试没有覆盖这三个指令。
- **`DW_OP_regN`/`DW_OP_regx` 目前只记录片段，不压栈。** 源码在 `op.go:79-80` 和 `314-319` 把寄存器号写进 `c.Pieces`，`stack` 保持不变。因此一个只有 `DW_OP_reg0` 的表达式在 ch8.4.2 会走到 `expression produced no result` 错误。寄存器中存的是变量的值而不是地址；ch9.2.20 的变量求值仍把 `Eval` 的结果当作内存地址，没有按 `Pieces` 分流，所以寄存器传参的变量在这一版还不能按值读取（见下一节）。
- **`DW_OP_stack_value` 和 `DW_OP_piece` 只做了“记录”，没有完成复合位置语义。** `stack_value` 会弹掉栈顶并记成 `Piece{Kind: 'v', Bytes: 8}`，没有把值留在栈上；所以 `DW_OP_lit5 DW_OP_stack_value` 这样的表达式最后会因栈空报错。`piece` 的 `pop` 错误被忽略（`v, _ := pop()`），片段统一记成 `'v'`，`Piece` 注释里的 `'m'`（内存片段）在实现中从未产生。跨寄存器/跨内存的拼接留给后续章节；ch9.2.20 的变量求值也没有消费这些片段，仍把 `Eval` 的结果当作地址。
- **地址宽度和字节序写死。** `DW_OP_addr` 固定读 8 字节（`op.go:90-95`），`DW_OP_deref` 固定从 `Mem` 的结果里读 8 字节并按小端解释（`op.go:97-112`），`DW_OP_reg*` 记录的片段大小也固定是 8 字节。这套代码面向 linux/amd64，不能直接用于 32 位或大端目标。
- **分支只支持向前跳。** `DW_OP_skip`/`DW_OP_bra` 的操作数按 `int16` 解释，但代码显式拒绝负偏移（`skip < 0`，见 `op.go:285-312`），因此循环或回跳不支持；向上跳转的边界也只在表达式长度范围内检查。
- **`DW_OP_fbreg` 依赖内部约定。** 帧基址不是从某个真实寄存器读，而是取 `Regs[0x7fffffff]`（`op.go:332-338`）。这个槽位不是 DWARF 寄存器编号，是 godbgv2 留给上层的约定；如果上层不填，读到的就是 0。第 9 章在变量求值前把函数的 `DW_AT_frame_base` 求值结果放进这个槽位。
- **`Eval` 不会清空 `Pieces`。** 每次调用会初始化 nil 的 `Regs`，但 `Pieces` 只在追加。同名上下文连续求值会让片段累积；第 9 章每次变量求值都新建 `OpContext`，所以没有这个问题，但如果复用上下文就要自己重置。
- **测试覆盖有限。** `op_test.go` 只有 6 个测试：`lit+plus`、`breg` 正负偏移、`deref`、`call_frame_cfa`、unsupported。常量、分支、栈操作、`piece`、`stack_value`、register-only 表达式都没有测试；上面的编号问题也没有测试能发现。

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

### godbgv2 实现：.debug_loc 位置列表

ch8.4.2 的 `pkg/dwarf/loclist.go` 实现了一个 v4 `.debug_loc` 的最简解析器和按地址查询接口，测试在 `pkg/dwarf/loclist_test.go`。在这个 tag 中，它同样只有测试调用，没有接入 `pkg/proc`。

先把两个容易混淆的 section 分开：

- `.debug_loc` 保存的是**位置列表**。每个普通条目由一段地址区间和一段位置表达式组成，回答的是“变量在某个 PC 区间里位于哪里”。
- `.debug_ranges` 保存的是**地址范围列表**，条目不携带位置表达式，通常被 DIE 的 `DW_AT_ranges` 属性引用，回答的是“某个 DIE 或函数覆盖了哪些地址区间”。它和变量位置列表不是同一种数据，也不能拿来做位置列表的替代。

在 ch8.4.2 的 `pkg/dwarf` 里还没有 `.debug_ranges` 的解析器；`pkg/dwarf/reader.go:121-139` 的 `EntryRange` 只处理 `DW_AT_low_pc`/`DW_AT_high_pc` 这种连续区间，遇到 `DW_AT_ranges` 会返回 `ok=false`。到 tag `ch9.2.20`，变量打印的全局变量查找仍是按名字调用 `reader.FindGlobalVariable(name)`（`pkg/proc/variables.go:77-84`），还没有读取 `.debug_ranges` 按 PC 筛选同名全局变量。就本章和 `ch9.2.20` 这条链路而言，`.debug_loc` 和 `.debug_ranges` 仍是两种不同的数据，不能互相替代。

#### 记录结构与按地址查询

`pkg/dwarf/loclist.go:8-37`（tag `ch8.4.2`）：

```go
// LoclistEntry 位置列表中的一条记录：地址范围 [Start, End) 内
// 变量位于表达式 Expr 描述的位置（ch8.4.2）。
type LoclistEntry struct {
	Start uint64
	End   uint64
	Expr  []byte
}

// Loclist 位置列表
type Loclist struct {
	entries []LoclistEntry
}

// EntryFor 返回覆盖地址 addr 的记录（无则返回 nil）
func (l *Loclist) EntryFor(addr uint64) *LoclistEntry {
	for i := range l.entries {
		e := &l.entries[i]
		if addr >= e.Start && addr < e.End {
			return e
		}
	}
	return nil
}

// Entries 返回全部记录
func (l *Loclist) Entries() []LoclistEntry {
	return l.entries
}
```

`LoclistEntry` 只有三个字段：`Start`、`End` 和原始表达式字节 `Expr`。区间是左闭右开的 `[Start, End)`；`Expr` 没有在解析时求值，后面交给 `OpContext.Eval`。

`EntryFor` 从前往后线性扫描，遇到第一个满足 `Start <= addr < End` 的条目就返回它的指针，找不到返回 `nil`。它假设各条目不重叠或重叠时先出现的优先，不做二分查找，也不检查条目是否按地址排序。`Entries` 直接返回内部切片，不是拷贝；调用方修改切片会影响 `Loclist` 自身。

#### 解析 v4 .debug_loc

`pkg/dwarf/loclist.go:39-45` 的注释给出了格式，主体在 `61-99`：

```go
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
		if start == ^uint64(0) && end == 0 {
			// 基址选择项：下一条记录的地址需加上该基址（v1 教学版
			// 仅记录基址，实际应用见 ch9.2.33）
			base = 0
			_ = base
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
			Start: start,
			End:   end,
			Expr:  data[:exprLen],
		})
		data = data[exprLen:]
	}
```

`readAddr` 按 `addrSize` 字节小端读地址（`loclist.go:48-58`），每一步先读起始地址、再读结束地址，然后读 2 字节小端的表达式长度，最后读对应长度的表达式字节。`(0, 0)` 是结束标记；数据在需要时被截断会返回 `unexpected end of loclist` 错误。`Expr` 直接切片自传入的 `data`，没有复制，调用方要保证这块数据在列表使用期间有效（Go 的切片会保持底层数组存活）。代码摘录中注释仍写着 `ch9.2.33`，那是 tag `ch8.4.2` 打标签时对后续章节的旧编号引用；按重编号后的对应关系，它指的是现在的 ch9.2.20（变量打印），下文统一写 ch9.2.20。

#### 基址选择项的真实处理

这段代码在 `77-82` 行有一个“基址选择项”分支，但它并没有真正实现 DWARF 的基址选择：

- 在 DWARF v4 中，位置列表的基址选择项由**两个地址长度的值**组成：第一个是最大的可表示地址（全 1），第二个是新的基址地址。代码却用 `start == ^uint64(0) && end == 0` 判断，条件是“第二个值为 0”；真正的选择项第二个值通常是基址本身，不会命中这个分支。若不命中，代码会把它当作普通条目继续读 2 字节表达式长度，整个后续解析就会错位。
- 即使恰好命中（基址为 0），分支也只是把局部变量 `base` 赋成 0，然后 `continue`。`base` 在 `93-97` 行构造 `LoclistEntry` 时根本没有参与计算，`Start` 和 `End` 存的是 section 中原封不动的两个值。所以代码注释里说的“后续地址加上基址”并没有发生。
- 解析器也没有默认加上编译单元（CU）的基址。换句话说，它假定传入的数据中地址已经是可直接与当前 PC 比较的绝对地址，这与上面理论部分说的“起始/结束地址相对于编译单元基址”并不一致。

这一点解释了第 9 章为什么读取 `sec.Data()` 后把它整体传给 `ParseLoclist(data, 8)`（`pkg/proc/variables.go:92-117`，tag `ch9.2.20`）：它依赖 section 内容已经被链接/重定位成绝对地址。值得注意的是，ch9.2.20 的 `case int64` 分支虽然拿到了 `loclistptr` 的偏移 `v`，却没有使用它，也没有做偏移越界检查，而是从 `.debug_loc` 开头解析；如果文件里有多个位置列表或目标列表不在 section 开头，这里会取错。如果遇到带非零基址选择项的 `.debug_loc`，ch8.4.2 的解析器不能正确处理；后续版本才在调用侧补上按偏移切片、在解析侧改为 `base = end` 并把 `base + start`、`base + end` 存入条目。阅读本章时应以 tag `ch8.4.2` 的这段代码为准。

另外，基址判断用了 `^uint64(0)`，只在 `addrSize == 8` 时成立；如果传 4，读出的全 1 地址是 `0x00000000ffffffff`，并不等于 `^uint64(0)`。当前调用方一律传 8。

#### 测试

`pkg/dwarf/loclist_test.go:10-33` 的 `buildLoclist` 用合成数据构造一个列表：

- `[0x1000, 0x2000)` 对表达式 `DW_OP_lit20 DW_OP_lit22 DW_OP_plus`（3 字节）；
- `[0x2000, 0x3000)` 对表达式 `DW_OP_call_frame_cfa`（1 字节）；
- 最后补两个 0 地址作为结束标记。

`TestParseLoclist`（`loclist_test.go:36-61`）断言 `Entries()` 长度为 2、`EntryFor(0x1500)` 返回 3 字节表达式、`EntryFor(0x2500)` 返回 1 字节表达式、`EntryFor(0x5000)` 返回 `nil`。`TestLoclistEval`（`64-79`）把解析和求值串起来：

```go
	l, err := ParseLoclist(buildLoclist(t, 8), 8)
	if err != nil {
		t.Fatalf("ParseLoclist error: %v", err)
	}

	e := l.EntryFor(0x1500)
	c := &OpContext{}
	v, err := c.Eval(e.Expr)
	if err != nil {
		t.Fatalf("Eval error: %v", err)
	}
	if v != 42 {
		t.Fatalf("expect 42, got %d", v)
	}
```

这说明 ch8.4.2 的两个组件已经能接起来：`ParseLoclist` 产出条目，`EntryFor` 按 PC 选条目，`Eval` 再把 `Expr` 求成结果。但测试用的是 8 字节地址、绝对地址和手写合成数据，没有真实 ELF 的 `.debug_loc`、没有基址选择项、没有重叠区间或乱序区间，也没有测试错误路径。

#### 能力边界

- **只解析 v4 `.debug_loc`。** 不支持 DWARF v5 的 `.debug_loclists`，也没有支持 loclistptr 的 DWARF5 编码形式。
- **不做基址和重定位。** 如上一小节所述，`base` 没有参与地址计算，CU 基址、加载基址和重定位都没有处理；`Start`/`End` 就是 section 里的原值。
- **地址宽度假定为 8 字节。** 虽然 `ParseLoclist` 接受 `addrSize` 参数并在 `readAddr` 中使用，但基址判断的全 1 比较只在 8 字节时成立；当前所有调用都传 8。表达式长度固定用 2 字节小端（`u16`）。
- **不做区间校验。** 不检查 `Start < End`、不检查条目有序、不检查区间重叠；`EntryFor` 线性扫描并返回第一个匹配项，重叠时行为取决于条目顺序。
- **查询是 O(n) 线性扫描。** 对教学用的少量条目足够，没有为大量局部变量做索引。
- **`Entries` 和 `Expr` 不复制数据。** `Entries` 直接返回内部切片，`Expr` 直接切片自分节数据；调用方需要保持数据有效，并注意不要意外修改它们。
- **ch8.4.2 中没有生产调用方。** `ParseLoclist`/`Loclist` 只在测试中出现；第 9 章才把它接到 `DW_TAG_variable` 的 `DW_AT_location` 上。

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

### godbgv2 实现：与第9章变量打印的衔接

第9章的变量打印（书稿 `godbg> vars`，9.2.20；godbgv2 中变量定位代码的注释和当前 tag 都使用 ch9.2.20）把本章的求值器和位置列表用在了变量值读取上。以 tag `ch9.2.20` 的 `pkg/proc/variables.go` 为例，一次变量求值的路径是：

1. 找到变量 DIE 和它的类型 DIE；
2. 读 `DW_AT_location` 属性。属性值可能是一个 `[]byte`（内联的 exprloc 位置表达式），也可能是一个 `int64`（loclistptr，`.debug_loc` 里的偏移）；
3. 如果是 loclistptr，就读取 `.debug_loc` 分节、调用 `ParseLoclist(data, 8)`，再用当前 PC 调 `EntryFor` 取得覆盖该 PC 的那条记录，最后取出它的 `Expr`；ch9.2.20 没有使用属性中的偏移 `v`，细节见上一节；
4. 计算当前栈帧的 CFA（来自 `.debug_frame` 的栈帧规则），准备寄存器值映射和内存读取回调，构造 `OpContext`；
5. 调用 `OpContext.Eval(expr)` 求值。对内存位置，栈顶结果就是变量地址；随后按类型从该地址读内存并渲染；
6. 如果表达式只描述寄存器，`Eval` 会因栈空报错；`ch9.2.20` 还没有把寄存器片段按值处理的路径（见下文）。

第 3 步就是本章 `Loclist`/`EntryFor` 的直接用途。`pkg/proc/variables.go:93-117`（tag `ch9.2.20`）把两种属性形式接在了一起：

```go
	switch v := entry.Val(stddwarf.AttrLocation).(type) {
	case []byte: // class exprloc
		expr = v
	case int64: // class loclistptr：偏移指向 .debug_loc 中的位置列表
		sec := t.bi.f.Section(".debug_loc")
		...
		locs, err := godbgdwarf.ParseLoclist(data, 8)
		...
		e := locs.EntryFor(pc)
		...
		expr = e.Expr
	default:
		return nil, fmt.Errorf("variable %q has no location description", name)
	}
```

这里省略了 section 缺失、解析失败和 `EntryFor` 返回 nil 时的错误处理；它们会让变量求值失败，而不是返回一个假位置。ch9.2.20 的 `case int64` 分支也没有检查偏移 `v`。

第 4、5 步把本章 `OpContext` 的字段填满：

- **Regs**：由当前线程的寄存器构造，键是 DWARF 寄存器编号（`dwarfRegisters(regs)`，见 `variables.go:125`）。
- **CFA**：由 `.debug_frame` 的 CfaRule 计算。规则可能是“基准寄存器 + 偏移”，也可能本身是一个位置表达式；后者还要再用 `OpContext` 求一次（`variables.go:160-188` 的 `cfaForPC`）。
- **Mem**：指向 `readTargetMemory`，它从被调试进程读 8 字节（`variables.go:190-198`）。本章 `DW_OP_deref` 正是通过这个回调读取指针指向的对象。
- **帧基址**：`DW_OP_fbreg` 需要 `Regs[0x7fffffff]`。第9章在求值变量位置之前，先找到当前函数的 DIE，取它的 `DW_AT_frame_base` 属性，用 CFA 和寄存器求值，再把结果放进这个槽位（`variables.go:127-137`）：

```go
	if fnEntry, err := reader.FindFunction(fn.Name); err == nil {
		if fbExpr, ok := fnEntry.Val(stddwarf.AttrFrameBase).([]byte); ok && len(fbExpr) > 0 {
			fbCtx := &godbgdwarf.OpContext{Regs: dregs, Mem: t.readTargetMemory, CFA: cfa}
			if fb, err := fbCtx.Eval(fbExpr); err == nil {
				dregs[0x7fffffff] = fb
			}
		}
	}
```

Go 编译器通常把 `DW_AT_frame_base` 生成成 `DW_OP_call_frame_cfa`，所以这条路径在 Go 程序上通常就是“把 CFA 放进约定槽位”。如果函数没有该属性，或者它的求值失败，槽位保持 0，后续 `fbreg` 计算出的地址就会偏；这是实现约定带来的边界，不是 DWARF 标准规定的行为。

**寄存器中存放变量值的情况**在 `ch9.2.20` 还没有被处理。ch8.4.2 的 `Eval` 对只有 `DW_OP_regN` 的表达式记录完 `Piece` 后会因栈空报错；`ch9.2.20` 的 `pkg/dwarf/op.go:364-365` 仍是同样的错误路径，`pkg/proc/variables.go` 里也没有读取 `OpContext.Pieces` 的分支，`Eval` 的结果被统一当作内存地址。后续修订才在 `Eval` 末尾补上从 `Pieces` 里找 `'r'` 片段并返回寄存器值的回退，并在变量求值处按单寄存器片段把结果当成值而不是地址。就 `ch9.2.20` 而言，寄存器传参的变量在函数入口处还不能这样读取；`DW_OP_stack_value`、`DW_OP_piece` 的完整消费同样留待后续。

另外要注意，`ch9.2.20` 的全局变量查找目前只是按名字调用 `reader.FindGlobalVariable(name)`（`variables.go:77-84`），还没有读取 `.debug_ranges` 按 PC 筛选同名全局变量；`.debug_ranges` 是地址范围列表，不能当作位置列表使用。后续版本才把 `.debug_ranges` 接入同名全局变量的筛选。

把这些环节收在一起看：本章的 `OpContext` 提供表达式执行规则，`Loclist` 提供“当前 PC 该用哪段表达式”的选择；第9章负责把寄存器、内存、CFA 和帧基址填进上下文，再把求值结果按类型读成变量值。理解这条分工，比单独记住某个操作码更重要。

> ps：本章引用的 `pkg/dwarf/op.go`、`pkg/dwarf/opcodes.go`、`pkg/dwarf/loclist.go` 及对应测试取自 [hitzhangjie/godbgv2](https://github.com/hitzhangjie/godbgv2) 的 tag `ch8.4.2`（commit `6af44a5`）；第9章调用侧取自 tag `ch9.2.20`。按本章 tag 的代码，基址选择项尚未真正实现，且三个栈/逻辑操作码的编号与 DWARF 标准不一致，阅读时需留意。

### 本节小结

本文介绍了DWARF中的位置描述机制。我们了解到DWARF使用位置表达式和位置列表两种方式来描述变量的位置信息:

- 位置表达式是一种基于栈的后缀表达式,通过一系列操作来计算出变量的实际地址
- 位置列表则用于描述变量在其生命周期内可能发生变化的位置信息,通过PC范围和对应的位置表达式来表示

这种灵活的位置描述机制使得调试器能够准确地定位和访问程序中的变量,即使在编译优化、寄存器分配等情况下也能正确工作。编译器在生成调试信息时,能够根据变量的存储安排直接生成对应的位置表达式或位置列表。

回到 godbgv2：ch8.4.2 的 `Eval` 是一个裁剪过的 64 位栈机，只覆盖常用 DW_OP 的一个子集；`loclist.go` 只解析 v4 `.debug_loc` 的基本记录，基址选择项没有真正实现；两者在这个 tag 中只有测试调用，到第9章才由 `pkg/proc/variables.go` 接上寄存器、内存、CFA 和帧基址，变成变量打印中的地址/值求值。阅读这份实现时，既要知道它已经能完成什么，也要清楚它还没有覆盖哪些 DWARF 语义。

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
