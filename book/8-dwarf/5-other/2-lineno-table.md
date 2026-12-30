## 行号表（Line Number Table）

### 功能介绍

符号级调试器需要建立源代码位置与机器指令地址之间的映射关系。有了这种映射关系，调试器就可以实现如下操作：

- 把源代码位置（文件名、行号，需要时还有列号）转换成对应的机器指令地址，从而在该地址处设置断点，或者从该地址开始反汇编；
- 把当前执行的机器指令地址（PC）反向转换成源代码位置，这样无论是逐指令执行还是逐语句执行，都可以显示出当前源码位置；
- 不仅可以做机器指令级别的逐指令执行，还可以做源代码级别的逐语句执行，因为确定了下一行语句对应的指令地址之后，就可以按源代码语句单步。

**行号表记录可执行程序中机器指令地址与源文件位置之间的映射关系**，源码级调试直接依赖这张表。每个编译单元都有自己的行号信息，存放在目标文件的 **.[z]debug_line** section 中。`.debug_info` 里编译单元 DIE 的 `DW_AT_stmt_list` 给出这段信息在 `.debug_line` 中的偏移（DWARF v4 规范 3.1.1 节）。

本节的讲法分两层：前半部分按 DWARF v4 规范和附录 D.5 的例子讲清行号表、行号程序与状态机；后半部分对照 godbgv2 的 `pkg/dwarf/line.go`，看这些概念在自研解析器里如何落地。规范以 v4 为例，代码则按目标文件中的 `version` 字段兼容 v2–v5。

### 存储结构

**行号表的结构可以形象地理解为一个矩阵**，其中每一行对应一条要记录的机器指令，包含以下关键信息。下面这张图是这种矩阵的一种打印结果，各列的含义与 DWARF v4 的 6.2 节大体一致，这里按 v4 说明。

<img alt="line_num_table" src="assets/line_num_table.png" width="480px"/>

- **Address**：这一列是机器指令的地址。
- **File**：这一列是该指令对应的源文件。
- **Line**：这一列是源文件中的行号。
- **Col**：这一列是源文件中的列号。0 表示语句从该行的行首开始。
- **Stmt**：这一列表示当前指令地址是不是建议在对应源代码语句上下断点的位置。DWARF v2 把它定义为语句的起始指令；DWARF v4 改为建议的断点位置。建议断点用来代表一行、一条语句，或者语句中语义上可以分开的一部分。
- **Block**：这一列表示当前指令是不是基本块的第一条指令。基本块是一段连续的指令，只有第一条可以作为跳转目标，只有最后一条可以转移控制。
- **End**：这一列表示当前地址是不是一段连续指令结束之后的第一个字节。它为真时，同一行里的其他列没有意义。
- **Prolog**：这一列表示当前地址是不是函数入口断点应该停下的位置。DWARF v2 的行号表里没有这一列，本节按 v4 保留它。
- **Epilog**：这一列表示当前地址是不是函数退出断点应该停下的位置。DWARF v2 的行号表里没有这一列，本节按 v4 保留它。
- **ISA**：这一列表示当前指令使用的指令集。0 表示该体系结构的默认指令集。DWARF v2 的行号表里没有这一列，本节按 v4 保留它。
- **discriminator**：这一列用来区分同一源文件、同一行、同一列上的多个块；该位置只有一个块时，值为 0。DWARF v4 起才有这一列，上图没有画出。

行号表建立的是机器指令地址与源代码位置之间的双向映射关系。调试器要在某行源码处设置断点时，可以查询行号表，找到对应的指令地址；程序停在某个 PC 时，也可以根据当前指令地址反查对应的源码位置。

### 数据压缩

程序中的指令数量很大。若在行号表中为每条指令都单独保留一行来存放映射关系，行号表的体积就会非常大。DWARF v4 使用两种办法来缩小这张表（详见 DWARF v4 6.2 节）。

第一种办法是删掉重复的行。v2 比较的列是 `file`、`line`、`column`。与紧挨着的前一行相比，这些列都相同的行被删掉；被删掉的行不会是源码语句的起始（6.2）。一条源码语句若对应多条机器指令，而这些指令的文件、行、列又相同，行号表里就只留下语句起始那一行。v4 才把 `discriminator` 加入这组比较。

第二种办法是不把行号表逐行落盘，而设计一套字节码，由调试器里的一个有穷状态机执行。执行过程中，状态机在需要记录的地址上向行号表录入一行，完整的行号表就这样重建出来。字节码构成的行号表程序，比把每一行都存下来更小，主要是因为：

- 相邻行里没有变化的列，不重复存储；
- 行号、列号等使用增量编码，即只存储与前一条记录的差值，这样通常只需要更少的位数；
- 常见模式下，行号增量 + 地址增量 + 录入一行，用一条单字节的特殊操作码来编码；

这套字节码指令构成的程序称为**行号表程序**（line number program）。`.debug_line` 里存放的是程序头和行号程序；行号表是状态机执行行号程序之后得到的结果，并不在目标文件里单独存放。

### 详细设计

下面先列出阅读后面例子时要用到的名词、寄存器、三类操作码、程序头和特殊操作码公式。后面的例子用 DWARF v4 附录 D.5 的同一段 8086 机器码，说明字节码指令构成的行号表程序如何生成、字节码指令如何排列，再让状态机执行这个行号表程序。

本节以 **DWARF v4 的行号信息**为准，程序头里的 `version` 取 4（7.21 节）。这个 `version` 只描述行号信息，与 `.debug_info` 单元头里的 DWARF 版本是两个字段（6.2.4）。DWARF v2 规定这个字段取 2，DWARF v4 规定它取 4。

#### 常用术语

- **状态机**（state machine）：调试器一侧用来执行行号程序的假想机器。它逐条解释字节码，在需要记录的时刻向行号表录入一行。
- **行号程序**（line number program）：一个编译单元的行号字节码。状态机执行这段字节码，得到该编译单元的行号表。
- **基本块**（basic block）：行号程序里使用的概念，用来标明机器指令的控制流边界。它指一段连续的指令：只有第一条可以作为跳转目标，只有最后一条可以转移控制；过程调用算作离开基本块，因此调用指令是基本块的最后一条指令。基本块不要求对应某一种源码结构。
- **序列**（sequence）：描述的是目标机器指令，不是行号程序。它指地址连续的一段目标机器指令。一个编译单元可以生成多段互不连续的指令，因此不能假定该编译单元的全部指令都连续存放；行号程序必须能结束一段这样的机器指令，再开始下一段。

后文里，`basic_block` 寄存器和 `DW_LNS_set_basic_block` 标记的是行号程序所记录的基本块入口；`end_sequence` 和 `DW_LNE_end_sequence` 结束的是一段目标机器指令。

> ps: 一个基本块一定落在地址连续的机器指令之中，但一段地址连续的机器指令里可以有多个基本块。读后面的例子时，不必先把这层关系抠细。

#### 状态机寄存器

DWARF v4 的行号状态机有下列寄存器（DWARF v4 的 6.2.2 节）。`address`、`file`、`line`、`column`、`is_stmt`、`basic_block`、`end_sequence` 在 v2 中已经存在。`prologue_end`、`epilogue_begin`、`isa`、`op_index`、`discriminator` 是 v2 里没有的寄存器，本节按 v4 使用它们。

