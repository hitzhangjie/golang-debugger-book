## 宏信息

Go 语言没有 C 风格的宏，开发 Go 调试器也不需要处理宏信息。本节介绍的是 DWARF 标准本身，读者可以跳过，也可以把它当作延伸阅读。

C 和 C++ 的宏在编译时就被替换掉了。变量、类型、子程序这些调试信息描述的是替换之后的程序。宏信息另外把程序员写下的原文记下来，调试器才能在带宏的源文件上显示一个宏当时是怎么定义的。

下面这份 C 代码一次带出几种条目。头文件 `util.h`：

```c
#define ADD(x, y) ((x)+(y))
```

主源文件 `main.c`。第 1 行包含头文件，第 3 行定义普通宏，第 9 行取消这个定义。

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

`-gdwarf-4 -g` 不写宏信息。同一套 GCC 上，`-gdwarf-4 -g3` 写出来的是 DWARF v5 的 `.debug_macro`；加上 `-gstrict-dwarf` 才是 v4 的 `.debug_macinfo`，编译单元上有 `DW_AT_macro_info`。`-ffreestanding` 让 GCC 不要预先包含 `stdc-predef.h`，转储里的文件包含就只剩下源码中的 `#include "util.h"`。`-DDEBUG=1` 是写在源码外面的定义，用来看这类条目放在哪里。

`readelf -S` 能看到 `.debug_macinfo`。这份编译单元是 32 位 DWARF，单元头里的 Length 标成 32-bit，所以 `DW_AT_macro_info` 这个节内偏移占 4 字节。属性值是 0，指向这一节的开头：

```text
    <2d>   DW_AT_macro_info  : 0
```

64 位 DWARF 里同一偏移占 8 字节。属性类别是 macptr，形式是 `DW_FORM_sec_offset`。

一个编译单元在这一节里是一串条目。每条先是一个字节的类型码，后面至多两个操作数。`DW_MACINFO_start_file` 的文件编号要到同一编译单元的行号表里查文件名。`readelf --debug-dump=line` 给出：

```text
 The File Name Table (offset 0x1d):
  Entry	Dir	Time	Size	Name
  1	0	0	0	main.c
  2	0	0	0	util.h
```

宏信息转储的开头是：

```text
Contents of the .debug_macinfo section:

 DW_MACINFO_define - lineno : 0 macro : __STDC__ 1
```

第一条 `DW_MACINFO_start_file` 之前有 395 条 `DW_MACINFO_define`，行号都是 0。第一条是编译器自己补的预定义。最后一条来自命令行上的 `-DDEBUG=1`。中间 393 条也是编译器预定义，格式一样，这里不逐条抄。从这条命令行定义一直到转储末尾：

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

源码里没有的定义和取消定义，包括命令行选项和编译器自己补的符号，各写一条 define 或 undef，行号为 0，并且排在这个编译单元第一条 start_file 之前。这次 GCC 先写预定义，再写命令行上的 `-D`。条目的先后就是编译器处理这些指令的先后。

`DEBUG 1` 是普通宏的字符串：名字、一个空格、定义文本。`DW_MACINFO_define` 和 `DW_MACINFO_undef` 都是先一个行号，再一个直接放在条目里、以字节 0 结尾的字符串。

下一条 start_file 的行号是 0、文件编号是 1，就是交给编译器的主源文件 `main.c`。主源文件必须有这样一对 start_file 和 end_file，start_file 的行号固定为 0。这个文件里的定义、取消定义和包含，都记在这一对中间。再下一条 start_file 的行号是 1、文件编号是 2，对应 `main.c` 第 1 行的 `#include "util.h"`。start_file 的两个操作数就是包含所在的行号，以及行号表里的文件编号。`DW_MACINFO_end_file` 没有操作数。

头文件第 1 行在源码里写成 `ADD(x, y)`，条目里是 `ADD(x,y) ((x)+(y))`。函数式宏把形参表直接接在名字后面：名字和左括号之间没有空白，形参之间也没有空白，只用逗号隔开，右括号和定义文本之间恰好一个空格。紧跟着的 end_file 结束 `util.h`。

回到 `main.c`，第 3 行的 `MAX 100` 是普通宏，没有形参表，名字和定义文本之间恰好一个空格。第 9 行的 `#undef MAX` 是 `DW_MACINFO_undef`，字符串里只有符号名 `MAX`。最后一条 end_file 结束主源文件。

readelf 的文本转储不打印用来结束序列的类型码 0。`readelf -x .debug_macinfo` 里这一节的最后两个字节是 `04 00`：`0x04` 是主源文件的 end_file，`0x00` 结束本编译单元的条目序列，这条结束条目没有操作数。

类型码还有一个 `DW_MACINFO_vendor_ext`（`0xff`），后面是一个常量和一个以 NUL 结尾的字符串，含义由实现自己定。上面的转储里没有这种条目，消费者碰到不认识的应当忽略。行号、文件编号和这个常量都用无符号 LEB128。类型码本身占一个字节，数值如下。

| 类型名 | 编码 | 操作数 |
| --- | --- | --- |
| `DW_MACINFO_define` | `0x01` | 行号，以 NUL 结尾的字符串 |
| `DW_MACINFO_undef` | `0x02` | 行号，以 NUL 结尾的字符串 |
| `DW_MACINFO_start_file` | `0x03` | 行号，文件编号 |
| `DW_MACINFO_end_file` | `0x04` | 无 |
| `DW_MACINFO_vendor_ext` | `0xff` | 常量，以 NUL 结尾的字符串 |

从 DWARF v5 起，宏信息改存于更紧凑的 `.debug_macro`，编译单元用 `DW_AT_macros` 指向它。v5 的条目格式与本节不同，这里不展开。

宏信息见 DWARF v4 标准第 6.3 节。
