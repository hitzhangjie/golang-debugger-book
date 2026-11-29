## 调用帧信息（Call Frame Information）

### 功能介绍

调试器需要查看和修改调用栈上任意一次函数活动的状态。DWARF 用**调用帧信息（Call Frame Information）**记录这件事。规范名称是调用帧信息：每一份信息描述某一个调用帧在某个指令地址上如何恢复上一帧。调试器要看到更早的帧，就从当前栈顶帧开始，用每一帧自己的规则逐帧计算。整条调用栈由这些逐帧结果连接而成。

算出的规范帧地址、返回地址和寄存器值放在调试器自己的数据中，进程的寄存器保持原样。有了这些值，再结合第 8.4 节里变量的位置描述，调试器就可以读取这一帧的参数和局部变量。

DWARF 把调用帧信息编码在 `.debug_frame` 中。ELF/Linux 上还有供运行时展开使用的 `.eh_frame`。两节都由公共信息条目（Common Information Entry，CIE）和帧描述条目（Frame Description Entry，FDE）组成。标准调用帧指令的编码相同，头部约定在「`.debug_frame` 与 `.eh_frame`」一节说明。

### 调用栈展开

#### 活动记录与规范帧地址

一次子程序活动（subroutine activation）包含三部分：

- 子程序内部的一个指令地址。这个地址或者是调试器获得控制时程序停下的位置（例如断点），或者是该子程序发出另一次调用的位置，或者是被异步事件（例如信号）打断的位置；
- 栈上为这次调用分配的一块内存，称为调用帧（call frame）。标识这块调用帧的地址称为**规范帧地址（Canonical Frame Address，CFA）**；
- 执行到该指令地址时，子程序正在使用的一组寄存器。

CFA 是栈上标识当前调用帧的地址。DWARF v4 第 6.4 节给出的取法是上一帧在调用点的栈指针；进入当前函数之后，栈指针可以另有其值。CFA 的值在序言和后记执行期间保持不变，变化的是由当前寄存器计算这个值的方法。

在 x86-64 上，调用指令把返回地址压入栈。按这个取法，被调用者的 CFA 就是返回地址入栈之前调用者的 `rsp`，位于返回地址的高地址一侧。Go 在 go1.17 之前把参数和返回值放在栈上；从 go1.17 起，在采用寄存器调用约定的平台上用寄存器传递参数和返回值，寄存器放不下的部分仍留在栈上。帧指针 `rbp` 是否保存进栈，由被调用者的序言根据帧指针是否启用来决定。

按调用约定，有一组寄存器要在调用前后保持不变。被调用者若要使用其中某个寄存器，就在入口把调用者留下的值存进自己的调用帧，返回前再写回去。在调用帧上分配空间并保存这些寄存器的代码称为序言（prologue）；恢复寄存器并释放调用帧的代码称为后记（epilogue）。二者可以位于函数两端，也可以按后面列出的方式分散在函数体内。

#### 虚拟展开

目标帧位于调用栈顶部以下时，调试器要**虚拟展开（virtually unwind）**调用栈，直到该帧。展开按步进行。从当前活动开始，根据这一帧的调用帧信息恢复它保存过的寄存器，并算出上一帧的 CFA 和代码位置。逻辑上相当于从当前子程序返回到调用者。进程的寄存器和内存保持原样，展开只发生在调试器内部，因此称为虚拟展开。

这里分成两步。

第一步，取出某个指令地址上的那一行规则。在 FDE 中找到覆盖该地址的条目，先执行它引用的 CIE 的 `initial_instructions`，再执行 FDE 里的指令，直到下一条将要建立的行的地址大于目标地址。这时得到的规则说明，如何由当前帧的寄存器和内存算出上一帧的 CFA 与各个寄存器。

第二步，把当前帧已经读到的寄存器代入这一行规则，算出上一帧的 CFA、返回地址，以及被当前帧保存过的寄存器。目标若还要继续向调用者展开，就把算得的结果当作新的当前帧，再取那一帧在对应指令地址上的规则，重复这一步。DWARF v4 第 6.4 节规定的就是这种从栈顶向调用者方向的逐步计算。

假定调用链是 fn1 → fn2 → … → fnN，程序停在 fnN 的 addrN。要查看 fn1 的帧，先取 fnN 在 addrN 的规则，用 fnN 当前的寄存器算出 fn(N−1) 的 CFA 和返回地址，再对 fn(N−1) 做同样的一步，直到得到 fn1 的寄存器状态。fn1 的 FDE 给出的是从 fn1 的寄存器计算其调用者的规则；fn1 当时的寄存器值，由从 fnN 逐帧算回的结果提供。

虚拟展开从调试器已经读到的那一组寄存器算起。只有调试器停止并读过寄存器的线程，才有这组初值。

