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

### godbgv2 设计实现

链接器在写出文件时压缩调试节，调试器读取时就要完成相反的还原。在 ELF 上，压缩节的处理在读取层由 Go 标准库 `debug/elf` 的 `Section.Data()` 完成：它按压缩节格式解析头部并解压，调用方拿到的是解压后的 section 字节，可以像普通 `.debug_*` 节一样交给行号表、调用帧等解析器。godbgv2 读取调试节时走的也是这条路径。

godbgv2 在 `pkg/dwarf/section.go` 中提供了一组面向原始 section 字节的辅助函数，用来描述压缩数据如何还原到原始内容：

- `DecompressSHFCompressed(data)`：处理带 `SHF_COMPRESSED` 标志的压缩节；
- `DecompressZDebug(data)`：处理旧式的 `.zdebug_*` 节；
- `DecompressSection(data, compressed)`：按压缩标记选择处理方式。

#### SHF_COMPRESSED 压缩节

带 `SHF_COMPRESSED` 标志的节仍以 `.debug_*` 命名，数据由压缩头加 zlib 流组成。`DecompressSHFCompressed` 对应的就是这种格式；在 ELF 读取层，`debug/elf` 的 `Section.Data()` 已按压缩头完成解析和解压，上层直接拿到解压后的内容。

#### .zdebug_*：ZLIB 魔术加 64 位长度

Go 1.18 及更早版本的链接器用 `.zdebug_*` 节名表示压缩，节头不带 `SHF_COMPRESSED` 标志。这类节的数据以 4 字节 ASCII 魔术 `"ZLIB"` 开头，后面是 8 字节大端无符号整数（解压后的大小）和 zlib 流，头部共 12 字节。`DecompressZDebug` 的代码如下（tag `ch8.5.6`）：

```go
func DecompressZDebug(data []byte) ([]byte, error) {
	if len(data) < 16 || string(data[:4]) != "ZLIB" {
		return nil, fmt.Errorf("not a .zdebug section")
	}
	size := binary.BigEndian.Uint64(data[4:12])
	reader, err := zlib.NewReader(bytes.NewReader(data[12:]))
	if err != nil {
		return nil, err
	}
	defer reader.Close()
	out := make([]byte, size)
	if _, err := io.ReadFull(reader, out); err != nil {
		return nil, err
	}
	return out, nil
}
```

函数先检查长度和魔术，再从偏移 12 处开始用 zlib 解压；输出缓冲区按头部给出的解压后大小分配，用 `io.ReadFull` 读满后返回。

#### 统一入口

`DecompressSection` 根据调用方给出的压缩标记选择处理方式（tag `ch8.5.6`）：

```go
func DecompressSection(data []byte, compressed bool) ([]byte, error) {
	if !compressed {
		return data, nil
	}
	if len(data) >= 4 && string(data[:4]) == "ZLIB" {
		return DecompressZDebug(data)
	}
	return DecompressSHFCompressed(data)
}
```

未压缩的数据原样返回；需要解压时，根据数据开头是否为 `ZLIB` 魔术区分两种格式，分别交给 `DecompressZDebug` 或 `DecompressSHFCompressed`。这样，上层只需判断这段节数据要不要解压，格式细节都留在 `pkg/dwarf/section.go` 内部。

### 本节小结

本节先回顾了 DWARF 标准自身的编码优化——DIE 前序平铺、缩写表、`DW_FORM` 与 LEB128；这些手段从 v2 起就已具备，但调试信息仍然可观，于是又有了链接器 zlib 压缩与剥离/分离两种工程手段。压缩只改变存储形式，调试信息本身还在；剥离与分离则直接减小发布产物，代价是调试时要另行获取、关联调试信息或者重复构建。

对调试器来说，前者要求能识别压缩后的 section，后者要求能处理调试信息不在可执行文件中的情况。无论采用哪种方式，调试信息最终仍按类别存放在各自的 `.debug_*` section 中。下一节我们就来看 ELF 中这些 section 的划分、引用关系，以及查看它们的常用工具。
