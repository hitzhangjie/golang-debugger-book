## 行号表（Line Number Table）

### 功能介绍

符号级调试器需要建立源代码位置与机器指令地址之间的映射关系。有了这种映射关系，调试器就可以实现如下操作：

- 把源代码位置（文件名、行号，需要时还有列号）转换成对应的机器指令地址，从而在该地址处设置断点，或者从该地址开始反汇编；
- 把当前执行的机器指令地址（PC）反向转换成源代码位置，这样无论是逐指令执行还是逐语句执行，都可以显示出当前源码位置；
- 不仅可以做机器指令级别的逐指令执行，还可以做源代码级别的逐语句执行，因为确定了下一行语句对应的指令地址之后，就可以按源代码语句单步。

**行号表记录可执行程序中机器指令地址与源文件位置之间的映射关系**，源码级调试直接依赖这张表。每个编译单元都有自己的行号信息，存放在目标文件的 **.[z]debug_line** section 中。`.debug_info` 里编译单元 DIE 的 `DW_AT_stmt_list` 给出这段信息在 `.debug_line` 中的偏移（DWARF v4 规范 3.1.1 节）。

### 存储结构

**行号表的结构可以形象地理解为一个矩阵**，其中每一行对应一条要记录的机器指令，包含以下关键信息。下面这张图是这种矩阵的一种打印结果，各列的含义与 DWARF v4 的 6.2 节大体一致，这里按 v4 说明。

<img alt="line_num_table" src="assets/line_num_table.png" width="480px"/>

- **Address**：这一列是机器指令的地址。
- **File**：这一列是该指令对应的源文件。
- **Line**：这一列是源文件中的行号。
- **Col**：这一列是源文件中的列号。0 表示语句从该行的行首开始。
- **Stmt**：这一列表示当前指令地址是不是建议在对应源代码语句上下断点的位置。DWARF v2 把它定义为语句的起始指令；从 v3 起改为建议的断点位置，v4 沿用这个含义。建议断点用来代表一行、一条语句，或者语句中语义上可以分开的一部分。
- **Block**：这一列表示当前指令是不是基本块的第一条指令。基本块是一段连续的指令，只有第一条可以作为跳转目标，只有最后一条可以转移控制。
- **End**：这一列表示当前地址是不是一段连续指令结束之后的第一个字节。它为真时，同一行里的其他列没有意义。
- **Prolog**：这一列表示当前地址是不是函数入口断点应该停下的位置。DWARF v3 起才有这一列。
- **Epilog**：这一列表示当前地址是不是函数退出断点应该停下的位置。DWARF v3 起才有这一列。
- **ISA**：这一列表示当前指令使用的指令集。0 表示该体系结构的默认指令集。DWARF v3 起才有这一列。
- **discriminator**：这一列用来区分同一源文件、同一行、同一列上的多个块；该位置只有一个块时，值为 0。DWARF v4 起才有这一列，上图没有画出。

行号表建立的是机器指令地址与源代码位置之间的双向映射关系。调试器要在某行源码处设置断点时，可以查询行号表，找到对应的指令地址；程序停在某个 PC 时，也可以根据当前指令地址反查对应的源码位置。

### 数据压缩

程序中的指令数量很大。若在行号表中为每条指令都单独保留一行来存放映射关系，行号表的体积就会非常大。DWARF v4 使用两种办法来缩小这张表（详见 DWARF v4 6.2 节）。

第一种办法是删掉重复的行。与紧挨着的前一行相比，`file`、`line`、`column`、`discriminator` 都相同的行被删掉；被删掉的行不会是源码语句的起始（6.2）。一条源码语句若对应多条机器指令，而这些指令的文件、行、列和 `discriminator` 又相同，行号表里就只留下语句起始那一行。v2 和 v3 做同样的删行，比较的列是 `file`、`line`、`column`。`discriminator` 从 v4 起才加入这组比较。

第二种办法是不把行号表逐行落盘，而设计一套字节码，由调试器里的一个有穷状态机执行。执行过程中，状态机在需要记录的地址上向行号表录入一行，完整的行号表就这样重建出来。字节码构成的行号表程序，比把每一行都存下来更小，主要是因为：

