## 减少DWARF数据量

### 编码减少数据量

DWARF 的编码分散在规范的多章里，本书不把它们收成单独的一章。全书共用的变长整数编码 LEB128 已经在 8.5.5 介绍。DIE 本身的编码在 8.4.4。规范第 6 章 Other Debugging Information 的内容，主要就是 8.5.1 至 8.5.4 那些表：加速访问、行号、宏信息和调用帧。规范第 7 章 Data Representation 还规定了属性形式（attribute form）以及其他表示方法。本书不按第 7 章逐节展开。

与 DWARF v1 相比，从 v2 起，标准自身的编码已经明显减小了调试信息的体积。那些被替代的旧格式这里不再罗列。即便如此，编译器生成的调试信息往往仍然很大，常常大于可执行代码和数据本身。因此本节的重点放在标准编码之外：在目标文件层面对调试节做压缩，以及把调试信息去掉之后，文件还剩多大。

### 在目标文件里压缩调试节

压缩发生在 ELF 和链接器这一层。DWARF 规范把调试信息的编码规定在编译单元、DIE 和各种表里，zlib 属于目标文件对调试节的后处理。Linux 上常见的做法，是用 zlib 压缩不参与加载的 `.debug_*` 节，并在节头置上 `SHF_COMPRESSED`。该标志的值是 `0x800`。装入内存的节带 `SHF_ALLOC`，调试节不参与加载，才可以带 `SHF_COMPRESSED`。`readelf -S` 的 Flags 列把这个标志显示为 `C`。7.2 节的节头表里，Flags 列的 `C` 就是它。

64 位 ELF 里，被压缩的节以 `Elf64_Chdr` 开头，这个头占 24 字节。`ch_type` 为 `ELFCOMPRESS_ZLIB`（值为 1）时，头后面是 zlib 数据。`ch_size` 是解压后的字节数。`readelf -S` 显示的 Size 取节头里的 `sh_size`，也就是这一节在文件中的长度，包含压缩头和压缩后的字节。`readelf -t` 会另起一行写出算法、解压后长度和对齐。

Go 1.24 在 ELF 上默认压缩 DWARF。链接器选项 `-compressdwarf` 的默认值是 true。关闭的写法是 `go build -ldflags=-compressdwarf=false`。关闭之后节名仍是 `.debug_*`，Flags 为空，节内容是 DWARF 原文。内部链接时，只有压缩后更小的节会换成压缩形式；压缩后的长度不小于原文的节保持原样。`.debug_gdb_scripts` 只有 24 字节。压缩头是 24 字节，加上 zlib 数据后只会比原文更大，所以按前面的规则保持原样，不带 `C`。

把节名改成 `.zdebug_*`、节头不设 `SHF_COMPRESSED`，是另一套标记。Go 1.24.13 在 ELF 上不使用这种节名，压缩与否都写在 `.debug_*` 里。下面的测量是 linux/amd64、`CGO_ENABLED=0`、`GOAMD64=v1` 的纯 Go 程序，默认 `-buildmode=exe`，走内部链接，压缩由 Go 链接器完成。产物没有 `.interp`，`readelf -h` 的 Type 为 `EXEC`，`file` 报告 statically linked。外部链接时，Go 在系统链接器支持的情况下传入 `--compress-debug-sections=zlib`，字节布局以那个链接器为准。

### 同一个程序的体积

测量用的编译器是 go1.24.13 linux/amd64，`readelf` 和 `objcopy` 来自 GNU Binutils 2.42。源文件按 gofmt 书写，模块文件把 `go` 行固定为 `1.24.0`。`-trimpath` 去掉本机绝对路径，`-buildvcs=false` 不写入版本控制信息，换一个目录再构建，文件大小不变。命令在该模块目录中执行，构建目标是 `.`。不写 `go.mod`、直接 `go build main.go` 时，默认构建是 2208743 字节，与下面的 2208759 不同。

```go
package main

import "fmt"

func main() {
	fmt.Println("hello, dwarf")
}
```

```
module shrinkdemo

go 1.24.0
```