- `address`：对应前面矩阵的 Address 列，是编译器为当前指令生成的程序计数器值。
- `op_index`：无符号整数，表示一条 VLIW 指令内部的操作下标，第一条操作的下标是 0。前面的矩阵示意图没有单独画出这一列。`address` 与 `op_index` 合在一起称为操作指针。VLIW 以外的架构上 `op_index` 恒为 0。本书讨论的 ELF/Linux 目标（包括 amd64）上，一条指令对应一个操作，头部的 `maximum_operations_per_instruction` 为 1，操作指针就是 `address`。
- `file`：对应前面矩阵的 File 列。无符号整数，表示当前指令对应的源文件，是程序头文件表中的序号。序号从 1 起，1 是第一项。
- `line`：对应前面矩阵的 Line 列。无符号整数，表示源码行号。行号从 1 起。编译器可以在无法把指令归到任何源码行时写入 0。寄存器的初值是 1。
- `column`：对应前面矩阵的 Col 列。无符号整数，表示源码列号。列号从 1 起。0 表示语句从该行的左端开始。
- `is_stmt`：对应前面矩阵的 Stmt 列。布尔值。在 DWARF v4 中表示当前指令是建议的断点位置，用来代表一行、一条语句，或语句中语义上独立的一部分。v2 的定义是当前指令是语句的起始。指令按源码顺序生成、并且行号程序不再修改 `is_stmt` 时，被录入的每一行都是该行源码的建议断点（6.2.4）。
- `basic_block`：对应前面矩阵的 Block 列。布尔值，表示当前指令是基本块的第一条指令。
- `end_sequence`：对应前面矩阵的 End 列。布尔值，表示当前 `address` 是某一 sequence 结束后的第一个字节。它为 true 时，同一行里的其他信息没有意义（DWARF v4 的 6.2.2 节）。
- `prologue_end`：对应前面矩阵的 Prolog 列。布尔值，表示当前地址是函数入口断点应该停下的位置之一：帧已经建立，语言规定的局部声明处理已经完成，函数的第一条语句尚未执行。这样的位置可以有多个。
- `epilogue_begin`：对应前面矩阵的 Epilog 列。布尔值，表示当前地址是函数退出断点应该停下的位置之一：最后一条语句已经执行完，帧尚未拆除，局部变量仍可查看。这样的位置可以有多个。
- `isa`：对应前面矩阵的 ISA 列。无符号整数，表示当前指令使用的指令集。0 表示该体系结构的默认指令集。
- `discriminator`：对应 DWARF v4 在矩阵中增加、示意图里没有画出的那一列。无符号整数，由产生调试信息的编译器分配，用来区分同一源文件、同一行、同一列上的多个块。该源码位置只有一个块时，值为 0。

每条 sequence 开始时，寄存器取下图的初值。`DW_LNE_end_sequence` 录入结束行之后，也会把寄存器恢复成这组初值。

<img alt="regs_initial_states" src="assets/line_num_table_registers_initial_states.png" width="480px"/>

`is_stmt` 的初值来自程序头的 `default_is_stmt`，其余寄存器与头部参数无关。

#### 字节码指令

行号程序中的字节码指令分为以下三类（DWARF v4 的 6.2.3 节）。三类都按同样的几项来写：操作码、操作数、编码方式、功能；需要另作说明时，再加一项其他。

1. **特殊操作码**（special opcode）

   - 操作码：一个 `ubyte`。
   - 操作数：没有操作数。
   - 编码方式：整条指令就是这一个字节。
   - 功能：同时加上行号增量、推进操作指针，并向行号表录入一行。
   - 其他：行号程序里的绝大多数指令是这一类。

2. **标准操作码**（standard opcode）

   - 操作码：一个 `ubyte`。
   - 操作数：0 个或多个 LEB128 操作数。`DW_LNS_fixed_advance_pc` 是例外，它的操作数是固定宽度的 `uhalf`。
   - 编码方式：操作码决定操作数的个数和含义。程序头的 `standard_opcode_lengths` 列出每个标准操作码有几个 LEB128 操作数。
   - 功能：由具体的标准操作码决定。各条的完整动作见 DWARF v4 的 6.2.5.2。
   - 其他：调试器即使不认识厂商扩展的操作码，也可以按 `standard_opcode_lengths` 跳过。

3. **扩展操作码**（extended opcode）

   - 操作码：采用多字节操作码设计。指令本体的第一个字节，类型是 `ubyte`。
   - 操作数：跟在这个扩展操作码后面，有没有、有几个，由该操作码决定。
   - 编码方式：多字节。第一个字节固定为 0，用来与前两类区分。随后是无符号 LEB128，表示这条指令剩余部分的字节数；这个长度不计入开头的 0，也不计入长度字段自身。剩余字节才是指令本体。
   - 功能：由具体的扩展操作码决定。各条的完整动作见 DWARF v4 的 6.2.5.3。
   - 其他：前两类放不下的指令放在这里。

例子末尾的 `DW_LNE_end_sequence` 编码为 `0x00, 0x01, 0x01`：`0x00` 是扩展操作码标记，`0x01` 表示后面还有 1 字节，最后一个 `0x01` 是 `DW_LNE_end_sequence` 的编号。

会向行号表录入一行的指令，是特殊操作码、`DW_LNS_copy` 和 `DW_LNE_end_sequence`。`DW_LNS_advance_pc` 只移动操作指针，并不录入新的一行。标准操作码和扩展操作码的完整动作见 DWARF v4 的 6.2.5.2 与 6.2.5.3。本节例子执行的是 `DW_LNS_advance_pc`、特殊操作码和 `DW_LNE_end_sequence`。

#### 行号程序头

行号信息怎样编码最省空间，和目标机器的指令长度、是否做指令调度有关。每个编译单元的行号程序前面有一个头部，调试器靠它解码并执行后面的字节码。DWARF v4 的头部按下列顺序排列（DWARF v4 的 6.2.4 节）。

- `unit_length`（initial length）：本编译单元行号信息的字节数，不包含这个字段自身（7.2.2）。
- `version`（`uhalf`）：行号信息的版本号。DWARF v4 规定为 4。
- `header_length`：从本字段结束处到行号程序第一个字节的字节数。32 位 DWARF 格式中是 4 字节无符号整数，64 位 DWARF 格式中是 8 字节无符号整数（7.4）。
- `minimum_instruction_length`（`ubyte`）：目标机器指令的最小字节长度。修改 `address` 和 `op_index` 时，与 `maximum_operations_per_instruction` 一起参与计算。
- `maximum_operations_per_instruction`（`ubyte`）：一条指令里最多能编码多少个操作。非 VLIW 架构上此字段为 1，`op_index` 恒为 0。
- `default_is_stmt`（`ubyte`）：`is_stmt` 的初值。指令按源码顺序生成时，传统做法是把它设为 true，并且在行号程序中不再修改 `is_stmt`；这样行号表里每一行都是该行源码的建议断点。优化代码可以让同一行号对应行号表中的多行，其中至少一行是建议断点。标成建议断点的可以只有一行，也可以有多行，由 `DW_LNS_negate_stmt` 翻转 `is_stmt`。
- `line_base`（`sbyte`）：特殊操作码能表示的最小行号增量。
- `line_range`（`ubyte`）：特殊操作码能表示的行号增量个数。可表示的行号增量是闭区间 `[line_base, line_base + line_range - 1]`。
- `opcode_base`（`ubyte`）：第一个特殊操作码的编号。DWARF v4 的最高标准操作码是 12，所以这个字段的常见值是 13。若 `opcode_base` 小于 13，编号大于等于 `opcode_base` 的标准操作码在本编译单元中不使用，这些编码当作特殊操作码。若 `opcode_base` 大于 13，12 与第一个特殊操作码之间的编号（两端都不包括）留给厂商扩展。
- `standard_opcode_lengths`（`ubyte` 数组）：每个标准操作码的 LEB128 操作数个数。数组第一项对应操作码 1，最后一项对应操作码 `opcode_base - 1`。
- `include_directories`（路径名序列）：查找被包含文件时搜索过的路径，以一个空字节结束。编译发生时的当前目录是目录编号 0，不写入这个序列。
- `file_names`（文件项序列）：本行号信息用到的源文件。文件编号从 1 起，按出现顺序分配，`file` 寄存器保存的是这个编号。其中有一项的路径与编译单元 DIE 的 `DW_AT_name` 相同，那一项是主源文件。