gdb 的 `bt` 列出调用帧，`frame N` 选中其中一帧，走的就是上面的过程。调试器把第 N 帧的 `rsp`、`rbp` 等算出来放在自己的数据结构里，随后 `print` 用这些值套用变量的位置描述，从而看到该帧的参数、局部变量和寄存器。这些规则只参与计算。调试器把结果记在自己的数据里，进程仍停在原来的指令上。

#### 与体系结构无关时要处理的情形

把「寄存器保存在何处、如何计算上一帧的 CFA 和代码位置」编码成与体系结构无关的形式时，DWARF v4 第 6.4 节要求考虑下面这些情形：

- 序言和后记可以分处函数的开头和结尾，也可以分散在函数体内。后记会被复制到每一处返回；编译器也会把寄存器的保存和恢复拆开，移到函数体内真正用到它们的位置；
- 编译器管理调用帧的方式不同。有的使用帧指针寄存器（frame pointer），有的不使用；
- 随着序言和后记的执行，计算 CFA 的方法会改变。CFA 的值按定义不变；
- 有的子程序没有调用帧。尾调用优化之后，调用不再建立新的栈帧。关于尾调用，可以参考 [tail recursion call optimization](http://www.ruanyifeng.com/blog/2015/04/tail-call.html)。Go 编译器不进行尾调用优化。GCC 在 `-O2`、`-O3` 和 `-Os` 下默认打开 `-foptimize-sibling-calls`，会做 sibling call 优化；
- 一个寄存器的值可以保存在另一个寄存器里，而后者按惯例不在序言中保存；
- 有的体系结构用一条特殊指令完成部分或全部寄存器保存，并在栈上留下专门的信息，说明寄存器是如何保存的；
- 有的体系结构对返回地址有特别规定。例如有的调用指令保证返回地址的低两位为零，返回指令忽略这两位。这两位可以另作他用，展开时必须单独处理。

### 虚拟展开表

DWARF 用一套与体系结构无关的基本要素来支持虚拟展开，记录子程序在其生存期内如何保存和恢复寄存器。某些机器还需要 ABI 委员会、硬件厂商或编译器实现者定义的补充信息。定义这种补充的一方称为 augmenter。

抽象地看，调用帧信息是一张很大的表：

<img src="assets/image-20191229130341692.png" alt="image-20191229130341692" style="zoom:5%;" />

- 第 1 列是指令地址，覆盖程序中每个含有代码的位置。在共享库中，这个地址是相对对象加载基址的偏移；
- 第 2 列是 CFA。计算规则或者是「寄存器加有符号偏移」，或者是一条 DWARF 表达式。DWARF v2 只有前一种；用表达式计算 CFA 从 DWARF v3 起允许；
- 其余各列以寄存器编号为表头，其中可以包括程序计数器和栈指针这类在特定体系结构上有专门身份的寄存器。具体哪一列对应哪一个寄存器，由 augmenter 规定。格中的规则说明该寄存器是否被保存，以及如何取得它在上一帧中的值。

寄存器规则如下。

- undefined：上一帧中没有可恢复的值。按惯例，被调用者不负责保持这个寄存器；
- same value：该寄存器相对上一帧没有被修改。按惯例，它属于被调用者应当保持的寄存器，但被调用者还没有改写它，因此当前值就是上一帧的值；
- offset(N)：上一帧的值保存在地址 CFA+N，N 是有符号偏移；
- val_offset(N)：上一帧的值等于 CFA+N 这个数值本身；
- register(R)：上一帧的值保存在编号为 R 的寄存器中；
- expression(E)：上一帧的值保存在 DWARF 表达式 E 算出的地址上；
- val_expression(E)：上一帧的值就是 DWARF 表达式 E 的计算结果；
- architectural：规则由 augmenter 在本规范之外定义。

DWARF v2 的规则是 undefined、same value、offset(N)、register(R) 和 architectural。val_offset(N)、expression(E) 和 val_expression(E) 从 DWARF v3 起定义。后面的调用帧指令按 DWARF v4 第 6.4.2 节列出。

若按每个代码地址存一整行，这张表的体积会非常大。相邻行里保持不变的列与上一行相同，编码时从每段子程序的起始地址起只记录发生变化的列。这些变化写成调用帧指令，由状态机解释执行，按需要还原出某一地址上的那一行。`.debug_frame` 中的条目相对于该节起点按地址大小对齐，并且只有两种：CIE 和 FDE。

#### `.debug_frame` 与 `.eh_frame`

`.debug_frame` 是 DWARF 规定的调用帧信息节，供调试器使用。它不带 `SHF_ALLOC`，不进入进程映像。带调试信息编译时，编译器把它写进目标文件；链接器把各输入文件的 `.debug_frame` 合并到输出文件的同名节。`strip` 去掉调试信息时会删除 `.debug_frame`；带 `SHF_ALLOC` 的 `.eh_frame` 仍留在文件中。

CIE 与 FDE 靠紧随初始长度之后的那个字段区分。在 `.debug_frame` 中，这个字段若是 CIE，则称为 `CIE_id`：32 位 DWARF 格式的值是 `0xffffffff`，64 位 DWARF 格式的值是 `0xffffffffffffffff`（DWARF v4 第 7.23 节）。若是 FDE，则称为 `CIE_pointer`，值是从 `.debug_frame` 节起点到相应 CIE 的偏移。

`.eh_frame` 是 ELF/Linux 上运行时展开使用的节，格式由 System V ABI 与 LSB 规定，从 DWARF 的调用帧信息派生，并带有 LSB 写明的差别。它带 `SHF_ALLOC`，进入可加载段。C++ 异常、线程取消和 glibc 的 `backtrace` 都通过它展开栈。

在 x86-64 Linux 上，GCC 与 Clang 默认打开异步展开表，生成 `.eh_frame`，这项输出不依赖 `-g`。异步展开表和异常处理都关闭时，使用 `-g` 则展开信息写在 `.debug_frame`，不使用 `-g` 则文件里没有展开信息。

GCC 在动态链接和 `-static-pie` 时把 `--eh-frame-hdr` 传给链接器；单独的 `gcc -static` 不传这个选项，而由 `crtbeginT.o` 调用 `__register_frame_info` 登记帧信息。Clang 在 Linux 上连 `-static` 也传入 `--eh-frame-hdr`。GNU ld 与 lld 收到该选项后生成 `.eh_frame_hdr`，并增加程序头 `PT_GNU_EH_FRAME`，运行时展开器用这张表按 PC 查找 FDE。GNU ld 与 lld 合并 `.eh_frame` 时，会把内容相同的 CIE 合成一条，FDE 里的相对指针在合并之后仍指回它所使用的 CIE。

GCC 与 Clang 还会在 `.eh_frame` 中使用位于 `DW_CFA_lo_user` 至 `DW_CFA_hi_user` 的厂商扩展，例如 `DW_CFA_GNU_args_size`。

`.eh_frame` 与 `.debug_frame` 的头部差别是：

- CIE 标识的值是 0，用来区分 CIE 和 FDE。`.debug_frame` 里，FDE 的 `CIE_pointer` 是从节起点到 CIE 的偏移。`.eh_frame` 里，对应字段是从该字段自身回退到 CIE 起始处（长度字段）的字节数，值必须非 0；
- CIE 的版本号是 1。字段从 augmentation 直接接到 `code_alignment_factor`，`return_address_register` 是一个字节；
- GCC 与 Clang 写出的 augmentation 以 `z` 开头，其后有一条无符号 LEB128 的 augmentation 数据长度和对应的数据，用来给出指针编码、personality routine 和语言相关数据区（LSDA）。带有指针编码时，FDE 的起始地址按该编码解释；
- 长度为 0 的记录表示 `.eh_frame` 到此结束。`.debug_frame` 读到节的末尾为止。

#### 公共信息条目（CIE）

CIE 保存多个 FDE 共用的参数和初始指令。非空的 `.debug_frame` 至少包含一个 CIE。初始规则相同的多个函数可以共用一个 CIE，一个目标文件里也可以有多个 CIE。

调用帧信息有自己的版本号，与编译单元头里的 DWARF 版本号各自编号。DWARF v4 附录 F 的对应关系是：DWARF v2 为 1，v3 为 3，v4 为 4。该表里版本号 2 留空。

DWARF v2 的 CIE 在 augmentation 之后直接是 `code_alignment_factor`，`return_address_register` 是一个 ubyte，`length` 是固定宽度的 uword，其值是地址大小的整数倍。DWARF v3 把 `return_address_register` 改为无符号 LEB128，并把长度字段改成可以区分 32 位与 64 位格式的初始长度。`address_size` 和 `segment_size` 是 DWARF v4 增加的，插在 augmentation 和 `code_alignment_factor` 之间。下面的字段顺序是 DWARF v4 的 CIE。

1. length（初始长度）。常量，表示本条 CIE 除该字段自身以外的字节数。见 DWARF v4 第 7.2.2 节与第 7.4 节：前 4 字节小于 `0xfffffff0` 时，这 4 字节就是长度，记录使用 32 位 DWARF 格式；前 4 字节为 `0xffffffff` 时，后面 8 字节才是长度，记录使用 64 位 DWARF 格式。长度字段所占字节数加上 length 的值，必须是地址大小的整数倍；
2. CIE_id（4 字节或 8 字节，与上一条选择的格式一致）。常量，用于把 CIE 和 FDE 区分开。`.debug_frame` 中的取值见上一小节；
3. version（ubyte）。调用帧信息的版本号，与编译单元的 DWARF 版本号相互独立。DWARF v4 的值是 4；
4. augmentation（以空字节结尾的 UTF-8 字符串）。标识本 CIE 以及引用它的 FDE 所使用的增补。没有增补时，这是一个零字节。读者遇到不认识的 augmentation 时，只能读取规范明确列出的字段：CIE 的 length、CIE_id、version、augmentation，以及 FDE 的 length、CIE_pointer、initial_location、address_range。`.debug_frame` 可以脱离 `.debug_info` 单独使用，所以这个字符串规定为 UTF-8；
5. address_size（ubyte）。本 CIE 以及引用它的 FDE 中，目标地址占几个字节。若存在描述这段代码的编译单元，该编译单元的 address size 必须与这里相同。此字段从 DWARF v4 起存在；
6. segment_size（ubyte）。本 CIE 以及引用它的 FDE 中，段选择器占几个字节。此字段从 DWARF v4 起存在；
7. code_alignment_factor（无符号 LEB128）。常量。建立新行时，指令地址的增量等于操作数乘以该因子；
8. data_alignment_factor（有符号 LEB128）。常量。带因子的偏移指令中，实际偏移等于操作数乘以该因子。栈向低地址增长时，该因子取负数，实际偏移为负，寄存器保存在 CFA 的低地址一侧；
9. return_address_register（无符号 LEB128）。常量，指明规则表中哪一列代表函数的返回地址。这一列可以是专为返回地址增设的列，附录 D.6 的 R8 即是如此。CIE version 为 1 时，该字段是一个 ubyte；从 CIE version 3 起改为无符号 LEB128；
10. initial_instructions（ubyte 序列）。一组规则，用来建立表的初始设置。解释这些指令之前，每一列的默认规则都是 undefined；ABI 的编写方或编译系统的编写方可以为其中任意列指定别的默认规则；
11. padding（ubyte 序列）。用 `DW_CFA_nop` 填充，使本条 CIE 的大小满足 length 的要求。

#### 帧描述条目（FDE）

一个 FDE 描述一段连续的指令地址。FDE 的长度字段把该条目称为这个函数的头部和指令流。函数代码的地址连续时，一个函数用一个 FDE 描述。地址范围不连续时，同一函数可以有多个 CIE 和多个 FDE，分别对应各段代码（DWARF v4 第 6.4.1 节）。

1. length（初始长度）。常量，表示该函数对应的头部和指令流的字节数，不包含该字段本身。32 位与 64 位格式的区分方式与 CIE 相同。长度字段所占字节数加上 length 的值，必须是地址大小的整数倍；这里的地址大小取它所引用的 CIE 中的定义；
2. CIE_pointer（4 字节或 8 字节）。常量，在 `.debug_frame` 中是所引用 CIE 相对该节起点的偏移。`.eh_frame` 中的含义见「`.debug_frame` 与 `.eh_frame`」；
3. initial_location（目标地址；`segment_size` 非 0 时前面还有段选择器）。本条目第一行对应的指令地址。段选择器的长度等于所引用 CIE 的 `segment_size`；
4. address_range（目标地址宽度的常量）。本 FDE 所描述的程序指令占多少字节；
5. instructions（ubyte 序列）。定义表行的指令序列，下一节说明；
6. padding（ubyte 序列）。用 `DW_CFA_nop` 填充，使本条 FDE 的大小满足 length 的要求。

### 调用帧指令

调用帧指令（Call Frame Instruction）可以带零个或多个操作数，有的操作数编码在操作码里。操作码的高 2 位是主操作码，低 6 位是操作数或扩展操作码（DWARF v4 第 7.23 节）。CIE 的初始指令和 FDE 的指令一起用来建立虚拟展开表。

DWARF v2 已经定义了建立表行的指令、用寄存器加偏移定义 CFA 的指令，以及 offset、restore、undefined、same value、register、remember_state、restore_state 和 nop。`DW_CFA_def_cfa_sf`、`DW_CFA_def_cfa_offset_sf`、`DW_CFA_def_cfa_expression`、`DW_CFA_expression`、`DW_CFA_offset_extended_sf`、`DW_CFA_val_offset`、`DW_CFA_val_offset_sf` 和 `DW_CFA_val_expression` 从 DWARF v3 起增加。下面按 DWARF v4 第 6.4.2 节说明每一条指令。

带 DWARF 表达式的指令不能使用 `DW_OP_call2`、`DW_OP_call4`、`DW_OP_call_ref`、`DW_OP_push_object_address` 和 `DW_OP_call_frame_cfa`。前三个调用类运算符在调用帧信息里没有对应的编译单元可供解释偏移；`DW_OP_push_object_address` 没有对象上下文；`DW_OP_call_frame_cfa` 会形成对 CFA 的循环引用。这条限制适用于 `DW_CFA_def_cfa_expression`、`DW_CFA_expression` 和 `DW_CFA_val_expression`。

#### 建立表行的指令（Row Creation Instructions）

1. `DW_CFA_set_loc`

   操作数是一个目标地址。该指令以这个地址建立新的一行，新行上其余各列先复制当前行。新地址总是大于当前地址。若本 FDE 所引用 CIE 的 `segment_size` 不为 0，目标地址之前还有一个段选择器，长度等于 `segment_size`。

2. `DW_CFA_advance_loc`

   操作数编码在操作码的低 6 位，是一个常数增量，取值 0 至 63。新行的地址等于当前行的地址加上「增量 × `code_alignment_factor`」，其余各列先复制当前行。

3. `DW_CFA_advance_loc1`

   操作数是一个 ubyte，表示常数增量。除了增量的编码和宽度，与 `DW_CFA_advance_loc` 相同。

4. `DW_CFA_advance_loc2`

   操作数是一个 uhalf，表示常数增量。除了增量的编码和宽度，与 `DW_CFA_advance_loc` 相同。

5. `DW_CFA_advance_loc4`

   操作数是一个 uword，表示常数增量。除了增量的编码和宽度，与 `DW_CFA_advance_loc` 相同。

#### 定义 CFA 的指令（CFA Definition Instructions）

1. `DW_CFA_def_cfa`

   两个操作数都是无符号 LEB128，分别是寄存器号和未提取公因子的偏移。当前 CFA 规则改为使用这个寄存器和这个偏移，偏移不再乘 `data_alignment_factor`。

2. `DW_CFA_def_cfa_sf`

   第一个操作数是表示寄存器号的无符号 LEB128，第二个是已提取公因子的有符号 LEB128 偏移。与 `DW_CFA_def_cfa` 的差别只在第二个操作数：它是有符号的，并且实际偏移等于「操作数 × `data_alignment_factor`」。

3. `DW_CFA_def_cfa_register`

   操作数是一个无符号 LEB128，表示寄存器号。当前 CFA 规则改用这个寄存器，偏移保持不变。只有当前 CFA 规则是「寄存器加偏移」时，这条指令才有效。

4. `DW_CFA_def_cfa_offset`

   操作数是一个无符号 LEB128，表示未提取公因子的偏移。当前 CFA 规则改用这个偏移，寄存器保持不变。只有当前 CFA 规则是「寄存器加偏移」时，这条指令才有效。

5. `DW_CFA_def_cfa_offset_sf`

   操作数是一个有符号 LEB128，表示已提取公因子的偏移。与 `DW_CFA_def_cfa_offset` 的差别是：操作数有符号，实际偏移等于「操作数 × `data_alignment_factor`」。只有当前 CFA 规则是「寄存器加偏移」时，这条指令才有效。

6. `DW_CFA_def_cfa_expression`

   操作数按 `DW_FORM_exprloc` 编码，是一条 DWARF 表达式。该指令把这条表达式定为计算当前 CFA 的方法。表达式运算符的限制见本节开头。

#### 寄存器规则指令（Register Rule Instructions）

1. `DW_CFA_undefined`

   操作数是一个无符号 LEB128，表示寄存器号。把该寄存器的规则设为 undefined。

2. `DW_CFA_same_value`

   操作数是一个无符号 LEB128，表示寄存器号。把该寄存器的规则设为 same value。

3. `DW_CFA_offset`

   寄存器号编码在操作码的低 6 位，因此这条指令只能表示 0 至 63 号寄存器。另一个操作数是无符号 LEB128，表示已提取公因子的偏移。该寄存器的规则改为 offset(N)，N 等于「操作数 × `data_alignment_factor`」。

4. `DW_CFA_offset_extended`

   两个操作数都是无符号 LEB128，分别是寄存器号和已提取公因子的偏移。与 `DW_CFA_offset` 的差别是寄存器号单独编码，不再受低 6 位的宽度限制。N 的算法相同。

5. `DW_CFA_offset_extended_sf`

   第一个操作数是表示寄存器号的无符号 LEB128，第二个是已提取公因子的有符号 LEB128 偏移。与 `DW_CFA_offset_extended` 的差别是第二个操作数有符号。实际偏移等于「操作数 × `data_alignment_factor`」。

6. `DW_CFA_val_offset`

   两个操作数都是无符号 LEB128，分别是寄存器号和已提取公因子的偏移。该寄存器的规则改为 val_offset(N)，N 等于「操作数 × `data_alignment_factor`」。

7. `DW_CFA_val_offset_sf`

   第一个操作数是表示寄存器号的无符号 LEB128，第二个是已提取公因子的有符号 LEB128 偏移。与 `DW_CFA_val_offset` 的差别是第二个操作数有符号。实际偏移等于「操作数 × `data_alignment_factor`」。

8. `DW_CFA_register`

   两个操作数都是无符号 LEB128，都是寄存器号。第一个寄存器的规则设为 register(R)，R 是第二个寄存器。

9. `DW_CFA_expression`

   第一个操作数是表示寄存器号的无符号 LEB128，第二个操作数是按 `DW_FORM_block` 编码的 DWARF 表达式。该寄存器的规则改为 expression(E)：表达式算出的是保存上一帧寄存器值的地址。执行表达式之前，先把当前 CFA 压入 DWARF 表达式栈。运算符限制与 `DW_CFA_def_cfa_expression` 相同。

10. `DW_CFA_val_expression`

    操作数的编码与 `DW_CFA_expression` 相同：无符号 LEB128 寄存器号，以及按 `DW_FORM_block` 编码的 DWARF 表达式。该寄存器的规则改为 val_expression(E)：表达式算出的是寄存器在上一帧的值本身。执行表达式之前，先把当前 CFA 压入表达式栈。运算符限制与 `DW_CFA_def_cfa_expression` 相同。

11. `DW_CFA_restore`

    寄存器号编码在操作码的低 6 位。把该寄存器的规则恢复成 CIE 的 `initial_instructions` 为它规定的规则。

12. `DW_CFA_restore_extended`

    操作数是一个无符号 LEB128，表示寄存器号。与 `DW_CFA_restore` 的差别是寄存器号单独编码，不再受低 6 位的宽度限制。

#### 行状态指令（Row State Instructions）

下面两条指令把一整套寄存器规则压入隐式栈，或从隐式栈取回。编译器把后记复制到函数体内每一处返回时，可以用它们记住进入这段后记之前的规则，返回路径结束之后再取回来。

1. `DW_CFA_remember_state`

   没有操作数。把当前每一个寄存器的规则压入隐式栈。

2. `DW_CFA_restore_state`

   没有操作数。从隐式栈弹出一套规则，写入当前行。

#### 填充指令（Padding Instruction）

1. `DW_CFA_nop`

   没有操作数，也不改变当前行。用来填充 CIE 或 FDE，使其大小等于 length 所要求的值。

### 使用调用帧信息

#### 确定给定地址的规则集

给定位置 L1，按 DWARF v4 第 6.4.3 节取出虚拟展开规则。先在各个 FDE 的头部中查找，用 `initial_location` 和 `address_range` 判断 L1 落在哪一个 FDE 覆盖的区间里。找到之后：

1. 读取该 FDE 所引用 CIE 的 `initial_instructions`，得到寄存器规则的初值；
2. 依次读取并处理 FDE 的指令，直到遇到 `DW_CFA_advance_loc`、`DW_CFA_set_loc`，或指令流结束。`DW_CFA_advance_loc1`、`DW_CFA_advance_loc2` 和 `DW_CFA_advance_loc4` 与 `DW_CFA_advance_loc` 一样，都会给出新的位置，按同一步处理；
3. 若遇到建立新位置的指令，先算出新位置 L2。L1 大于或等于 L2 时，执行这条指令，回到第 2 步。L1 小于 L2 时，不执行这条指令，当前这套规则就是 L1 的规则；
4. 指令流的末尾看作一条 `DW_CFA_set_loc(initial_location + address_range)`。若由此算出的 L2 小于 L1，则该 FDE 的格式不正确。

执行完上述步骤，寄存器集合中的规则适用于位置 L1。具体字节可以对照 DWARF v4 附录 D.6，也就是下一节的例子。

#### 调用地址

展开栈帧时，调试器要取得发出调用的那条指令的地址。虚拟展开表里有一列返回地址，列号由 CIE 的 `return_address_register` 给出。尾调用把这次调用消掉之后，这一列的规则为 undefined，此时没有返回地址，也没有调用地址，这一帧的虚拟展开到此结束。`DW_CFA_undefined` 可以把该列设成这个规则。

返回地址与调用地址可以处在同一上下文。生产者知道这次调用不会返回时，二者可以分属不同的上下文：另一行、另一个词法块，或者已经超出调用函数的末尾。若把返回地址所在的上下文直接当作调用点的上下文，展开会失败。

指令长度固定、并且返回地址紧接在调用指令之后的体系结构，从返回地址减去一条指令的长度，就得到调用指令的地址。x86 的指令长度不固定。返回地址若是调用指令的下一条指令，从返回地址减去 1，得到的地址是该调用指令的最后一个字节，与调用指令处于同一上下文，行号信息据此对应到调用点。

调试器展示调用栈时要的是调用点的源码位置和那一帧的上下文。`bt` 列出各帧、`frame` 选中某一帧时，使用的就是这个与调用点处于同一上下文的地址。

早期 Linux 的引导代码 `head.s` 要完成 BIOS 16 位实模式到 32/64 位模式的切换，包括重建寻址、中断向量表和 GDT，然后进入内核主函数。这段路径不会返回，引导代码用 `ret` 转到主函数的地址，以此代替 `call`。转移发生的位置和用作返回地址的位置因此不在同一个上下文。这里用它说明返回地址和转移点可以不在同一上下文。

### 示例：附录 D.6

下面的例子取自 DWARF v4 附录 D.6。机器按 Motorola 88000 的风格假定，图号沿用该附录的图 63 至图 66。

#### 机器约定

- 内存按字节寻址；
- 指令都是 4 字节定长，并且按字对齐；
- 指令操作数的一般形式是 `<destination.reg>, <source.reg>, <constant>`；
- load、store 的内存地址等于源寄存器的值加上常量；
- 有 8 个 4 字节寄存器。R0 总是 0。R1 在调用时保存返回地址。R2、R3 是临时寄存器，调用时不必保存原值。R4、R5、R6 在调用时必须保存原值。R7 是栈指针；
- 栈从高地址向低地址增长；
- 体系结构 ABI 规定栈指针 R7 与 CFA 相同。

#### foo 的机器指令

下面是函数 foo 的序言和后记。除栈指针外，这段代码还使用了帧指针。第一列是指令地址。`<fs>` 是栈帧大小，本例为 12 字节。

<img src="assets/image-20191229171656174.png" alt="image-20191229171656174" width="600px" />

#### foo 的虚拟展开表

图 63 对应的虚拟展开表是图 64，`.debug_frame` 中的 CIE 与 FDE 分别是图 65 和图 66。图 64 使用下面的记号：

1. R8 表示返回地址。这台机器没有 R8 这个物理寄存器，它是规则表里的返回地址列；
2. s 表示 same value；
3. u 表示 undefined；
4. rN 表示 register(N)；
5. cN 表示 offset(N)；
6. a 表示 architectural。

<img src="assets/image-20191229172236863.png" alt="image-20191229172236863" width="600px" />

#### CIE 的初始指令建立第一行

表的第一行由 foo 的 FDE 所引用的 CIE 的初始指令建立。图 65 是这条 CIE。CIE 规定返回地址列是 R8。这台机器在调用时把返回地址放在 R1，所以入口处 R8 的值在 R1 中。

<img src="assets/image-20191229172436047.png" alt="image-20191229172436047" width="600px" />

第一条指令执行之前，PC 等于符号 foo 的地址，R7 仍是调用者的栈指针，`sub` 还没有执行。初始指令按下面的顺序填写第一行。

- `DW_CFA_def_cfa(7, 0)` 把 CFA 定为 [R7]+0，也就是当前的 R7。第一行的位置和 CFA 记为 `foo [R7]+0`；
- `DW_CFA_same_value(0)` 把 R0 设为 same value。R0 的值总是 0，相对上一帧没有改变。行变成 `foo [R7]+0 s`；
- `DW_CFA_undefined(1)`、`DW_CFA_undefined(2)`、`DW_CFA_undefined(3)` 把 R1、R2、R3 设为 undefined。这三个都是调用者不必由被调用者保存的寄存器，上一帧里它们的值不可恢复。R1 里此时存放的是返回地址，记在 R8 那一列；R1 这一列记录的是上一帧里 R1 的旧值。图 64 里 R1 一列自始至终是 `u`。行变成 `foo [R7]+0 s u u u`；
- `DW_CFA_same_value(4)`、`DW_CFA_same_value(5)`、`DW_CFA_same_value(6)` 把 R4、R5、R6 设为 same value。它们属于调用时必须保持的寄存器，入口处还没有被改写。行变成 `foo [R7]+0 s u u u s s s`；
- 图 65 中对应 R7 的初始指令是 `DW_CFA_same_value(7)`，注释为 “R7 preserve”。图 64 把 R7 列记为 `a`。附录的 ABI 约定是：上一帧的 R7 等于当前 CFA。第一条指令执行前，R7 的当前值等于 CFA，same value 与 architectural 在这一行得到同一个数。`sub` 执行后 R7 等于 CFA 减去 `<fs>`，上一帧的 R7 仍然是 CFA，图 64 此后各行的 R7 列保持为 `a`。按图 64，第一行记为 `foo [R7]+0 s u u u s s s a`；
- `DW_CFA_register(8, 1)` 把 R8 的规则设为 register(1)。R8 是返回地址列，入口处返回地址在 R1 中。行变成 `foo [R7]+0 s u u u s s s a r1`；
- 随后的 `DW_CFA_nop` 只把 CIE 填充到 length 所要求的大小，不改变表行。

上述指令执行之后，第一行是 `foo [R7]+0 s u u u s s s a r1`。表中地址为 addr 的那一行，表示 PC 等于 addr、该地址上的指令尚未执行时的规则。

#### FDE 的指令建立后续各行

图 66 是图 63 对应的 FDE。其中 `<fs>` 是栈帧大小 12，`<caf>` 是代码对齐因子 4，`<daf>` 是数据对齐因子 `-4`。这三个数里，后两个写在 CIE 中，`<fs>` 来自 foo 的序言。

<img src="assets/IMG_0050.JPG" alt="IMG_0050" width="600px" />

FDE 里的指令由编译器根据每条机器指令对 CFA 和被保存寄存器的影响写出：需要新的一行时先移动位置，再修改受影响的那一列。下面用图 63 的前三条序言指令说明这个对应。机器指令再列一次，便于对照。

<img src="assets/image-20191229171656174.png" alt="image-20191229171656174" width="600px" />

第一行 `foo [R7]+0 s u u u s s s a r1` 已经由 CIE 建立。它表示 PC 停在 foo、`sub` 尚未执行时如何计算 CFA、如何恢复各寄存器。

- `foo: sub R7, R7, <fs>`

  这条指令执行后 R7 减少 `<fs>`，也就是为 foo 分配了 12 字节的栈帧。CFA 的值不变，计算式里的 R7 变了，所以要把偏移从 0 改成 12。FDE 先用 `DW_CFA_advance_loc(1)` 建立新行，地址增加 `code_alignment_factor × 1 = 4`，到达 foo+4；再用 `DW_CFA_def_cfa_offset(12)` 保持寄存器 R7，把未提取公因子的偏移改为 12。其他列从第一行复制。

  第二行是 `foo+4 [R7]+fs s u u u s s s a r1`，其中 fs 为 12。它表示 PC 停在 foo+4、下一条 store 尚未执行时的规则。

- `foo+4: store R1, R7, (<fs>-4)`

  R1 中是返回地址。此时 R7 已经等于 CFA 减去 `<fs>`，store 的地址是 R7 + `<fs>` - 4，即 CFA - 4，也就是 foo 栈帧里最高的 4 个字节。要修改的是返回地址列 R8，R1 这一列保持 undefined。`DW_CFA_advance_loc(1)` 把地址移到 foo+8；`DW_CFA_offset(8, 1)` 把 R8 改为 offset(N)，N 等于 `1 × data_alignment_factor = 1 × (-4) = -4`，记号是 `c-4`。

  第三行是 `foo+8 [R7]+fs s u u u s s s a c-4`。

- `foo+8: store R6, R7, (<fs>-8)`

  这条指令把 R6 保存到 R7 + `<fs>` - 8。代入 R7 = CFA - `<fs>`，地址是 CFA - 8，即从 CFA 向低地址方向的第 4 个字节起的 4 个字节。`DW_CFA_advance_loc(1)` 把地址移到 foo+12；`DW_CFA_offset(6, 2)` 把 R6 改为 offset(N)，N 等于 `2 × (-4) = -8`，记号是 `c-8`。

  第四行是 `foo+12 [R7]+fs s u u u s s c-8 a c-4`。

图 66 中其余指令的对应方式相同：先用 `DW_CFA_advance_loc` 把行定位到下一条会改变规则的地址，再修改 CFA 或相应寄存器。后记里的 `DW_CFA_restore` 把指定寄存器恢复成 CIE 初始指令为它规定的规则，`DW_CFA_def_cfa_register` 和 `DW_CFA_def_cfa_offset` 则调整 CFA 的算法。图 64 从 foo+64 到 foo+80 的各行是这些指令的结果。给定指令地址之后如何取出规则、如何得到调用地址，上一节已经给出步骤。

### 本节小结

本节主要探讨了 DWARF 的调用帧信息（Call Frame Information），核心内容包括：虚拟展开表的列、寄存器规则，以及调试器如何在内部从栈顶逐帧计算，进程状态保持不变；DWARF v4 的 CIE、FDE 和调用帧指令，以及 v2、v3 在字段和指令上的差别，还有 ELF/Linux 上 `.debug_frame` 与 `.eh_frame` 的差别；附录 D.6 中由序言、后记的机器指令生成表行的过程。本节内容为读者学习后面按指令地址恢复调用栈，并结合 DIE 的位置描述读取非栈顶帧的参数和局部变量打下了基础。
