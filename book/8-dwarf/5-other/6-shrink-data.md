## 减少DWARF数据量

### 编码减少数据量

本书前面已经介绍了变长整数 LEB128，其中包括无符号的 ULEB128 和有符号的 SLEB128。DWARF 另外还规定了若干编码方法：用缩写表记录 DIE 的 tag 和属性列表，用属性形式说明属性值在调试信息中的存放方式，用操作码驱动行号表的状态机。缩写表和行号表的操作码已经在前面写过，属性形式不再展开。

与 DWARF v1 相比，从 v2 起，标准自身的编码已经明显减小了调试信息的体积。那些被替代的旧格式这里不再罗列。即便如此，编译器和链接器生成的调试信息往往仍然很大，常常大于可执行代码和数据本身。因此本节接着写两件事：在目标文件里压缩调试节，以及把调试信息去掉之后，文件还剩多大。

### 在目标文件里压缩调试节

压缩由链接器在写出目标文件时完成。它把已经生成的 `.debug_*` 节用 zlib 压过，再写回文件。DWARF 规范规定的是节里面的调试信息怎么编码，这一步是链接器对整节再做的处理。

Go 1.24 在 ELF 上由链接器默认压缩，选项 `-compressdwarf` 的默认值是 true。不需要压缩时，使用 `go build -ldflags=-compressdwarf=false`。纯 Go 程序在 `CGO_ENABLED=0`、默认 `-buildmode=exe` 下走内部链接，由 Go 链接器自己压缩，并且只替换压完更小的节。外部链接时，Go 在系统链接器支持的情况下传入 `--compress-debug-sections=zlib`，由那个链接器压缩。

压缩之后节名仍是 `.debug_*`。`readelf -S` 的 Flags 为 `C` 表示这一节已经压缩，7.2 节已经见过这个标志。关闭压缩后，节名不变，Flags 为空，节里是 DWARF 原文。Go 1.24.13 的 ELF 产物不使用 `.zdebug_*` 这种旧节名。下面用同一个程序看不压缩、默认压缩，以及剥离全部调试节之后的文件大小。

### 同一个程序的体积

源文件如下，用 go1.24.13 在 linux/amd64 上构建。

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
$ CGO_ENABLED=0 GOAMD64=v1 go build -trimpath -buildvcs=false -ldflags=-compressdwarf=false -o hello.nocompress .
$ CGO_ENABLED=0 GOAMD64=v1 go build -trimpath -buildvcs=false -o hello.default .
$ objcopy --strip-debug hello.default hello.stripped
$ wc -c hello.nocompress hello.default hello.stripped
 3732575 hello.nocompress
 2208759 hello.default
 1542696 hello.stripped
```

不压缩时文件为 3732575 字节，默认压缩后为 2208759 字节，去掉全部调试节后为 1542696 字节。