- 相邻行里没有变化的列，不重复存储；
- 行号、列号等使用增量编码，即只存储与前一条记录的差值，这样通常只需要更少的位数；
- 常见模式下，行号增量 + 地址增量 + 录入一行，用一条单字节的特殊操作码来编码；

这套字节码指令构成的程序称为**行号表程序**（line number program）。`.debug_line` 里存放的是程序头和行号程序；行号表是状态机执行行号程序之后得到的结果，并不在目标文件里单独存放。

### 详细设计

下面先列出阅读后面例子时要用到的名词、寄存器、三类操作码、程序头和特殊操作码公式。例子用 DWARF v4 附录 D.5 的同一段 8086 机器码完成四步：先给出要得到的行号表，再说明字节码指令构成的行号表程序如何生成、字节码指令如何排列，最后让状态机从初始状态逐步执行这个行号表程序，重建出这张完整的行号表。

本节以 **DWARF v4 的行号信息**为准，程序头里的 `version` 取 4（7.21 节）。这个 `version` 只描述行号信息，与 `.debug_info` 单元头里的 DWARF 版本是两个字段（6.2.4）。DWARF v2、v3、v4 分别规定它取 2、3、4。

#### 常用术语

- **状态机**（state machine）：调试器一侧用来执行行号程序的假想机器。它逐条解释字节码，在需要记录的时刻向行号表录入一行。
- **行号程序**（line number program）：一个编译单元的行号字节码。状态机执行这段字节码，得到该编译单元的行号表。
- **基本块**（basic block）：行号程序里使用的概念，用来标明机器指令的控制流边界。它指一段连续的指令：只有第一条可以作为跳转目标，只有最后一条可以转移控制；过程调用算作离开基本块，因此调用指令是基本块的最后一条指令。基本块不要求对应某一种源码结构。
- **序列**（sequence）：描述的是目标机器指令，不是行号程序。它指地址连续的一段目标机器指令。一个编译单元可以生成多段互不连续的指令，因此不能假定该编译单元的全部指令都连续存放；行号程序必须能结束一段这样的机器指令，再开始下一段。

后文里，`basic_block` 寄存器和 `DW_LNS_set_basic_block` 标记的是行号程序所记录的基本块入口；`end_sequence` 和 `DW_LNE_end_sequence` 结束的是一段目标机器指令。

> ps: 一个基本块一定落在地址连续的机器指令之中，但一段地址连续的机器指令里可以有多个基本块。读后面的例子时，不必先把这层关系抠细。

#### 状态机寄存器

DWARF v4 的行号状态机有下列寄存器（DWARF v4 的 6.2.2 节）。`address`、`file`、`line`、`column`、`is_stmt`、`basic_block`、`end_sequence` 在 v2 中已经存在。`prologue_end`、`epilogue_begin`、`isa` 从 v3 起存在。`op_index` 和 `discriminator` 从 v4 起存在。

- `address`：对应前面矩阵的 Address 列，是编译器为当前指令生成的程序计数器值。
- `op_index`：无符号整数，表示一条 VLIW 指令内部的操作下标，第一条操作的下标是 0。前面的矩阵示意图没有单独画出这一列。`address` 与 `op_index` 合在一起称为操作指针。VLIW 以外的架构上 `op_index` 恒为 0。本书讨论的 ELF/Linux 目标（包括 amd64）上，一条指令对应一个操作，头部的 `maximum_operations_per_instruction` 为 1，操作指针就是 `address`。
- `file`：对应前面矩阵的 File 列。无符号整数，表示当前指令对应的源文件，是程序头文件表中的序号。序号从 1 起，1 是第一项。
- `line`：对应前面矩阵的 Line 列。无符号整数，表示源码行号。行号从 1 起。编译器可以在无法把指令归到任何源码行时写入 0。寄存器的初值是 1。
- `column`：对应前面矩阵的 Col 列。无符号整数，表示源码列号。列号从 1 起。0 表示语句从该行的左端开始。
- `is_stmt`：对应前面矩阵的 Stmt 列。布尔值。在 DWARF v4 中表示当前指令是建议的断点位置，用来代表一行、一条语句，或语句中语义上独立的一部分。v2 的定义是当前指令是语句的起始。v3 起改为建议断点。指令按源码顺序生成、并且行号程序不再修改 `is_stmt` 时，被录入的每一行都是该行源码的建议断点（6.2.4）。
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

   - 操作码：指令本体的第一个字节，类型是 `ubyte`。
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
opcode = (desired line increment - line_base)
         + (line_range * operation advance)
         + opcode_base
