## 减少DWARF数据量

### 标准层面的方法

从 DWARF v2 起，标准自身的编码已经明显减小了调试信息的体积。这里的措施既包括相对于 DWARF v1 的改进，也包括本书前面介绍过的一些方法。比如 DIE 按前序遍历平铺存储，父 DIE 后面紧跟它的所有孩子 DIE，表示兄弟、孩子关系便不再需要额外的指针；缩写表则让每个 DIE 只保留一个缩写码，避免重复存储 tag 和属性名。属性值的编码形式（DW_FORM）也按取值特点做了区分，小常量直接内联，字符串、位置等也可以按偏移量引用其他 section。前一节还介绍了一种针对广泛使用的整数值的变长编码 LEB128（含 ULEB128 与 SLEB128）。
可是即便如此，在压缩之前，编译器和链接器生成的调试信息往往仍然很大，常常超过可执行文件中的代码和数据部分。因此本节接着介绍另外两种减少数据量的措施：用压缩算法压缩调试数据，以及剥离调试信息 section、把调试信息与可执行文件分开存放。

### 压缩减少数据量

压缩由链接器在写出最终文件时完成。它把已经生成的 `.debug_*` section 用 zlib 压缩，再写入输出文件。DWARF 规范规定的是 section 里面的调试信息怎么编码，这一步是链接器对整个 section 再做的处理。

从 Go 1.11 起，链接器在 ELF 上默认压缩 DWARF，选项 `-compressdwarf` 的默认值就是 true。不需要压缩时，使用 `go build -ldflags=-compressdwarf=false`。

Go 从 1.19 起，在 ELF 上不再生成旧式的 `.zdebug_*` 调试 section，改用 gABI 的 `SHF_COMPRESSED` 标记；压缩之后 section 名仍是 `.debug_*`。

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

不压缩时 `hello.nocompress` 约为 3.56MB，默认压缩后 `hello.default` 约为 2.11MB，大约少了 41%。去掉全部调试 section 后 `hello.stripped` 约为 1.47MB，比默认压缩再少约 30%。需要说明的是，这个示例程序源代码很少，所以最终绝对大小只差一两兆，真正值得重视的是减少的百分比。

一个真实的、包含一定业务逻辑的线上服务，源代码越多，最终生成的 DWARF 调试信息数据量也越大，剥离前文件可能达到几百兆，剥离后可能只有几十兆。因此发布构建通常保持默认的 `-ldflags=-compressdwarf=true`，不必显式关闭压缩。

如果还要进一步减小体积，就只能剥离调试信息、把它与可执行文件分开存放。但这样一来，调试时整个调试成本也就更高了。过去确实有些更加激进的声音，就是希望go官方工具链不要默认生成DWARF调试信息，但是这种声音并没有得到官方支持。从调试便利性角度来讲，剥离调试信息确实会增加调试成本，比如是否需要基于源代码重新构建包含调试信息的版本才能调试，还是说需要考虑调试信息如何分离存储、与代码版本做关联、调试时再通过合适渠道分发？anyway，这确实增加了一定的成本。和当前存储成本比起来，大家可能更倾向于调试时的便利性，而不是减少的一点文件体积。

### 本节小结

本节先回顾了 DWARF 标准自身的编码优化——DIE 前序平铺、缩写表、`DW_FORM` 与 LEB128；这些手段从 v2 起就已具备，但调试信息仍然可观，于是又有了链接器 zlib 压缩与剥离/分离两种工程手段。压缩只改变存储形式，调试信息本身还在；剥离与分离则直接减小发布产物，代价是调试时要另行获取、关联调试信息或者重复构建。

对调试器来说，前者要求能识别压缩后的 section，后者要求能处理调试信息不在可执行文件中的情况。无论采用哪种方式，调试信息最终仍按类别存放在各自的 `.debug_*` section 中。下一节我们就来看 ELF 中这些 section 的划分、引用关系，以及查看它们的常用工具。
