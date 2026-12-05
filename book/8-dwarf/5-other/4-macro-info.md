## 宏信息

Go 语言没有 C 风格的宏，开发 Go 调试器也不需要处理宏信息。本节介绍的是 DWARF 标准本身，读者可以跳过，也可以把它当作延伸阅读。

C 和 C++ 的宏在编译时就被替换掉了。变量、类型、子程序这些调试信息描述的是替换之后的程序。宏信息另外把程序员写下的原文记下来，调试器才能在带宏的源文件上显示一个宏当时是怎么定义的。

头文件 `util.h`：

```c
#define ADD(x, y) ((x)+(y))
```

主源文件 `main.c`：

```c
#include "util.h"

#define MAX 100

int main(void) {
    return ADD(1, MAX);
}

#undef MAX
```

在这两个文件所在的目录里编译并转储。编译器是 GCC 13.3.0（`gcc (Ubuntu 13.3.0-6ubuntu2~24.04.1) 13.3.0`），转储工具是 GNU readelf 2.42（GNU Binutils for Ubuntu）。

```text
gcc -gdwarf-4 -gstrict-dwarf -g3 -ffreestanding -DDEBUG=1 -c main.c -o main.o
readelf --debug-dump=macro main.o
```

`-gdwarf-4 -g` 不写宏信息。同一套 GCC 上，`-gdwarf-4 -g3` 写出的是 DWARF v5 的 `.debug_macro`；加上 `-gstrict-dwarf` 才是 v4 的 `.debug_macinfo`。`-ffreestanding` 让 GCC 不要预先包含 `stdc-predef.h`，转储里的文件包含就只剩下 `#include "util.h"`。`-DDEBUG=1` 是写在源码外面的定义。

编译单元 DIE 的 `DW_AT_macro_info` 是指向 `.debug_macinfo` 的节内偏移，类别是 macptr，形式是 `DW_FORM_sec_offset`。这份编译单元的 Length 标成 32-bit，所以该偏移占 4 字节，值是 0，指向节的开头。64 位 DWARF 里占 8 字节。

```text
    <2d>   DW_AT_macro_info  : 0
```

文件编号对应同一编译单元行号表里的名字。`readelf --debug-dump=line` 给出：

```text
 The File Name Table (offset 0x1d):
  Entry	Dir	Time	Size	Name
  1	0	0	0	main.c
  2	0	0	0	util.h
```

`readelf --debug-dump=macro` 里，第一条 `start_file` 之前有 395 条 `DW_MACINFO_define`，行号都是 0。第 1 行是其中第一条。第 2 行到第 394 行是其余的编译器预定义，格式相同，下面省略。第 395 行起是命令行定义和源码里的条目，直到文本转储的末尾。

```text
  1  DW_MACINFO_define - lineno : 0 macro : __STDC__ 1
     ……第 2 行到第 394 行省略……
395  DW_MACINFO_define - lineno : 0 macro : DEBUG 1
396  DW_MACINFO_start_file - lineno: 0 filenum: 1
397  DW_MACINFO_start_file - lineno: 1 filenum: 2
398  DW_MACINFO_define - lineno : 1 macro : ADD(x,y) ((x)+(y))
399  DW_MACINFO_end_file
400  DW_MACINFO_define - lineno : 3 macro : MAX 100
401  DW_MACINFO_undef - lineno : 9 macro : MAX
402  DW_MACINFO_end_file
```