```

算得的操作码大于 255 时，也改用标准操作码。地址可以先用 `DW_LNS_advance_pc` 单独向前推进，再另发一条特殊操作码向行号表录入一行。`maximum_operations_per_instruction` 为 1 时，`operation advance` 等于地址相差的字节数除以 `minimum_instruction_length`，得到的就是操作指针要前进的距离。后文例子里，0x239 到 0x23c 相差 3 个字节、中间有两条指令，`operation advance` 取 3。

**解码特殊操作码的公式如下。** 这组式子只用于特殊操作码。标准操作码按自己的操作码和操作数解释，不套这组式子。先从特殊操作码本身减去 `opcode_base`，得到 adjusted opcode。除法是整除：

```
adjusted opcode = opcode - opcode_base
operation advance = adjusted opcode / line_range
line increment = line_base + (adjusted opcode % line_range)

new address = address
              + minimum_instruction_length
                * ((op_index + operation advance)
                   / maximum_operations_per_instruction)
new op_index = (op_index + operation advance)
               % maximum_operations_per_instruction
```

`maximum_operations_per_instruction` 为 1 时，`op_index` 恒为 0，地址计算与 DWARF v3 相同：地址增量等于 `operation advance * minimum_instruction_length`。v2 和 v3 的公式里这个量叫 address advance，定义就是地址字节增量除以 `minimum_instruction_length`，没有 `op_index`。

行号和操作指针保持不动、只按当前寄存器向行号表录入一行时，使用 `DW_LNS_copy`。它向行号表录入一行后再做清零：v2 只把 `basic_block` 置为 false；v3 还把 `prologue_end`、`epilogue_begin` 置为 false；v4 再把 `discriminator` 置 0（6.2.5.2）。特殊操作码是先改行号和操作指针，再同样向行号表录入一行，并做上述清零。

6.2.5.1 用另一组头部参数画了一张操作码对照表：`opcode_base` 为 13，`line_base` 为 -3，`line_range` 为 12。那张表放在本节例子之后。附录 D.5 的例子使用 `opcode_base` 为 10，`line_base` 为 1，`line_range` 为 15。代入公式的 `line_base`、`line_range`、`opcode_base` 必须来自同一组头部。

### 示例演示

DWARF v4 附录 D.5 用一份 Intel 8086 机器码给出了行号程序的一种编码。下面就用这一份例子完成前面说的四步：先给出要得到的行号表，再说明字节码指令构成的行号表程序如何生成、字节码指令如何排列，最后让状态机从初始状态逐步执行这个行号表程序，重建出这张完整的行号表。图 60 是源码和对应的机器码，头部参数决定特殊操作码的含义，图 61 是编好的 12 字节行号程序。

<img alt="generate_line_num_table" src="assets/generate_line_num_table1.png" width="480px" />

附录假设程序头中与计算有关的字段为（没有用到的字段没有印出）：

<img alt="line_num_table_header" src="assets/line_num_table_header.png"  width="480px" />

这些字段在本例中的含义是：

- `version` 为 4，即 DWARF v4 的行号程序。
- `minimum_instruction_length` 为 1。8086 指令长短不一，这里的 1 是最短指令的字节数。
- `opcode_base` 为 10，小于 v4 的常见值 13。标准操作码 10、11、12（`DW_LNS_set_prologue_end`、`DW_LNS_set_epilogue_begin`、`DW_LNS_set_isa`）在本编译单元中不使用，编号大于等于 10 的字节是特殊操作码。图中 “Opcodes 10-12 not needed” 指的就是这一点。`standard_opcode_lengths` 因此有 9 项，对应操作码 1 到 9；摘录没有印出这个数组。
- `line_base` 为 1，`line_range` 为 15。特殊操作码能表示的行号增量是闭区间 [1, 15]。
- 8086 上一条指令对应一个操作，`maximum_operations_per_instruction` 为 1（6.2.4；摘录未印出）。于是 `op_index` 保持 0，`operation advance` 等于地址的字节差。

#### 要得到的行号表

附录给出的编码含有四条特殊操作码，行号增量依次是 2、2、1、1。状态机从 `address = 0`、`line = 1`、`file = 1`、`column = 0` 出发，`line` 累加后四条语句记录的行号是 3、5、6、7。这四条操作码的字节见后面的图 61。

地址取图 60 里各组指令的起始地址，以及最后一条指令之后的第一个字节：

| 地址 | 图 60 中的位置 | 与上一个地址的字节差 |
| --- | --- | --- |
| 0x239 | 第一组指令的第一条 | 相对初值 0，差为 0x239 |
| 0x23c | 第二组指令的第一条 | 0x23c − 0x239 = 3 |
| 0x244 | 第三组指令的第一条 | 0x244 − 0x23c = 8 |
| 0x24b | 第四组指令的第一条 | 0x24b − 0x244 = 7 |
| 0x24d | `ret` 之后的第一个字节，图中标在源码第 7 行 | 0x24d − 0x24b = 2 |

0x239 到 0x23c 相差 3 个字节，中间有两条指令。`operation advance` 取字节差 3。

按附录的编码执行完毕后，行号表是：

| 地址 | file | line | column | is_stmt | basic_block | end_sequence |
| --- | --- | --- | --- | --- | --- | --- |
| 0x239 | 1 | 3 | 0 | true | false | false |
| 0x23c | 1 | 5 | 0 | true | false | false |
| 0x244 | 1 | 6 | 0 | true | false | false |
| 0x24b | 1 | 7 | 0 | true | false | false |
| 0x24d | 1 | 7 | 0 | true | false | true |

表中的 line 列是寄存器的值。图 60 在指令左边另印了源码文本的行号，例如 `main()` 在第 2 行、`printf` 在第 4 行。两套数字各有来源：文本行号是图上的编号，line 列是从初值 1 按增量 2、2、1、1 累加的结果。

`op_index`、`isa`、`discriminator` 保持 0，`prologue_end` 和 `epilogue_begin` 保持 false，这些列在下面的行号表中省略。本例没有 `DW_LNS_negate_stmt`，`is_stmt` 保持 `default_is_stmt`。摘录没有印出这个字段。6.2.4 对指令按源码顺序生成、且程序中不修改 `is_stmt` 的情形，把该初值设为 true，行号表中的 `is_stmt` 按此填写。真实文件里这个字节以程序头为准。

最后一行的 `end_sequence` 为 true。按 DWARF v4 的 6.2.2 节，这一行只有地址有意义：0x24d 是本 sequence 最后一条指令之后的第一个字节。同一行里的 file、line 等只是录入时寄存器里的值。

下面先按这张行号表编出字节码，再从这些字节执行回来，核对是否得到同一张表。

#### 生成字节码

生产者为行号表里相邻的两行记录计算行号增量和 `operation advance`。两个增量都能放进一个特殊操作码时，就发出一条单字节的特殊操作码；有一个增量放不下时，先用标准操作码处理放不下的那一部分，再用特殊操作码向行号表录入一行。

<img alt="generate_line_num_table2" src="assets/generate_line_num_table2.png" width="480px" />

图中手写的地址差 3、8、7 和结尾的 2，就是上表的字节差。手写的行差 2、1、1 是后三条特殊操作码的行号增量。第一条特殊操作码的行号增量另有来源：`line` 从初值 1 增加 2，才得到第一行的行号 3。

1. 第一条记录相对初值的地址增量是 0x239，行号增量是 2。若合成一条特殊操作码：

   ```
   opcode = (2 - 1) + (15 * 0x239) + 10 = 8546
   ```

   8546 大于 255。地址先单独前进，用 `DW_LNS_advance_pc`。它的操作数是 `operation advance`，本例中等于 0x239。这条标准操作码只改 `address` 和 `op_index`，不改 `line`，也不向行号表录入一行（6.2.5.2）。

2. 地址已经是 0x239，再发 `SPECIAL(2, 0)`：行号增量 2，`operation advance` 为 0。它把 `line` 从 1 改为 3，并录入第一行。

   ```
   opcode = (2 - 1) + (15 * 0) + 10 = 11 = 0x0b
   ```

3. 下一条记录是地址 0x23c、行号 5。行号增量 5 − 3 = 2，`operation advance` 为 3。

   ```
   opcode = (2 - 1) + (15 * 3) + 10 = 56 = 0x38
   ```

4. 下一条记录是地址 0x244、行号 6。行号增量 1，`operation advance` 为 8。

   ```
   opcode = (1 - 1) + (15 * 8) + 10 = 130 = 0x82
   ```

5. 下一条记录是地址 0x24b、行号 7。行号增量 1，`operation advance` 为 7。

   ```
   opcode = (1 - 1) + (15 * 7) + 10 = 115 = 0x73
   ```

6. 序列结束地址是 0x24d，相对 0x24b 的字节差为 2，行号保持 7，增量为 0。`line_base` 为 1 时，特殊操作码的最小行号增量是 1，增量 0 在闭区间之外。这里用 `DW_LNS_advance_pc`，操作数为 2。这条指令不向行号表录入一行。

7. 最后发 `DW_LNE_end_sequence`。它把 `end_sequence` 置为 true，按当前寄存器录入一行，然后把全部寄存器恢复为 sequence 开始时的初值（6.2.5.3）。每条 sequence 都必须以这条指令结束，录入行的地址是该 sequence 最后一条目标指令之后的第一个字节。

#### 字节流

把上面七条指令写成字节，就是附录的图 61。`SPECIAL(m, n)` 表示行号增量 m、`operation advance` 为 n 的那条特殊操作码。这 12 个字节是行号程序本身，写在程序头之后；头部和程序一起放进 `.debug_line`。

<img alt="generate_line_num_table3" src="assets/generate_line_num_table3.png" width="480px" />

各字节的组成是：

- `DW_LNS_advance_pc` 的操作码编号是 `0x02`。操作数 0x239 的 ULEB128 要拆开算：0x239 的低 7 位是 `0x39`，高位还有数据，于是把这一字节的最高位置 1，得到 `0xb9`；剩下的 `0x04` 不足 7 位，最高位为 0。三个字节是 `0x02, 0xb9, 0x04`。ULEB128 的一般规则见 8.5.5 节。
- `0x0b`、`0x38`、`0x82`、`0x73` 各是一条完整的特殊操作码，没有操作数。
- 第二个 `DW_LNS_advance_pc` 的操作数是 2。2 小于 128，ULEB128 就是单字节 `0x02`。因此字节是 `0x02, 0x02`：前一个是操作码，后一个是操作数。
- `DW_LNE_end_sequence` 是 `0x00, 0x01, 0x01`，三个字节的含义见上文扩展操作码的格式。

附录把图 61 称为其中一种编码，长度 12 字节。同一张行号表也可以用 `DW_LNS_fixed_advance_pc` 按字节数推进地址，那种编码长 22 字节（附录图 62）。`DW_LNS_fixed_advance_pc` 的操作数是不经 LEB128 编码的 `uhalf`，直接加到 `address` 上，并把 `op_index` 置 0，同样不向行号表录入一行。两种编码执行后得到同一张行号表。

#### 执行字节码

执行时使用的是编好的字节和程序头，不再使用 `SPECIAL(m, n)` 这个写法。初值仍是 `address = 0`、`op_index = 0`、`file = 1`、`line = 1`、`column = 0`，`is_stmt` 为 `default_is_stmt`，`basic_block`、`prologue_end`、`epilogue_begin` 为 false，`isa` 和 `discriminator` 为 0。四条特殊操作码按解码公式还原增量，除法是整除：

```
0x0b: adjusted = 11  - 10 = 1;   advance = 1   / 15 = 0;  line += 1 + (1   % 15) = 2
0x38: adjusted = 56  - 10 = 46;  advance = 46  / 15 = 3;  line += 1 + (46  % 15) = 2
0x82: adjusted = 130 - 10 = 120; advance = 120 / 15 = 8;  line += 1 + (120 % 15) = 1
0x73: adjusted = 115 - 10 = 105; advance = 105 / 15 = 7;  line += 1 + (105 % 15) = 1
```

`minimum_instruction_length` 为 1，所以 `address` 的增量就等于这个 `advance`。逐步执行的结果是：

| 步骤 | 字节 | 本步确定的 address | 本步确定的 line | 录入 |
| --- | --- | --- | --- | --- |
| 1 | `02 b9 04` | 0x239 | 1 | 不录入 |
| 2 | `0b` | 0x239 | 3 | 录入 (0x239, 行 3) |
| 3 | `38` | 0x23c | 5 | 录入 (0x23c, 行 5) |
| 4 | `82` | 0x244 | 6 | 录入 (0x244, 行 6) |
| 5 | `73` | 0x24b | 7 | 录入 (0x24b, 行 7) |
| 6 | `02 02` | 0x24d | 7 | 不录入 |
| 7 | `00 01 01` | 0x24d | 7 | 按这两列录入结束行；录入后寄存器回到初值，address 为 0，line 为 1 |

第 1 步把 `address` 从 0 增加到 0x239，`line` 仍是 1，行号表还是空的。第 2 步的 `operation advance` 为 0，地址不变，`line` 变为 3，此时才向行号表录入第一行。第 3 到第 5 步各向行号表录入一行，地址和行号与前面那张表的中间三行一致。第 6 步只把地址移到 0x24d，并不录入新的一行。第 7 步先把 `end_sequence` 置为 true，按当时的寄存器向行号表录入地址为 0x24d 的那一行，再把寄存器恢复到初值。恢复的是寄存器，行号表里刚录入的那一行保持录入时的值。

执行结束时，得到的就是前面列出的那张行号表。

#### 另一组参数下的操作码表

DWARF v4 的 6.2.5.1 另举了一组参数，用来展示特殊操作码的编码空间：`opcode_base` 为 13，`line_base` 为 -3，`line_range` 为 12，`minimum_instruction_length` 为 1，`maximum_operations_per_instruction` 为 1。此时行号增量的闭区间是 [-3, 8]。`operation advance` 为 0 到 19 时，这个区间里的每个行号增量都有操作码；`operation advance` 为 20 时，只剩下行号增量 -3、-2、-1，对应操作码 253、254、255。因为 `minimum_instruction_length` 为 1，表中的 operation advance 在数值上等于地址的字节增量。

<img alt="advance_btw_pc_and_lineno" src="assets/advance_btw_pc_and_lineno.png" width="480px"/>

这张表不属于附录 D.5 的例子。用这组参数计算 `SPECIAL(2, 3)` 得到 54；例子中 `line_base` 为 1、`line_range` 为 15、`opcode_base` 为 10，同一个增量得到的是 `0x38`。规范也不要求 `255 - line_base + 1` 一定能被 `line_range` 整除，所以最后一行可以不满。

### 调试器读到的行号表

调试器要得到完整的行号表，需要先从目标程序读出 DWARF 数据，再读出其中的行号程序，然后用行号状态机执行。上面的七步就是这个执行过程：读入程序头，逐条执行字节码，在需要记录的地址上向行号表录入一行，最后得到完整的行号表。用 Go 读取 ELF 中的 DWARF 时，标准库 `debug/dwarf` 已经对每个编译单元做完上述解码和执行。`dwarf.LineReader` 读出的 `LineEntry` 是执行之后的一行记录，调用方直接按地址或源码位置查询即可。

[hitzhangjie/dwarfviewer](https://github.com/hitzhangjie/dwarfviewer) 在 Go 标准库之上实现了查看行号表的逻辑，可以直接看到执行之后的各行记录。真实编译单元里，同一源码行可以在不同地址上各有一条记录，`is_stmt` 也可以不同。附录这个例子里，每个被录入的行号只有一条；编译器在需要标出语句中间的其他指令位置时，会再录入若干行。

<img alt="dwarfviewer linetable view" src="assets/dwarfviewer_linetable_view.png" width="640px" />

### 查询行号表

查询有两种情形：由源码位置查询 PC，以及由 PC 查询源码位置。两种查询用的都是状态机执行之后的行号表。

**由源码位置查 PC：**

- 源码位置是文件、行号，有列号时再加上列号。文件编号是该编译单元 `file_names` 里的序号，从 1 起。
- 编译单元 DIE 的 `DW_AT_stmt_list` 指向 `.debug_line` 中这个单元的行号程序。执行这段程序后得到行号表。
- 在这张表中找 `file`、`line` 匹配的行；调用方给出了列号时再比较 `column`。
- `is_stmt` 为 true 的匹配行是建议的断点位置。同一源码行可以有多条；优化代码里，建议断点也可以多于一个（6.2.4）。
- 选中行的 `address` 就是设置断点或开始反汇编的指令地址。

**由 PC 查源码位置：**

- 先确定 PC 属于哪个编译单元。DWARF v4 里，代码地址连续时，编译单元 DIE 用 `DW_AT_low_pc` 与 `DW_AT_high_pc`。`DW_AT_low_pc` 是第一条指令的地址。`DW_AT_high_pc` 的取值类别为 Address 时，是最后一条指令之后的第一个地址；取值类别为 Constant 时，是相对 `DW_AT_low_pc` 的无符号偏移（2.17.2）。两种取值都给出区间右端，PC 落在左闭右开的区间内。地址不连续时使用 `DW_AT_ranges`。`DW_AT_ranges` 与 `DW_AT_low_pc` 同时出现时，代码范围以范围列表为准，`DW_AT_low_pc` 是范围列表的默认基址（3.1.1）。`.debug_aranges` 是 8.5.1 节的可选加速路径。
- 再用该 DIE 的 `DW_AT_stmt_list` 找到行号程序并执行，得到这个编译单元的行号表。
- 同一条 sequence 内地址不减小。结束行之前的每一行覆盖 [本行 `address`, 下一行 `address`)。结束行标出本 sequence 最后一条指令之后的第一个字节，查询源码位置时用它做区间右端。下一条 sequence 的第一行属于新的序列，右端仍取本 sequence 的结束行地址。
- PC 落在这个左闭右开区间内时，这一行的 `file`、`line`、`column` 就是该 PC 的源码位置。PC 等于结束行的地址时，它落在本 sequence 之外。

### 本节小结

本节主要探讨了 DWARF 行号表如何建立机器指令地址与源码位置之间的映射关系，核心内容包括：DWARF v4 把行号表编码为行号程序，由状态机执行字节码后得到完整的行号表；特殊操作码把行号增量、操作指针增量和向行号表录入一行合成一个字节；附录 D.5 的 8086 例子用同一组头部参数，把要得到的行号表、字节码的生成、字节的排列和状态机的逐步录入连成同一次计算。本节内容为读者学习按源码位置设置断点、按 PC 显示源码，以及后续的调用帧信息打下了基础。

标准操作码和扩展操作码的全部动作见 DWARF v4 的 6.2.5.2 与 6.2.5.3。要看真实编译单元的行号表，可以使用 [hitzhangjie/dwarfviewer](https://github.com/hitzhangjie/dwarfviewer)。

### 参考资料

* DWARF v4，https://dwarfstd.org/doc/DWARF4.pdf （本节主体；行号信息见 6.2 节，例子见附录 D.5）
* DWARF v3，https://dwarfstd.org/doc/Dwarf3.pdf （行号程序版本 3：增加 `prologue_end`、`epilogue_begin`、`isa`）
* DWARF v2，https://dwarfstd.org/doc/dwarf-2.0.0.pdf （行号程序版本 2）
* Introduction to the DWARF Debugging Format，https://dwarfstd.org/doc/Debugging-using-DWARF-2012.pdf
* dwarfviewer，https://github.com/hitzhangjie/dwarfviewer