#### 特殊操作码

行号程序要为编译单元建立一张行号表，用来表示该编译单元生成的目标机器指令与源码位置的对应关系。一个编译单元可以包含多条 sequence。同一条 sequence 内，操作指针不会减小；行号可以减小，流水线调度或其他优化都会把后面的指令排到更早的源码行上（6.2.5）。

DWARF v4 的每条特殊操作码对状态机依次做七件事（DWARF v4 的 6.2.5.1 节）：

1. 给行寄存器 `line` 增加一个有符号数值；
2. 通过增加 `address` 和 `op_index` 寄存器的值来更新操作指针；
3. 根据此时各寄存器的值，向行号表录入一行；
4. 将 `basic_block` 寄存器置为 false；
5. 将 `prologue_end` 寄存器置为 false；
6. 将 `epilogue_begin` 寄存器置为 false；
7. 将 `discriminator` 寄存器置为 0。

录入发生在清零之前。被录入的那一行仍带着清零前的 `basic_block`、`prologue_end`、`epilogue_begin` 和 `discriminator`；清零只影响后面的指令。`file`、`column`、`is_stmt`、`isa`、`end_sequence` 不被特殊操作码修改。

v2 的特殊操作码做到第 4 步为止，并且第 2 步只改 `address`。本节按 v4，七步都要做。

所有特殊操作码都做这同样的七步，区别只在于加到行寄存器 `line`、以及 `address` 和 `op_index` 上的数值。特殊操作码取哪一个字节，就是按要加到这三个寄存器上的数值选出来的。行号增量最大是 `line_base + line_range - 1`，也就是闭区间 `[line_base, line_base + line_range - 1]` 的右端。超出这个范围时，就不能单靠一条特殊操作码，要改用标准操作码：先用 `DW_LNS_advance_line` 加上差额，再发一条行号增量仍落在区间内的特殊操作码，或者再发 `DW_LNS_copy`，按当前寄存器向行号表录入一行。`operation advance` 表示操作指针前进时要跳过多少个操作。

**计算特殊操作码的公式如下。** DWARF v4 用头部的 `line_base`、`line_range`、`opcode_base`，把行号增量和 `operation advance` 编进一个字节：

```
opcode = (desired line increment - line_base) + (line_range * operation advance) + opcode_base
```

算得的操作码大于 255 时，也改用标准操作码。地址可以先用 `DW_LNS_advance_pc` 单独向前推进，再另发一条特殊操作码向行号表录入一行。`maximum_operations_per_instruction` 为 1 时，`operation advance` 等于地址相差的字节数除以 `minimum_instruction_length`，得到的就是操作指针要前进的距离。后文例子里，0x239 到 0x23c 相差 3 个字节、中间有两条指令，`operation advance` 取 3。

**解码特殊操作码的公式如下。** 这组式子只用于特殊操作码。标准操作码按自己的操作码和操作数解释，不套这组式子。先从特殊操作码本身减去 `opcode_base`，得到 adjusted opcode。除法是整除：

```
adjusted opcode = opcode - opcode_base
operation advance = adjusted opcode / line_range
line increment = line_base + (adjusted opcode % line_range)

new address = address + 
			minimum_instruction_length *
			((op_index + operation advance)/maximum_operations_per_instruction) 

new op_index = (op_index + operation advance) % maximum_operations_per_instruction
```

`maximum_operations_per_instruction` 为 1 时，`op_index` 恒为 0，地址增量等于 `operation advance * minimum_instruction_length`。v2 的公式里对应的量叫 address advance，定义就是地址字节增量除以 `minimum_instruction_length`，没有 `op_index`。

行号和操作指针保持不动、只按当前寄存器向行号表录入一行时，使用 `DW_LNS_copy`。它向行号表录入一行后再做清零：v2 只把 `basic_block` 置为 false；v4 还把 `prologue_end`、`epilogue_begin` 置为 false，并把 `discriminator` 置 0（DWARF v4 的 6.2.5.2）。特殊操作码是先改行号和操作指针，再同样向行号表录入一行，并做上述清零。

例如，当**假设opcode_base为13，line_base为-3，line_range为12，minimum_instruction_length为1，maximum_operations_per_instruction为1** ，下表中列出了当前假设下，当源码行相差[-3,8]范围内时、指令地址相差[0,20]时计算得到的特殊操作码值。

<img alt="advance_btw_pc_and_lineno" src="assets/advance_btw_pc_and_lineno.png" width="480px"/>

### 示例演示

#### 生成行号程序

Figure 60中给出了简单的源文件和Intel 8086处理器的最终机器代码，在此基础上让我们来模拟行号表生成过程。

<img alt="generate_line_num_table" src="assets/generate_line_num_table1.png" width="480px" />

现在，让我们逐步构建"行号表程序"。 实际上，我们需要先将源代码编译为汇编代码，然后计算每个连续语句的指令地址和行号的增量，根据 "指令地址增量(operation advance)" 以及 "行号增量(line increment)" 来计算操作码，这些操作码构成一个sequence，属于行号程序的一个部分。

例如, `2: main()` and `4: printf`, 这两条语句各自第一条指令的地址的增量为 `0x23c-0x239=3`, 两条源语句的行号增量为 `4-2=2`. 然后我们可以通过函数 `Special(lineIncr,operationAdvance)` 来计算对应的特殊操作码，即 `Special(2, 3)`。

回想一下上面提及的特殊操作码的计算公式：

```
opcode = (desired line increment - line_base) + (line_range * operation advance) + opcode_base
```

假设行号程序头包括以下内容（以下不需要的头字段未显示）：

<img alt="line_num_table_header" src="assets/line_num_table_header.png"  width="480px" />

然后代入上述计算公式，Special(2, 3)的计算如下:

```
opcode = (2 - 1) + (15 * 3) + 10 = 56 = 0x38
```

这样就计算得到了构建行号表从 `2: main()`到 `4: printf`对应的行所需要的特殊操作码0x38。然后逐一处理所有相邻的源语句：

1. 第2行才生成指令，所以需要一个 `DW_LNS_advance_pc 0x239`，对应bytes为0x2,0xb9,0x04；
2. 源码第0行~第2行，源码增加2行，PC增加0，使用 `SPECIAL(2,0) = (2-1) + (15*0) + 10 = 11 = 0xb`，对应bytes为0xb；
3. 源码第2行~第4行，源码增加2行，PC增加0x23c-0x239=3，使用 `SPECIAL(2,3) = (2-1) + (15*3) + 10 = 0x38`，对应bytes为0x38；
4. 源码第4行~第5行，源码增加1行，PC增加0x244-0x23c=8，使用 `SPECIAL(1,8) = (1-1) + (15*8) + 10 = 0x82`，对应bytes为0x82;
5. 源码第5行~第6行，源码增加1行，PC增加0x24b-0x244=7，使用 `SPECIAL(1,7) = (1-1) + (15*7) + 10 = 0x73`，对应bytes为0x73;
6. 已经没有源码行了，最后结束指令地址是0x24d，比之前源码第6行处指令地址0x24b多了2，使用 `DW_LNS_advance_pc 0x2`，对应bytes为0x2,0x2；
7. 此时已经到了指令的结束，使用 `DW_LNE_end_sequence` 结束，对应bytes为0x0,0x1,0x1；

