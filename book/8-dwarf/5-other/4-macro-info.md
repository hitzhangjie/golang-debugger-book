## 宏信息

Go 语言没有 C 风格的宏，开发 Go 调试器也不需要处理宏信息。本节介绍的是 DWARF 标准本身，读者可以跳过，也可以把它当作延伸阅读。

C 和 C++ 用宏替换源程序中的文本。宏可以定义在当前源文件里，也可以定义在被包含的文件里。这种宏不属于目标语言中的构造，DWARF 用来描述变量、类型和子程序的条目难以表示宏的定义，其余调试信息反映的是宏展开之后的源码。宏信息表(macro information table)把程序员写下的原文留在调试信息中。调试器可以据此显示一个宏的定义，也可以把宏对应回源语言里的写法。用户看到的仍是带宏的源文件，生成的代码对应展开之后的结果。

### 条目与编码

DWARF v4 把一个编译单元的宏信息放在 `.debug_macinfo` 中。编译单元 DIE 用 `DW_AT_macro_info` 指向本单元数据的第一个字节。这个属性的类别是 macptr，形式是 `DW_FORM_sec_offset`。32 位 DWARF 格式中该偏移占 4 字节，64 位格式中占 8 字节。它和 8.4 所说的 macptr、8.5.2 里 `DW_AT_stmt_list` 的 lineptr 一样，都是记在编译单元 DIE 上的节内偏移，分别指向宏信息 section 和 `.debug_line`。

每个编译单元的内容是一串 macinfo 条目。每条条目由一个类型码和至多两个操作数组成，类型码占一个字节。序列以类型码为 0 的条目结束，这条结束条目没有操作数。类型有五种：`DW_MACINFO_define` 表示宏定义，`DW_MACINFO_undef` 表示取消定义，`DW_MACINFO_start_file` 表示开始一次源文件包含，`DW_MACINFO_end_file` 表示当前包含结束，`DW_MACINFO_vendor_ext` 表示厂商自己的宏信息指令。`DW_MACINFO_vendor_ext` 的两个操作数是一个常量和一个以 NUL 结尾的字符串，含义由实现定义；消费者应当忽略自己不理解的这种条目。下面的例子没有这种条目。

`DW_MACINFO_define` 和 `DW_MACINFO_undef` 的第一个操作数是行号，第二个操作数是直接放在条目中、以字节 0 结尾的字符串。undef 的字符串只有被取消定义的符号名。define 的字符串从宏名开始。函数式宏(function-like macro)紧接着写上包括括号在内的形参表：宏名和左括号之间没有空白，相邻形参之间也没有空白，形参只用逗号分隔，右括号和定义文本之间恰好有一个空格。普通宏(normal macro)没有形参表，宏名和定义文本之间恰好有一个空格。

`DW_MACINFO_start_file` 的两个操作数是包含指令所在的行号，以及行号表中的文件编号。编号与 `.debug_line` 使用同一套（见 8.5.2），文件名放在行号表的文件项里。`DW_MACINFO_end_file` 没有操作数。生成者必须为提交给编译器的主源文件写一对 start_file 和 end_file，其中 start_file 的行号为 0，文件编号指向行号表里的主源文件。该源文件中的定义、取消定义和包含记在这一对条目之间。

源码文本之外的定义和取消定义，包括编译命令行上的选项和编译器自己补充的符号，应当各占一条 define 或 undef。表示这些编译选项的条目出现在该编译单元第一条 start_file 之前，行号为 0。一个编译单元里的条目顺序与编译器处理相应指令的顺序相同；命令行选项之间保持交给编译器时的顺序，编译器隐式补充的定义、取消定义与命令行上的显式选项之间保持应有的相对顺序。

类型码的数值如下。行号、文件编号和 `DW_MACINFO_vendor_ext` 的常量使用无符号 LEB128（ULEB128），编码方法见 8.5.5。类型码 0 用来结束序列，它不在下表的类型名之中。

| 类型名 | 编码 | 操作数 |
| --- | --- | --- |
| `DW_MACINFO_define` | `0x01` | 行号，以 NUL 结尾的字符串 |
| `DW_MACINFO_undef` | `0x02` | 行号，以 NUL 结尾的字符串 |
| `DW_MACINFO_start_file` | `0x03` | 行号，文件编号 |
| `DW_MACINFO_end_file` | `0x04` | 无 |
| `DW_MACINFO_vendor_ext` | `0xff` | 常量，以 NUL 结尾的字符串 |

### 编译示例

下面用 GCC 实际生成一份 DWARF v4 宏信息。头文件 `util.h` 只有一行：

```c
#define ADD(x, y) ((x)+(y))
```