- 第 1 行是编译器自己补的 `__STDC__`，源码里没有。行号为 0，排在本编译单元第一条 `start_file` 之前。第 2 行到第 394 行与它同类。
- 第 395 行来自命令行 `-DDEBUG=1`，同样排在第一条 `start_file` 之前。这次 GCC 先写预定义，再写命令行上的 `-D`。条目的先后就是编译器处理这些指令的先后。
- 第 396 行开始主源文件。行号 0、文件编号 1，对应文件名表里的 `main.c`。交给编译器的主源文件必须有一对 `start_file` 和 `end_file`，这一对里 `start_file` 的行号固定为 0。`main.c` 里的定义、取消定义和包含记在第 396 行和第 402 行之间。
- 第 397 行对应 `main.c` 第 1 行的 `#include "util.h"`。文件编号 2 是 `util.h`。`start_file` 的两个操作数是包含所在的行号，以及行号表里的文件编号。
- 第 398 行是 `util.h` 第 1 行的函数式宏。源码写成 `ADD(x, y)`，条目是 `ADD(x,y) ((x)+(y))`：名字和左括号之间没有空白，形参之间也没有空白，只用逗号隔开，右括号和定义文本之间恰好一个空格。
- 第 399 行结束 `util.h`。`DW_MACINFO_end_file` 没有操作数。
- 第 400 行是 `main.c` 第 3 行的普通宏 `MAX`。没有形参表，名字和定义文本之间恰好一个空格，字符串是 `MAX 100`。第 1 行和第 395 行也是这种字符串。
- 第 401 行是 `main.c` 第 9 行的 `#undef MAX`。`DW_MACINFO_define` 和 `DW_MACINFO_undef` 都是先写行号，再写一个直接放在条目里、以字节 0 结尾的字符串。undef 的字符串里只有符号名，这里是 `MAX`。
- 第 402 行结束主源文件 `main.c`。

readelf 的文本转储不打印结束序列的类型码 0。`readelf -x .debug_macinfo` 里这一节的最后两个字节是 `04 00`：`0x04` 是第 402 行，`0x00` 结束本编译单元的条目序列，这条结束条目没有操作数。

类型码还有一个 `DW_MACINFO_vendor_ext`（`0xff`），后面是一个常量和一个以 NUL 结尾的字符串，含义由实现自己定。上面的转储里没有这种条目，消费者碰到不认识的应当忽略。行号、文件编号和这个常量都用无符号 LEB128。类型码本身占一个字节：

| 类型名 | 编码 | 操作数 |
| --- | --- | --- |
| `DW_MACINFO_define` | `0x01` | 行号，以 NUL 结尾的字符串 |
| `DW_MACINFO_undef` | `0x02` | 行号，以 NUL 结尾的字符串 |
| `DW_MACINFO_start_file` | `0x03` | 行号，文件编号 |
| `DW_MACINFO_end_file` | `0x04` | 无 |
| `DW_MACINFO_vendor_ext` | `0xff` | 常量，以 NUL 结尾的字符串 |

从 DWARF v5 起，宏信息改存于更紧凑的 `.debug_macro`，编译单元用 `DW_AT_macros` 指向它。v5 的条目格式与本节不同，这里不展开。

### 本节小结

本节主要探讨了 DWARF 如何把宏的原文留在调试信息中，核心内容包括：Go 没有 C 风格的宏，开发 Go 调试器也不需要处理宏信息，本节可以跳过，或当作延伸阅读；DWARF v4 把宏信息放在 `.debug_macinfo` 中，编译单元 DIE 的 `DW_AT_macro_info` 是指向该节的节内偏移，类别是 macptr，形式是 `DW_FORM_sec_offset`，32 位 DWARF 中占 4 字节，64 位中占 8 字节；`start_file` 的文件编号对应行号表里的文件名；编译器预定义和命令行上的定义出现在第一条 `start_file` 之前，行号为 0；条目由类型码和操作数组成，类型有 `DW_MACINFO_define`、`DW_MACINFO_undef`、`DW_MACINFO_start_file`、`DW_MACINFO_end_file` 和 `DW_MACINFO_vendor_ext`，序列以类型码 0 结束；在 GCC 13.3.0 上，`-gdwarf-4 -g` 不写宏信息，`-gdwarf-4 -g3` 写出 DWARF v5 的 `.debug_macro`，加上 `-gstrict-dwarf` 才得到 v4 的 `.debug_macinfo`。从 DWARF v5 起，宏信息改存于 `.debug_macro`，编译单元用 `DW_AT_macros` 指向它，v5 的条目格式这里不展开。本节内容为读者学习后续的变长整数编码打下了基础。

宏信息见 DWARF v4 标准第 6.3 节。