```bash
$ go version
go version go1.24.13 linux/amd64
$ CGO_ENABLED=0 GOAMD64=v1 go build -trimpath -buildvcs=false -o hello.default .
$ CGO_ENABLED=0 GOAMD64=v1 go build -trimpath -buildvcs=false -ldflags=-compressdwarf=false -o hello.nocompress .
$ CGO_ENABLED=0 GOAMD64=v1 go build -trimpath -buildvcs=false -ldflags=-w -o hello.nodwarf .
$ CGO_ENABLED=0 GOAMD64=v1 go build -trimpath -buildvcs=false -ldflags=-s -o hello.nosym .
$ objcopy --strip-debug hello.default hello.stripped
$ wc -c hello.default hello.nocompress hello.stripped hello.nodwarf hello.nosym
 2208759 hello.default
 3732575 hello.nocompress
 1542696 hello.stripped
 1545712 hello.nodwarf
 1433784 hello.nosym
10463526 total
```

`hello.default` 是默认构建，调试节按上面的规则压缩，文件为 2208759 字节。`hello.nocompress` 关闭压缩，同一份调试信息以原文存放，文件为 3732575 字节，比默认构建大 1523816 字节。`hello.stripped` 从默认构建中删掉调试节，剩下 1542696 字节。

`readelf --debug-dump=info hello.default` 给出的编译单元版本是 4，`DW_AT_producer` 为 `Go cmd/compile go1.24.13`。这是 Go 1.24 默认的 DWARF v4。`file` 对五份产物的报告如下。

```
hello.default:    ELF 64-bit LSB executable, x86-64, version 1 (SYSV), statically linked, BuildID[sha1]=6a9577cc1945d0874b06bca6b40e37746b4044ac, with debug_info, not stripped
hello.nocompress: ELF 64-bit LSB executable, x86-64, version 1 (SYSV), statically linked, BuildID[sha1]=8db42ac5625b6d3b0e089b1f8aa0e3916a9e752c, with debug_info, not stripped
hello.stripped:   ELF 64-bit LSB executable, x86-64, version 1 (SYSV), statically linked, BuildID[sha1]=6a9577cc1945d0874b06bca6b40e37746b4044ac, not stripped
hello.nodwarf:    ELF 64-bit LSB executable, x86-64, version 1 (SYSV), statically linked, BuildID[sha1]=3bed50fb33ec688721e081ec9552d76d07814d0e, not stripped
hello.nosym:      ELF 64-bit LSB executable, x86-64, version 1 (SYSV), statically linked, BuildID[sha1]=086a6c173ee23efaad347647de0c477daac05c79, stripped
```

上面的 BuildID 对应该份源文件和 `go 1.24.0` 这一行。把函数体改成空格缩进，或把 `go` 行写成 `1.24`，BuildID 会变；默认构建的文件大小和各节 Size 不变。默认构建和未压缩构建带有 `with debug_info, not stripped`。剥离调试节或使用 `-w` 之后，输出里没有 `with debug_info`。符号表还在，所以仍是 `not stripped`。只有 `-s` 那一份报告 `stripped`。

`readelf -W -S` 里和调试节有关的行如下，其余节略去。默认构建中，除 `.debug_gdb_scripts` 外，Flags 都是 `C`。关闭压缩后，Flags 都为空；原先带 `C` 的节，Size 变为原文长度。`.debug_gdb_scripts` 的 Size 仍是 24。

```
$ readelf -W -S hello.default
  [13] .debug_abbrev     PROGBITS        0000000000000000 15e000 000157 00   C  0   0  1
  [14] .debug_line       PROGBITS        0000000000000000 15e157 0240f1 00   C  0   0  1
  [15] .debug_frame      PROGBITS        0000000000000000 182248 006f7f 00   C  0   0  1
  [16] .debug_gdb_scripts PROGBITS        0000000000000000 1891c7 000018 00      0   0  1
  [17] .debug_info       PROGBITS        0000000000000000 1891df 0478a0 00   C  0   0  1
  [18] .debug_loc        PROGBITS        0000000000000000 1d0a7f 021e8f 00   C  0   0  1
  [19] .debug_ranges     PROGBITS        0000000000000000 1f290e 00d49a 00   C  0   0  1
```