主源文件 `main.c` 如下。第 1 行是包含，第 3 行定义普通宏，第 9 行取消该定义。

```c
#include "util.h"

#define MAX 100

int main(void) {
    return ADD(1, MAX);
}

#undef MAX
```

在这两个文件所在的目录中编译并转储。编译器是 GCC 13.3.0（`gcc (Ubuntu 13.3.0-6ubuntu2~24.04.1) 13.3.0`），转储工具是 GNU readelf 2.42（GNU Binutils for Ubuntu）。

```text
gcc -gdwarf-4 -gstrict-dwarf -g3 -ffreestanding -DDEBUG=1 -c main.c -o main.o
readelf --debug-dump=macro main.o
```

同一套 GCC 上，`-gdwarf-4 -g` 不写出宏信息节；`-gdwarf-4 -g3` 写出的是 `.debug_macro`。命令里的 `-gstrict-dwarf` 使这份目标文件使用 `.debug_macinfo`，编译单元带有 `DW_AT_macro_info`。`-ffreestanding` 使 GCC 不预先包含 `stdc-predef.h`，转储中的文件包含只对应源码里的 `#include "util.h"`。

`readelf -S` 可以看到 `.debug_macinfo`。`.debug_info` 中该编译单元的版本是 4，单元头把 Length 标为 32-bit，因此这里的节偏移占 4 字节，属性值指向节的起点：

```text
    <2d>   DW_AT_macro_info  : 0
```

`DW_MACINFO_start_file` 的文件编号要到同一编译单元的行号表里查。`readelf --debug-dump=line` 给出的文件名表是：

```text
 The File Name Table (offset 0x1d):
  Entry	Dir	Time	Size	Name
  1	0	0	0	main.c
  2	0	0	0	util.h
```

`readelf --debug-dump=macro` 的开头是：

```text
Contents of the .debug_macinfo section:

 DW_MACINFO_define - lineno : 0 macro : __STDC__ 1
```

第一条 `DW_MACINFO_start_file` 之前共有 395 条 `DW_MACINFO_define`，行号都是 0。上面列出的是其中第一条，属于编译器自己补充的预定义。最后一条来自命令行 `-DDEBUG=1`。中间 393 条同样是编译器预定义，格式与第一条相同，这里不逐条抄录。从最后一条命令行定义起，直到 readelf 文本转储的末尾，输出是：

```text
 DW_MACINFO_define - lineno : 0 macro : DEBUG 1
 DW_MACINFO_start_file - lineno: 0 filenum: 1
 DW_MACINFO_start_file - lineno: 1 filenum: 2
 DW_MACINFO_define - lineno : 1 macro : ADD(x,y) ((x)+(y))
 DW_MACINFO_end_file
 DW_MACINFO_define - lineno : 3 macro : MAX 100
 DW_MACINFO_undef - lineno : 9 macro : MAX
 DW_MACINFO_end_file
```

`DEBUG 1` 与源码里的普通宏使用同一套字符串：名字、一个空格、定义文本。它和前面那些编译器预定义都排在第一条 start_file 之前。这次 GCC 先写预定义，再写命令行上的 `-D`。

下一条 start_file 的行号是 0、文件编号是 1，对应提交给编译器的主源文件 `main.c`。再下一条 start_file 的行号是 1、文件编号是 2，对应 `main.c` 第 1 行的 `#include "util.h"`。头文件第 1 行的函数式宏在源码里写成 `ADD(x, y)`，条目字符串是 `ADD(x,y) ((x)+(y))`：形参之间的空格没有保留，右括号和定义文本之间有一个空格。紧随的 end_file 结束 `util.h`。

其后是 `main.c` 第 3 行的普通宏 `MAX 100`，以及第 9 行的 `#undef MAX`，字符串只有 `MAX`。转储中最后一条 `DW_MACINFO_end_file` 结束主源文件。

readelf 的文本转储不打印结束序列的类型码 0。`readelf -x .debug_macinfo` 显示这一节的最后两个字节是 `04 00`：`0x04` 是主源文件的 `DW_MACINFO_end_file`，`0x00` 结束本编译单元的条目序列。

从 DWARF v5 起，宏信息改存于更紧凑的 `.debug_macro`，编译单元用 `DW_AT_macros` 指向它。v5 的条目格式与本节不同，这里不展开。

本节依据的是 DWARF v4 标准。`DW_AT_macro_info` 见标准 3.1.1 节；宏信息条目见 6.3 节，其中 6.3.1 是条目类型，6.3.2 是主源文件，6.3.3 是命令行与源码之外的定义，6.3.4 是条目顺序；32 位与 64 位格式下节偏移的字节数见 7.4 节；类型码见 7.22 节图 39。
