## 减少DWARF数据量

### 标准层面的方法

本书前面已经写过 LEB128（含 ULEB128 与 SLEB128）、缩写表和行号表的操作码。属性形式不再展开。

与 DWARF v1 相比，从 v2 起，标准自身的编码已经明显减小了调试信息的体积。那些被替代的旧格式这里不再罗列。即便如此，编译器和链接器生成的调试信息往往仍然很大，常常大于可执行代码和数据本身。因此本节接着介绍另外两种减少数据量的措施：压缩减少数据量，以及剥离与分离存储。

### 压缩减少数据量

压缩由链接器在写出目标文件时完成。它把已经生成的 `.debug_*` section 用 zlib 压缩，再写回文件。DWARF 规范规定的是 section 里面的调试信息怎么编码，这一步是链接器对整个 section 再做的处理。

Go 1.24 在 ELF 上由链接器默认压缩，选项 `-compressdwarf` 的默认值是 true。不需要压缩时，使用 `go build -ldflags=-compressdwarf=false`。

压缩之后 section 名仍是 `.debug_*`。Go 从 1.19 起，在 ELF 上不再生成旧式的 `.zdebug_*` 调试 section，改用标准 gABI 压缩格式 `SHF_COMPRESSED`。

### 剥离与分离存储

`objcopy --strip-debug` 去掉全部调试 section。调试信息也可以与可执行文件分开存放。下面用同一个程序看不压缩、默认压缩，以及剥离全部调试 section 之后的文件大小。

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
$ GOAMD64=v1 go build -trimpath -buildvcs=false -ldflags=-compressdwarf=false -o hello.nocompress .
$ GOAMD64=v1 go build -trimpath -buildvcs=false -o hello.default .
$ objcopy --strip-debug hello.default hello.stripped
```

不压缩时 `hello.nocompress` 约为 3.56MB，默认压缩后 `hello.default` 约为 2.11MB，大约少了 41%。去掉全部调试 section 后 `hello.stripped` 约为 1.47MB，比默认压缩再少约 30%。这个程序源代码很少，绝对大小只差一两兆，要看的是减少的百分比。源代码越多，剥离 DWARF 数据前文件可能达到几百兆，剥离后可能只有几十兆。