下表按 Figure 60 的全部源码行与结束标记，汇总各行对应的汇编指令、行号增量、地址增量，以及生成的行号程序指令和编码字节。演算使用的程序头参数为 `opcode_base=10`、`line_base=1`、`line_range=15`、`minimum_instruction_length=1`。

| 源码行 | 对应汇编指令 | 行号增量 | 地址增量 | 行号程序运算 | 编码字节 |
| --- | --- | --- | --- | --- | --- |
| `1: int` | 无机器指令 | — | — | 跳过，不生成行号程序指令 | — |
| `2: main()` | `0x239: push pb`<br>`0x23a: mov bp,sp` | 2（按附录 D.5 示例约定） | PC 从 `0` 推进到 `0x239` | ① `DW_LNS_advance_pc 0x239`，PC 从 `0` 推进到 `0x239`<br>② `SPECIAL(2, 0) = (2-1) + 15*0 + 10 = 11 = 0xb`，录入第 2 行记录 | `0x2, 0xb9, 0x04`<br>`0xb` |
| `3: {` | 无机器指令 | — | — | 跳过，不生成行号程序指令 | — |
| `4: printf("Omit needless words\n");` | `0x23c: mov ax,0xaa`<br>`0x23f: push ax`<br>`0x240: call _printf`<br>`0x243: pop cx` | `4 - 2 = 2` | `0x23c - 0x239 = 3` | `SPECIAL(2, 3) = (2-1) + 15*3 + 10 = 56 = 0x38` | `0x38` |
| `5: exit(0);` | `0x244: xor ax,ax`<br>`0x246: push ax`<br>`0x247: call _exit`<br>`0x24a: pop cx` | `5 - 4 = 1` | `0x244 - 0x23c = 8` | `SPECIAL(1, 8) = (1-1) + 15*8 + 10 = 130 = 0x82` | `0x82` |
| `6: }` | `0x24b: pop bp`<br>`0x24c: ret` | `6 - 5 = 1` | `0x24b - 0x244 = 7` | `SPECIAL(1, 7) = (1-1) + 15*7 + 10 = 115 = 0x73` | `0x73` |
| `7: 0x24d:` | 无对应源码语句，表示指令序列结束后的第一个字节 `0x24d` | — | `0x24d - 0x24b = 2` | ① `DW_LNS_advance_pc 2`<br>② `DW_LNE_end_sequence`，结束当前序列并录入结束行 | `0x2, 0x2`<br>`0x0, 0x1, 0x1` |

最终，我们就得到了如下行号表程序，最终这个ByteStream，会被写入.debug_line section:

<img alt="generate_line_num_table3" src="assets/generate_line_num_table3.png" width="480px" />

#### 执行行号程序

构建完整的行号表，我们需要先从目标程序中读取DWARF数据，然后再读取出行号表程序，就可以用准备好的行号表状态机来执行：

- 读取到行号表程序的header，获取某些设置字段值；
- 遍历行号表程序中的字节码指令，逐一执行
  - 解码出opcode、address、pc advance、line advance、op_index
  - 对行号表进行更新或者追加
- 最终构建出我们期望中的行号表矩阵

假如使用Go开发调试器的话，Go标准库在读取ELF文件中的DWARF数据时，已经自动完成了每个编译单元中的行号表数据的解析，dwarf.LineReader中读取出来的LineEntries已经是解码、执行字节码指令之后得到的最终的行号表矩阵中的Rows相关的数据了。我们直接拿来进行查询即可。