```
$ readelf -W -S hello.nocompress
  [13] .debug_abbrev     PROGBITS        0000000000000000 15e000 000264 00      0   0  1
  [14] .debug_line       PROGBITS        0000000000000000 15e264 03f874 00      0   0  1
  [15] .debug_frame      PROGBITS        0000000000000000 19dad8 0150bc 00      0   0  1
  [16] .debug_gdb_scripts PROGBITS        0000000000000000 1b2b94 000018 00      0   0  1
  [17] .debug_info       PROGBITS        0000000000000000 1b2bac 0aca69 00      0   0  1
  [18] .debug_loc        PROGBITS        0000000000000000 25f615 0c95e8 00      0   0  1
  [19] .debug_ranges     PROGBITS        0000000000000000 328bfd 04b210 00      0   0  1
```

`readelf -W -t hello.default` 对 `.debug_info` 打印：

```
  [17] .debug_info
       PROGBITS        0000000000000000 1891df 0478a0 00   0   0  1
       [0000000000000800]: COMPRESSED
       ZLIB, 00000000000aca69, 1
```

`0x800` 就是 `SHF_COMPRESSED`。`ZLIB, 00000000000aca69, 1` 依次是算法、解压后长度、未压缩数据的对齐。`0xaca69` 等于 707177，与关闭压缩时 `.debug_info` 的 Size 相同。默认构建里这一节的 Size 是 `0x478a0`，等于 293024，这是它在文件中的长度。

七个调试节的 Size 换算成十进制如下。第二列是关闭压缩时的原文长度，第三列是默认构建里该节在文件中的长度。

| 节 | 关闭压缩 | 默认构建 |
| --- | ---: | ---: |
| `.debug_abbrev` | 612 | 343 |
| `.debug_line` | 260212 | 147697 |
| `.debug_frame` | 86204 | 28543 |
| `.debug_gdb_scripts` | 24 | 24 |
| `.debug_info` | 707177 | 293024 |
| `.debug_loc` | 824808 | 138895 |
| `.debug_ranges` | 307728 | 54426 |
| 合计 | 2186765 | 662952 |

未压缩的调试节合计 2186765 字节。同一文件中 `.text` 为 `0x90b71`，即 592753 字节，`.rodata` 为 `0x4b172`，即 307570 字节，二者合计 900323 字节。调试节大于可执行代码和只读数据，也大于剥离调试节之后的整个文件（1542696 字节）。

剥离之后仍然有 1542696 字节，是因为这个程序静态链接了 Go 运行时，调试节以外的数据都还在。`.gopclntab` 的 Size 为 `0x74800`，即 477184 字节，存放运行时使用的 PC 与行号表。DWARF 在 `.debug_*` 里。`.gosymtab` 的 Size 为 0。ELF 符号表是 `.symtab` 与 `.strtab`，在默认构建里分别是 `0xd770` 和 `0xddb8`，即 55152 与 56760 字节，合计 111912 字节。`objcopy --strip-debug`、`-w` 和 `-s` 都不改动 `.gopclntab`，五份产物里这一节都是 477184 字节。另用一个只会 panic 的小程序，以同样的 `-w` 和 `-s` 构建，崩溃输出里仍然有函数名和行号，行号来自 `.gopclntab`。

### 默认生成调试信息

`go build` 默认生成 DWARF，构建产物可以直接做源码级调试。保留这些信息要占用存储，也要在制品库里把二进制、源码版本和调试信息对应起来。要减小体积，用 `go build -ldflags=-w` 显式关闭 DWARF 生成。上面的 `hello.nodwarf` 就是这样得到的，1545712 字节，其中已经没有 `.debug_*`，`.symtab` 和 `.strtab` 仍在。它和 `hello.stripped` 相差 3016 字节：一个是链接时就没有调试节，一个是事后从带调试节的文件里删除，节表和符号表的布局不同。

`-ldflags=-s` 去掉 ELF 符号表。Go 1.24.13 的 `cmd/link` 写明，未另行指定 `-w` 时，`-s` 隐含 `-w`，调试节也不会生成。`hello.nosym` 是 1433784 字节，比 `hello.nodwarf` 少 111928 字节：其中 111912 字节是 `.symtab` 与 `.strtab`，另外 16 字节是节名字符串表里 `.symtab` 和 `.strtab` 这两个名字。`go tool nm hello.nosym` 写到标准错误的两行是 `reading hello.nosym: no symbol section` 和 `reading hello.nosym: no symbols`。只去掉符号表、仍保留 DWARF 时，写成 `go build -ldflags='-s -w=0'`。