[hitzhangjie/dwarfviewer](https://github.com/hitzhangjie/dwarfviewer) 就是在Go 标准库基础上实现了行号表信息的查看逻辑：

<img alt="dwarfviewer linetable view" src="assets/dwarfviewer_linetable_view.png" width="640px" />

标准库把解析封装好了；godbgv2 走了另一条路：它保留标准库读取节数据和 DIE 流的能力，但 `.debug_line` 的行号程序由 `pkg/dwarf/line.go` 自己执行，产出的 `LineTable` 直接服务后续的断点、单步和源码列表。下面先看通用查询逻辑，再看 godbgv2 的实现。

#### 查询行号程序

查询的情景有两种：根据源码位置查询PC，根据PC查询源码位置，我们简单说下查询的逻辑。

1）根据源码位置查询PC：

- 我们知道了源码位置的三元组文件名、行号、列号，通过文件名我们可以知道对应的编译单元信息
- 找到编译单元对应的DIE，找到其行号表
- 查表 `entry.file==$sourcefile && entry.line==$lineno`，找到对应记录行的PC
- 结束

2）根据PC查找源码位置：

- 遍历所有的类型为编译单元的DIEs，查询[lowpc,highpc]包含了该PC的DIE，确定所属的编译单元DIE
- 从该DIE中找到其行号表
- 查表 `entry.PC<=$PC && nextEntry.PC>$PC`，找到对应记录行，得到其file, line, col信息
- 结束

### godbgv2 实现：数据结构与多单元解析

godbgv2 把行号表解析放在 `pkg/dwarf/line.go`，对外入口是 `ParseLine(data []byte, addrSize int) (*LineTable, error)`，查询接口是 `LineForPC`、`Rows`，以及后续加入的 `LineToPC`。和前面规范里的“矩阵”相比，这份教学实现只把 `File`、`Line`、`Address` 三列落成 `LineEntry`；其余列在状态机里保留为寄存器，但不随行记录输出。

> 版本说明：本节的解析实现对应 godbgv2 的 tag `ch8.5.2`。`LineToPC` 是后续 ch9.2.12 才追加的；该 tag 快照的 `pkg/dwarf/line_test.go` 已经在 `TestParseLineV5` 中调用了 `LineToPC`，但同一 tag 的 `pkg/dwarf/line.go` 还没有这个方法，所以只检出该 tag 时这个测试无法独立编译。本文统一按当前 master 的实现引用代码和行号，`LineToPC` 也来自当前 master；从 tag 到 master 还多了 `strings` import，且 `LineToPC` 插在 `Rows` 之后，因此 `LineToPC` 之前 master 行号比 tag 大 1，之后大 11 行。

执行阶段使用 `lineProgram`：它把头部参数（`minInstLength`、`lineBase`、`lineRange`、`defaultIsStmt`、`opcodeBase`、`stdOpLen`、`directories`、`files`）和状态机寄存器（`address`、`opIndex`、`file`、`line`、`column`、`isStmt`、`basicBlock`、`endSequence`、`prologueEnd`、`epilogueBeg`、`isa`、`discriminator`）放在同一个结构里，再用 `rows` 累积输出。这些字段名和前面规范里的寄存器一一对应。

#### 行记录与表结构

`LineEntry` 保存一条行记录，`LineTable` 只包住 `rows` 切片；`LineForPC` 和 `Rows` 直接操作这个切片（`pkg/dwarf/line.go:21-46`）：

```go
// LineEntry 行号表中的一行记录
type LineEntry struct {
	File    string // 源文件
	Line    int    // 行号
	Address uint64 // 对应的机器地址
}

// LineTable 行号表
type LineTable struct {
	rows []LineEntry
}

// LineForPC 返回地址 pc 对应的源码位置（取 <= pc 的最近一行）
func (lt *LineTable) LineForPC(pc uint64) (file string, line int, err error) {
	for i := len(lt.rows) - 1; i >= 0; i-- {
		if lt.rows[i].Address <= pc {
			return lt.rows[i].File, lt.rows[i].Line, nil
		}
	}
	return "", 0, fmt.Errorf("no line entry for pc %#x", pc)
}

// Rows 返回全部行记录
func (lt *LineTable) Rows() []LineEntry {
	return lt.rows
}
```

`LineForPC` 从后向前找第一条 `Address <= pc` 的记录，返回它的 `File` 和 `Line`。它没有逐条判断 `pc` 是否落在下一条记录的地址之前，而是依赖 `rows` 已经按地址升序：不满足条件的第一条就是地址不超过 `pc` 的最近一条。因此后文的 `ParseLine` 在返回前会全局排序。若 `pc` 比第一条记录的地址还小，返回错误。

`Rows()` 直接返回内部切片，不做复制。调用方如果要在原切片上排序或修改，应当先自行复制一份。`pkg/proc/source_step.go` 在按地址重新排序前就用了 `append([]godbgdwarf.LineEntry{}, lt.Rows()...)` 做拷贝。

#### `ParseLine` 与多个行号程序单元

`ParseLine` 先把 `.debug_line` 切成若干行号程序单元，再把每个单元交给 `parseUnit` 执行（`pkg/dwarf/line.go:103-142`）：

```go
func ParseLine(data []byte, addrSize int) (*LineTable, error) {
	lt := &LineTable{}

	for len(data) > 0 {
		if len(data) < 4 {
			return nil, fmt.Errorf("truncated line unit length")
		}
		unitLen := binary.LittleEndian.Uint32(data)
		if int(unitLen)+4 > len(data) {
			return nil, fmt.Errorf("line unit exceeds data")
		}
		unit := data[4 : 4+unitLen]
		data = data[4+unitLen:]

		if err := lt.parseUnit(unit, addrSize); err != nil {
			return nil, err
		}
	}

	// 行号程序的单元顺序是编译单元顺序，不保证地址升序；
	// 按地址排序便于 LineForPC 的查询语义
	sort.Slice(lt.rows, func(i, j int) bool { return lt.rows[i].Address < lt.rows[j].Address })
	return lt, nil
}

// parseUnit 解析并执行一个行号程序单元
func (lt *LineTable) parseUnit(unit []byte, addrSize int) error {
	p := &lineProgram{
		addrSize: addrSize,
		data:     unit,
	}
	if err := p.parseHeader(); err != nil {
		return err
	}
	if err := p.run(); err != nil {
		return err
	}
	lt.rows = append(lt.rows, p.rows...)
	return nil
}
```

每个单元以 4 字节 `unit_length` 开头，长度不包含字段自身；按该长度切出 `unit` 后，后面的数据继续解析。`parseUnit` 为每个单元新建一个 `lineProgram`，这样头部参数、状态机寄存器和输出行都按单元隔离：先 `parseHeader`，再 `run`，最后把该单元的 `p.rows` 追加到总表。一个编译单元可以生成一个行号程序单元，`.debug_line` 里因此会有多个单元。测试 `TestParseLineMultiUnit` 用 loop2 fixture 解析后遍历 `lt.Rows()` 收集文件名，确认能读到 `loop2/main.go`，就是在验证这条多单元路径。

所有单元都解析完以后，`ParseLine` 才对 `lt.rows` 做一次全局的 `sort.Slice`。编译单元的排列顺序不保证地址升序，只有排序后，前面 `LineForPC` 的“从后往前找 `Address <= pc`”才成立。这里的 `unit_length` 按 32 位格式读取 4 字节，代码没有处理 64 位 DWARF 的 12 字节 initial length。

### godbgv2 实现：程序头解析与 v2–v5 兼容

#### 头部字段与版本分支

`parseHeader` 用一组闭包从 `p.data` 读取 `u16`、`u32`、`byte`、ULEB 和以 NUL 结尾的字符串，再按 DWARF v4 的头部顺序读字段。开头先读 `version`，同时决定后面是否读 v4 的 `max_ops_per_inst`、是否读 v5 的 `address_size`/`segment_selector_size`、目录表和文件表采用哪种编码（`pkg/dwarf/line.go:193-245`，省略部分字段读取和错误检查）：

```go
version, err := readU16()
if err != nil {
	return err
}
// 注：go 链接器生成的 .debug_line 为 v2 格式（即使整体 DWARF
// 版本为 v4）；go1.25 起整体 DWARF 升级到 v5，.debug_line 也
// 随之变为 v5 格式，两种都要支持。
if version < 2 || version > 5 {
	return fmt.Errorf("unsupported line table version %d (v2-v5 supported)", version)
}
p.version = version

if version >= 5 {
	// DWARF v5 §6.2.4.1：版本号之后是 address_size 与
	// segment_selector_size，然后才是 header_length
	p.addrSize, err = readByte()
	if err != nil {
		return err
	}
	segSelSize, err := readByte()
	if err != nil {
		return err
	}
	if segSelSize != 0 {
		return fmt.Errorf("segmented line table not supported")
	}
}

if _, err := readU32(); err != nil { // header_length（教学版未使用）
	return err
}

p.minInstLength, err = readByte()
if err != nil {
	return err
}
if version >= 4 {
	if _, err = readByte(); err != nil { // max_ops_per_inst（v4+）
		return err
	}
}
...
p.lineBase, err = readByte()
if err != nil {
	return err
}
if p.lineBase > 127 {
	p.lineBase -= 256
}
```

这段代码里有几处和规范直接对应：

- `version` 是 `u16`，代码接受 2–5。tag `ch8.5.2` 的提交说明只写了 v2/v3/v4，但实际代码已经处理 v5，并且有 v5 测试；读这份实现时以代码为准。
- v2、v3 的头部在 `header_length` 之后没有 `max_ops_per_inst`；代码只在 `version >= 4` 时读取这一字节。
- v4 多出 `max_ops_per_inst`，代码读了它，但没有拿它参与地址计算（原因见下一节）。
- v5 在 `version` 之后、`header_length` 之前多了 `address_size` 和 `segment_selector_size`；本实现遇到非零 `segment_selector_size` 直接报错，不支持分段行号表。此时 `p.addrSize` 使用头里的 `address_size`，覆盖调用 `ParseLine` 时传入的值。
- `header_length` 读取后丢弃；`stdOpLen` 也读入数组，但后面 `standardOp` 不靠它跳过未知操作码。这些都是教学版的简化。
- `line_base` 在文件里是 `sbyte`，代码按 `byte` 读入后，用 `> 127` 判断再减 256 还原成负数。

随后状态机按版本设置初值：`address = 0`、`opIndex = 0`、`line = 1`、`column = 0`、`isStmt = defaultIsStmt`、`basicBlock = false`、`endSequence = false`；`file` 在 v2–v4 从 1 开始，在 v5 从 0 开始。这个差异会在文件表解析和 `emitRow` 中反复出现。

#### 目录表和文件表：v2–v4 与 v5

v2–v4 的目录表、文件表是固定顺序的字段序列。目录表是一串以空字符串结尾的路径；文件表的每一项是 `name` 字符串加三个 ULEB 字段 `dir_index`、`mod_time`、`size`，最后也以空字符串结尾（`pkg/dwarf/line.go:263-305`）：

```go
if version >= 5 {
	p.data = d // v5 表经 p.data 解析
	if err := p.parseV5Tables(); err != nil {
		return err
	}
} else {
	// v2-4 目录表：以空字符串结尾的字符串列表
	for {
		dir, err := readString()
		if err != nil {
			return err
		}
		if dir == "" {
			break
		}
		p.directories = append(p.directories, dir)
	}

	// v2-4 文件表：name + dir_index(uleb) + mod_time(uleb) + size(uleb)
	for {
		name, err := readString()
		if err != nil {
			return err
		}
		if name == "" {
			break
		}
		dir, err := readULEB()
		if err != nil {
			return err
		}
		if _, err = readULEB(); err != nil { // mod_time
			return err
		}
		if _, err = readULEB(); err != nil { // size
			return err
		}
		p.files = append(p.files, fileEntry{name, dir})
	}
	p.data = d // v2-4 表经闭包消费，同步读取位置
}
```

`fileEntry` 只留 `name` 和 `dir`，修改时间与文件大小读出来后丢弃。v2–v4 的文件号从 1 开始，0 号保留；目录索引 0 表示编译目录，不写入目录表，目录表的第一项对应索引 1。`emitRow` 里做 `fidx--`、`didx--` 就是这一约定。

v5 的目录表、文件表改由“格式描述符”定义列结构：先给出列数，再给出每个列的 `(content_type, form)`，然后是记录数和按该结构排列的字段。`parseV5Tables` 用两个回调分别消费目录表和文件表（`pkg/dwarf/line.go:363-394`）：

```go
func (p *lineProgram) parseV5Tables() error {
	// 目录表：每条记录只有一个 path 列
	if err := p.parseV5Table(func(fields []v5Field) {
		for _, f := range fields {
			if f.contentType == dwLNCtPath {
				p.directories = append(p.directories, f.str)
			}
		}
	}); err != nil {
		return err
	}

	// 文件表：每条记录有 name（path）与 dir 两列
	if err := p.parseV5Table(func(fields []v5Field) {
		fe := fileEntry{dir: -1}
		for _, f := range fields {
			switch f.contentType {
			case dwLNCtPath:
				fe.name = f.str
			case dwLNCtDirectoryIndex:
				fe.dir = int(f.num)
			}
		}
		if fe.dir < 0 {
			fe.dir = 0
		}
		p.files = append(p.files, fe)
	}); err != nil {
		return err
	}
	return nil
}
```

真正按描述符解码字段的是 `parseV5Table`（`pkg/dwarf/line.go:398-472`，省略错误处理和具体读取代码）：

```go
func (p *lineProgram) parseV5Table(consume func([]v5Field)) error {
	// 格式描述符：count + (content_type, form) 对
	nFormats, err := readULEB(&p.data)
	...
	formats := make([]v5Format, int(nFormats))
	for i := range formats {
		ct, err := readULEB(&p.data)
		...
		form, err := readULEB(&p.data)
		...
		formats[i] = v5Format{contentType: int(ct), form: int(form)}
	}

	// 记录数 + 按格式描述符逐条解析
	nEntries, err := readULEB(&p.data)
	...
	for i := uint64(0); i < nEntries; i++ {
		fields := make([]v5Field, 0, len(formats))
		for _, f := range formats {
			...
			switch f.form {
			case dwFormString:
				...
			case dwFormUdata:
				...
			case dwFormData1, dwFormData2, dwFormData4, dwFormData8:
				...
			default:
				return fmt.Errorf("unsupported DW_FORM %#x in v5 line table", f.form)
			}
			fields = append(fields, fld)
		}
		consume(fields)
	}
	return nil
}
```

实现支持的内容类型有 `DW_LNCT_path`、`DW_LNCT_directory_index`、`DW_LNCT_timestamp`、`DW_LNCT_size`，属性形式支持 `DW_FORM_string`、`DW_FORM_udata` 和 `DW_FORM_data1/2/4/8`。目录表回调只收集路径；文件表回调只收集路径和目录索引，时间戳、大小等列虽然读出来，但随后丢弃。遇到不认识的 `DW_FORM` 会报错，不支持段选择子。因此，这里的“支持 v5”是指支持本文件列出的表结构和字段形式，并不是完整的 v5 行号表实现。

版本差异可以归纳成下表：

| version | 头部处理（相对前一版本） | 目录/文件表 | `file` 寄存器初值 |
| --- | --- | --- | --- |
| 2 | 无 `max_ops_per_inst` | 空字符串结尾的路径列表；文件号 1 基、目录索引 1 基 | 1 |
| 3 | 同 v2，无额外头部字段 | 同 v2 | 1 |
| 4 | 多读一个 `max_ops_per_inst`（读取后忽略） | 同 v2 | 1 |
| 5 | 多读 `address_size`、`segment_selector_size`，再读 `header_length`；目录/文件表改为格式描述符 | 路径+目录索引，文件号与目录索引均 0 基 | 0 |

#### Go 实际生成的行号表版本

tag `ch8.5.2` 的提交说明强调 Go 链接器实际生成 v2 格式。代码注释给出了原因：即使 `.debug_info` 的整体 DWARF 版本是 v4，Go 链接器生成的 `.debug_line` 仍是 v2；Go 1.25 起整体 DWARF 升级到 v5，`.debug_line` 才随之变为 v5，所以两种格式都要处理。这个区别很重要：`version` 是行号程序头里的版本，`.debug_info` 单元头里的 DWARF 版本是另一个字段，二者不是一回事。

本仓库的 `Makefile` 用 `GOTOOLCHAIN=go1.24.13` 构建 fixture，`scripts/build-fixtures.sh` 以 `-ldflags=-compressdwarf=false` 生成未压缩的 DWARF。对现有 `_fixtures/loop` 执行 `readelf --debug-dump=rawline`，能看到 `.debug_line` 的 `DWARF Version` 是 2；测试 `TestParseLineTable` 就是解析这份节数据。而 `TestParseLineV5` 则手工拼出一个 v5 单元来覆盖 v5 分支。两条路径合起来，正好对应代码里“v2 真实场景 + v5 手工测试”的现状。

### godbgv2 实现：状态机执行、行记录与查询

#### 三类操作码的分派

`run` 先取一个字节，按操作码的范围分派：0 是扩展操作码，1 到 `opcodeBase - 1` 是标准操作码，其余是特殊操作码（`pkg/dwarf/line.go:475-514`）：

```go
func (p *lineProgram) run() error {
	for len(p.data) > 0 {
		op := p.data[0]
		p.data = p.data[1:]

		switch {
		case op == 0: // 扩展操作码
			if err := p.extendedOp(); err != nil {
				return err
			}
		case op >= 1 && op < byte(p.opcodeBase): // 标准操作码
			if err := p.standardOp(op); err != nil {
				return err
			}
		default: // 特殊操作码
			adj := int(op) - p.opcodeBase
			p.address += uint64(adj/p.lineRange) * uint64(p.minInstLength)
			p.line += p.lineBase + adj%p.lineRange
			p.emitRow()
			p.basicBlock = false
		}

		if p.endSequence {
			// 序列结束：输出行后重置状态机
			p.endSequence = false
			p.address = 0
			p.opIndex = 0
			if p.version >= 5 {
				p.file = 0
			} else {
				p.file = 1
			}
			p.line = 1
			p.column = 0
			p.isStmt = p.defaultIsStmt
			p.basicBlock = false
		}
	}
	return nil
}
```

特殊操作码的分支就是前面解码公式的代码版：先减 `opcodeBase` 得到 `adj`，用 `adj / lineRange` 作 operation advance、`lineBase + adj % lineRange` 作行号增量，更新 `address` 和 `line`，调用 `emitRow()`，再把 `basicBlock` 清零。它没有维护 `opIndex`，也没有使用 `max_ops_per_inst`；`opIndex` 只在头部初始化和 sequence 复位时被置为 0。这相当于只实现了 VLIW 之外 `maximum_operations_per_instruction = 1` 的情形，正好覆盖本书讨论的 amd64/ELF 目标。

`end_sequence` 的处理分两处：`extendedOp` 中把 `endSequence` 置真并输出结束行，回到 `run` 后检测到该标志，立刻按版本把 `file` 重置为 1 或 0，并恢复 `address`、`line`、`column`、`isStmt`、`basicBlock` 等初值。下一条 sequence 从新状态开始。

#### 扩展操作码

`extendedOp` 先读 ULEB 形式的长度，再切出负载，负载第一个字节是扩展操作码编号（`pkg/dwarf/line.go:517-558`）：

```go
func (p *lineProgram) extendedOp() error {
	length, err := readULEB(&p.data)
	if err != nil {
		return err
	}
	if len(p.data) < int(length) {
		return fmt.Errorf("truncated extended op")
	}
	payload := p.data[:length]
	p.data = p.data[length:]

	if len(payload) == 0 {
		return fmt.Errorf("empty extended op")
	}
	switch payload[0] {
	case 1: // DW_LNE_end_sequence
		p.endSequence = true
		p.emitRow()

	case 2: // DW_LNE_set_address
		if len(payload) < 1+p.addrSize {
			return fmt.Errorf("truncated DW_LNE_set_address")
		}
		p.address = readUintLE(payload[1 : 1+p.addrSize])

	case 3: // DW_LNE_define_file（教学版忽略）
	case 4: // DW_LNE_set_discriminator
		if len(payload) < 2 {
			return fmt.Errorf("truncated DW_LNE_set_discriminator")
		}
		b := payload[1:]
		v, err := readULEB(&b)
		if err != nil {
			return err
		}
		p.discriminator = int(v)

	default:
		return fmt.Errorf("unsupported DW_LNE opcode %d", payload[0])
	}
	return nil
}
```

四个扩展操作码分别对应：`DW_LNE_end_sequence` 结束当前 sequence；`DW_LNE_set_address` 按 `addrSize` 读取小端地址；`DW_LNE_define_file` 被显式忽略；`DW_LNE_set_discriminator` 读取一个 ULEB 存入 `discriminator`。不认识的扩展操作码直接报错。这个 `length` 不计入开头的 0，也不计入长度字段自身，只计后面的负载，这和规范一致。

#### 标准操作码

`standardOp` 是一个按操作码编号分派的 `switch`（`pkg/dwarf/line.go:561-626`，省略部分 case）：

```go
func (p *lineProgram) standardOp(op byte) error {
	switch op {
	case 1: // DW_LNS_copy
		p.emitRow()
		p.basicBlock = false

	case 2: // DW_LNS_advance_pc
		v, err := readULEB(&p.data)
		if err != nil {
			return err
		}
		p.address += v * uint64(p.minInstLength)

	case 3: // DW_LNS_advance_line
		v, err := readSLEB(&p.data)
		if err != nil {
			return err
		}
		p.line += int(v)

	// …… case 4–7、10–12 省略

	case 8: // DW_LNS_const_add_pc
		adj := 255 - p.opcodeBase
		p.address += uint64(adj/p.lineRange) * uint64(p.minInstLength)

	case 9: // DW_LNS_fixed_advance_pc
		if len(p.data) < 2 {
			return fmt.Errorf("truncated DW_LNS_fixed_advance_pc")
		}
		p.address += uint64(binary.LittleEndian.Uint16(p.data))
		p.data = p.data[2:]

	default:
		return fmt.Errorf("unsupported DW_LNS opcode %d", op)
	}
	return nil
}
```

把 12 个标准操作码列出来，可以看到它们各自改动哪些寄存器：

| 操作码 | 代码中的动作 |
| --- | --- |
| `DW_LNS_copy` | 调用 `emitRow()`，随后 `basicBlock = false` |
| `DW_LNS_advance_pc` | 读 ULEB，`address += v * minInstLength` |
| `DW_LNS_advance_line` | 读 SLEB，`line += v` |
| `DW_LNS_set_file` | 读 ULEB，设置 `file` |
| `DW_LNS_set_column` | 读 ULEB，设置 `column` |
| `DW_LNS_negate_stmt` | `isStmt = !isStmt` |
| `DW_LNS_set_basic_block` | `basicBlock = true` |
| `DW_LNS_const_add_pc` | `adj = 255 - opcodeBase`，`address += adj / lineRange * minInstLength` |
| `DW_LNS_fixed_advance_pc` | 读小端 `u16`，`address += v` |
| `DW_LNS_set_prologue_end` | `prologueEnd = true` |
| `DW_LNS_set_epilogue_begin` | `epilogueBeg = true` |
| `DW_LNS_set_isa` | 读 ULEB，设置 `isa` |

未知标准操作码同样返回错误。程序头里的 `stdOpLen` 虽然读出来了，但这里没有用它来跳过不认识的标准操作码；遇到不认识的操作码，状态机直接失败。

#### 行记录的生成

`emitRow` 把当前状态机寄存器转成一条 `LineEntry`（`pkg/dwarf/line.go:629-661`）：

```go
// emitRow 输出当前状态机寄存器为一行记录（v1 教学版：仅 is_stmt 行）
func (p *lineProgram) emitRow() {
	if !p.isStmt {
		return
	}
	// 文件号 → 文件表索引：v2-4 文件号 1 基（0 号保留），v5 为 0 基
	fidx := p.file
	if p.version < 5 {
		fidx--
	}
	if fidx < 0 || fidx >= len(p.files) {
		return
	}
	f := p.files[fidx]
	path := f.name
	// 目录索引：v2-4 为 1 基（0 表示编译目录，教学版输出裸文件名），
	// v5 为 0 基
	didx := f.dir
	if p.version < 5 {
		didx--
	}
	// v5 的目录表 0 号条目为 "."（编译目录），拼接后会出现 "./name"，
	// 与 v2-4 的裸文件名输出对齐：遇 "." 直接输出文件名
	if didx >= 0 && didx < len(p.directories) && p.directories[didx] != "" && p.directories[didx] != "." {
		path = p.directories[didx] + "/" + f.name
	}
	// 同地址的多行记录保留最后一条（源代码中同一条指令对应
	// 多行语句时，以最后一条为准）
	if n := len(p.rows); n > 0 && p.rows[n-1].Address == p.address {
		p.rows[n-1] = LineEntry{File: path, Line: p.line, Address: p.address}
		return
	}
	p.rows = append(p.rows, LineEntry{File: path, Line: p.line, Address: p.address})
}
```

这里有几个和规范相关的细节：

- 只有 `is_stmt` 为真的记录才会写入。`emitRow` 一开头就检查 `p.isStmt`，非语句行直接丢弃；注释标明这是“v1 教学版”的口径。
- 文件号到文件表索引按版本换算：v2–v4 是 1 基，要减 1；v5 是 0 基，直接用。越界时不报错，直接不输出。
- 路径由目录表和文件名拼接。目录索引同样按版本换算：v2–v4 减 1，v5 不减。v5 目录表 0 号通常是 `"."`（编译目录），代码特判成只输出裸文件名，与 v2–v4 的形态对齐。目录字符串为空或 `"."` 时也不拼接。
- 同一地址已经有一条记录时，用新记录覆盖旧记录，而不是追加。这实现了“同一条指令对应多行语句时以最后一条为准”的约定。

#### 教学版的取舍

把这份实现和前面 DWARF v4 的规范逐条对照，可以看到它有意省略了不少列和动作：

- `LineEntry` 只保留 `File`、`Line`、`Address`，列号、`is_stmt`、`basic_block`、`prologue_end`、`epilogue_begin`、`isa`、`discriminator` 不输出；`column` 等寄存器虽然会被若干操作码改写，但查询时看不到。
- 地址计算按 `maximum_operations_per_instruction = 1` 处理：`max_ops_per_inst` 读入后丢弃，`opIndex` 只在复位时置 0，不随指令执行推进。
- 特殊操作码和 `DW_LNS_copy` 只清 `basicBlock`；规范里 v4 还要求清 `prologue_end`、`epilogue_begin`、`discriminator`。`run` 在 sequence 结束时复位的字段也没有包括 `prologueEnd`、`epilogueBeg`、`isa`、`discriminator`。
- `emitRow` 丢弃 `is_stmt == false` 的行；`end_sequence` 仍会调用它，只要当时 `is_stmt` 为真就生成一行，但 `LineEntry` 不保存结束标记，`LineForPC` 也不会跳过 sequence 结束行。
- 未知标准/扩展操作码直接返回错误，`stdOpLen` 读入后不用于跳过未知操作码；`DW_LNE_define_file` 明确忽略；只按 32 位 initial length 切分单元，没有处理 64 位 DWARF 的 12 字节形式。
- v5 只实现本文件列出的格式描述符和 `DW_FORM` 子集，目录表只保留路径，文件表只保留路径与目录索引；时间戳、大小等列读取后丢弃。

这些简化不妨碍它服务第9章的 PC→源码行显示、按位置设断点、单步和源码列表，但读者不应把它当成一份“实现所有 v2–v5 细节”的行号表库。好在 `LineTable` 的查询接口很简单，后续需要更多列时，可以在 `LineEntry`、`emitRow` 和状态机的清理动作上继续扩展。

#### 查询接口：`LineForPC`、`Rows` 与 `LineToPC`

`LineForPC` 和 `Rows` 的代码已在开头给出。`LineForPC` 的语义是“地址不超过 pc 的最近一条行记录”，它在全局排序后的 rows 上从后向前扫描；`Rows` 把完整切片交给调用方。二者都不处理 sequence 结束标记、列号或文件号到路径的二次解析，因为 `LineEntry` 里已经是解析后的路径。

`LineToPC` 是后续 ch9.2.12 追加的实现（当前 master 的 `pkg/dwarf/line.go:48-57`；tag ch8.5.2 没有它）：

```go
// LineToPC 返回文件 file 行号 line 对应的首个地址（ch9.2.12）。
// 文件匹配采用后缀匹配（行号表中的路径可能带编译目录前缀）。
func (lt *LineTable) LineToPC(file string, line int) (uint64, error) {
	for _, row := range lt.rows {
		if row.Line == line && strings.HasSuffix(row.File, file) {
			return row.Address, nil
		}
	}
	return 0, fmt.Errorf("no address for %s:%d", file, line)
}
```

它顺序扫描 `rows`，要求 `row.Line == line` 且 `row.File` 以参数 `file` 结尾，返回第一条匹配记录的地址。因为 `ParseLine` 已按地址排序，同一文件同一行的多条记录中，它会返回地址最小的那条。后缀匹配是为了容忍行号表里的路径带编译目录前缀，让调用方可以只传 `main.go` 这样的短路径；它没有做路径规范化，文件名后缀相同时可能匹配到不希望的文件，这是该接口的边界。找不到时返回错误。

#### 测试覆盖

`pkg/dwarf/line_test.go` 有三个测试，正好覆盖解析、多单元和 v5 三条路径：

- `TestParseLineTable`（`pkg/dwarf/line_test.go:14-71`）使用 fixture `_fixtures/loop`。它打开 ELF 文件、读取 `.debug_line`、调用 `ParseLine(data, 8)`，先确认行记录非空；再通过 `.gosymtab`、`.gopclntab` 和 `debug/gosym` 找到 `main.main` 的入口地址，调用 `lt.LineForPC(uint64(fn.Entry))`，断言文件名以 `loop/main.go` 结尾且行号非零。这样就把状态机输出的行记录和真实程序里的函数入口对上了。
- `TestParseLineMultiUnit`（`pkg/dwarf/line_test.go:75-111`）使用含主协程和子协程的 `loop2` fixture。它解析后遍历 `lt.Rows()` 收集所有文件名，断言其中能找到 `loop2/main.go`（直接匹配或后缀匹配），验证 `.debug_line` 中多个行号程序单元都能被连续解析。
- `TestParseLineV5`（`pkg/dwarf/line_test.go:124-194`）不依赖 fixture，手工拼出一个 v5 行号程序单元：目录表只有 `/proj`，文件表只有 `hello.go` 且目录索引为 0；行号程序依次执行 `DW_LNE_set_address 0x1000`、`DW_LNS_advance_line +11`、`DW_LNS_copy`、`DW_LNE_end_sequence`。它期望得到 `/proj/hello.go:12 @ 0x1000`，并检查同一行覆盖后续地址、`LineToPC("hello.go", 12)` 能反查到 `0x1000`、地址 `0xfff` 查询失败。这个测试把 v5 表格式、0 基文件号、特殊/标准操作码和行号查询串在了一起。

这里也能看到前面版本说明提到的事实：`TestParseLineV5` 调用了 `lt.LineToPC`，而 tag ch8.5.2 的 `line.go` 还没有 `LineToPC`，所以只检出该 tag 时这个测试无法编译；当前 master 补上这个方法后，测试才能完整运行。在编写本节时的 master 上，`go test ./pkg/dwarf -run TestParseLine -v` 的三个测试均通过。

### 本节小结

本节主要探讨了 DWARF 行号表如何建立机器指令地址与源码位置之间的映射关系，核心内容包括：DWARF v4 把行号表编码为行号程序，由状态机执行字节码后得到完整的行号表；特殊操作码把行号增量、操作指针增量和向行号表录入一行合成一个字节；附录 D.5 的 8086 例子按相邻语句的地址增量和行号增量算出特殊操作码，并说明调试器如何执行行号程序、按源码位置或 PC 查询。本节内容为读者学习按源码位置设置断点、按 PC 显示源码，以及后续的调用帧信息打下了基础。

后半部分对照 godbgv2：`ParseLine` 逐个解析行号程序单元并按地址排序，`parseHeader` 按 `version` 处理 v2–v5 的头部与目录/文件表，`run`、`standardOp`、`extendedOp` 分派三类操作码，`emitRow` 把状态机输出成三列的 `LineEntry`，`LineForPC`、`Rows` 以及后续 ch9.2.12 追加的 `LineToPC` 提供查询。教学实现保留了规范的主干，也省略了列号、部分寄存器和若干 v4/v5 细节，读代码时需要留意。

标准操作码和扩展操作码的全部动作见 DWARF v4 的 6.2.5.2 与 6.2.5.3。要看真实编译单元的行号表，可以使用 [hitzhangjie/dwarfviewer](https://github.com/hitzhangjie/dwarfviewer)。

### 参考资料

* DWARF v4，https://dwarfstd.org/doc/DWARF4.pdf （本节主体；行号信息见 6.2 节，例子见附录 D.5）
* DWARF v2，https://dwarfstd.org/doc/dwarf-2.0.0.pdf （行号程序版本 2）
* Introduction to the DWARF Debugging Format，https://dwarfstd.org/doc/Debugging-using-DWARF-2012.pdf
* dwarfviewer，https://github.com/hitzhangjie/dwarfviewer
* godbgv2，`pkg/dwarf/line.go`、`pkg/dwarf/line_test.go`（本文对照当前 master；核心解析对应 tag `ch8.5.2`，`LineToPC` 对应后续 ch9.2.12）
