## 减少DWARF数据量

### 标准层面的方法

从 DWARF v2 起，标准自身的编码已经明显减小了调试信息的体积。这里的措施既包括相对于 DWARF v1 的改进，也包括本书前面介绍过的一些方法。比如 DIE 按前序遍历平铺存储，父 DIE 后面紧跟它的所有孩子 DIE，表示兄弟、孩子关系便不再需要额外的指针；缩写表则让每个 DIE 只保留一个缩写码，避免重复存储 tag 和属性名。属性值的编码形式（DW_FORM）也按取值特点做了区分，小常量直接内联，字符串、位置等也可以按偏移量引用其他 section。前一节还介绍了一种针对广泛使用的整数值的变长编码 LEB128（含 ULEB128 与 SLEB128）。
可是即便如此，在压缩之前，编译器和链接器生成的调试信息往往仍然很大，常常超过可执行文件中的代码和数据部分。因此本节接着介绍另外两种减少数据量的措施：用压缩算法压缩调试数据，以及剥离调试信息 section、把调试信息与可执行文件分开存放。

### 压缩减少数据量

压缩由链接器在写出最终文件时完成。它把已经生成的 `.debug_*` section 用 zlib 压缩，再写入输出文件。DWARF 规范规定的是 section 里面的调试信息怎么编码，这一步是链接器对整个 section 再做的处理。

从 Go 1.11 起，链接器在 ELF 上默认压缩 DWARF，选项 `-compressdwarf` 的默认值就是 true。不需要压缩时，使用 `go build -ldflags=-compressdwarf=false`。

Go 从 1.19 起，在 ELF 上不再生成旧式的 `.zdebug_*` 调试 section，改用 gABI 的 `SHF_COMPRESSED` 标记；压缩之后 section 名仍是 `.debug_*`。

### godbgv2 实现：识别并解压压缩的调试节

链接器在写出可执行文件时压缩调试节，调试器在读取时就要做相反的操作。godbgv2 把压缩节的解压代码放在 `pkg/dwarf/section.go`，提供 `DecompressSHFCompressed`、`DecompressZDebug` 和 `DecompressSection` 三个函数，对应 tag `ch8.5.6`。下面分别看两种格式和统一入口。

#### SHF_COMPRESSED：Chdr 加 zlib 流

Go 1.19 起，ELF 上的 `.debug_*` 用节头标志 `SHF_COMPRESSED` 表示压缩，节名不再改成 `.zdebug_*`。节数据以压缩头 Chdr 开头，后面是 zlib 流。godbgv2 中 `pkg/dwarf/section.go:89-126`（tag `ch8.5.6`）的实现如下：

```go
// DecompressSHFCompressed 解压 SHF_COMPRESSED 标记的节（ch8.5.6）。
//
// 依据 DWARF v4 §7.27：压缩后的节数据以 Chdr 结构开头——
// compression_type(u32，1=zlib) + uncompressed_size(u32，或 u64——
// 若第一个 4 字节为 0xffffffff 则为 64 位大小) + zlib 数据。
func DecompressSHFCompressed(data []byte) ([]byte, error) {
	if len(data) < 8 {
		return nil, fmt.Errorf("compressed section too short")
	}
	compType := binary.LittleEndian.Uint32(data)
	if compType != 1 {
		return nil, fmt.Errorf("unsupported compression type %d", compType)
	}

	pos := 4
	size := uint64(binary.LittleEndian.Uint32(data[4:]))
	pos += 4
	if size == 0xffffffff {
		// 64 位大小
		if len(data) < 16 {
			return nil, fmt.Errorf("compressed section too short")
		}
		size = binary.LittleEndian.Uint64(data[8:])
		pos += 8
	}

	reader, err := zlib.NewReader(bytes.NewReader(data[pos:]))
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

这段代码的处理步骤如下：

1. 数据长度不足 8 字节直接报错；前 4 字节按小端读为 `compression_type`，只接受 1，其他值返回 `unsupported compression type`。ELF 中 1 是 `ELFCOMPRESS_ZLIB`。
2. 从偏移 4 取 4 字节，作为解压后的大小 `uncompressed_size`。如果该值等于 `0xffffffff`，代码把它当作“大小字段扩展到 8 字节”的标记，改用 `data[8:]` 的 `uint64`，同时把 zlib 流起点从偏移 8 后移到 12。
3. 用 `zlib.NewReader` 解压从 `pos` 开始的剩余数据，按头部给出的大小分配 `out`，再用 `io.ReadFull` 读满。返回的 `out` 就是未压缩的 section 内容，可以交给后面的行号表、调用帧等解析器。

代码注释把 Chdr 描述为 `compression_type` 加 `uncompressed_size`，但 ELF gABI 定义的 Chdr 还有对齐字段，64 位 ELF 还多一个保留字段：

```text
Elf32_Chdr: ch_type(4) + ch_size(4) + ch_addralign(4)                        // 12 字节
Elf64_Chdr: ch_type(4) + ch_reserved(4) + ch_size(8) + ch_addralign(8)       // 24 字节
```

`ch_addralign` 是解压后数据的对齐要求。以 tag `ch8.5.6` 的 go.mod 固定的 go1.24.13 为例，默认压缩构建出的 ELF64 `.debug_line` 节，`readelf -x .debug_line` 开头两行是：

```text
0x00000000 01000000 00000000 75460400 00000000 ........uF......
0x00000010 01000000 00000000 7801ecfd 0b7854d5 ........x....xT.
```

前 24 字节依次是 `ch_type=1`、`ch_reserved=0`、`ch_size=0x44675`、`ch_addralign=1`，zlib 流从偏移 24 处的 `78 01` 开始。对比 `DecompressSHFCompressed` 的读法可以看到，它只读了偏移 0 的类型和偏移 4 的 4 字节大小，既没有跳过 64 位 Chdr 的 `ch_reserved`，也没有跳过 `ch_addralign`；测试里更是按 8 字节头构造输入。因此，这段实现不能直接解压真实 ELF 的 `SHF_COMPRESSED` 节：ELF64 下偏移 4 的 `ch_reserved` 会被当成大小 0，ELF32 下则会把 `ch_addralign` 当成 zlib 流的开头。用上面的 `.debug_line` 原始字节调用 `DecompressSHFCompressed` 或 `DecompressSection(data, true)`，实际得到的是 `zlib: invalid header`。如果要在调试器里读取真实 ELF，Go 标准库 `debug/elf` 已经按 ELF32/ELF64 完整解析 Chdr，`Section.Data()` 返回的就是解压后的数据。

> 说明：上面这段是当前 tag `ch8.5.6` 的真实实现与实测结果，不是规范描述。就代码本身而言，它更适合作为“Chdr 之后是 zlib 流”的简化示例；其头部解析与 ELF gABI 的差异需要在后续实现中修正。

#### .zdebug_*：ZLIB 魔术加 64 位长度

老版本链接器（Go 1.18 及更早）用 `.zdebug_*` 节名表示压缩，节头没有 `SHF_COMPRESSED`。数据格式为 4 字节 ASCII 魔术 `"ZLIB"`、8 字节大端无符号整数（解压后大小）、再跟 zlib 流，共 12 字节头。`pkg/dwarf/section.go:128-148`（tag `ch8.5.6`）的实现如下：

```go
// DecompressZDebug 解压 .zdebug_* 节（zlib-gnu 风格，ch8.5.6）。
//
// 格式：8 字节 "ZLIB" 魔术 + 8 字节解压后大小 + zlib 数据。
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

函数要求长度至少 16 字节且前 4 字节为 `"ZLIB"`，接着从 `data[4:12]` 按大端读 8 字节大小，从 `data[12:]` 开始解压。源码注释写的是“8 字节 "ZLIB" 魔术”，但从判断和测试看，魔术实际是 4 字节，8 字节是长度字段；读源码时以代码为准。这个分支只处理 zlib-gnu 风格，算法固定为 zlib。

#### 统一入口与当前调用情况

`DecompressSection` 是统一入口（`pkg/dwarf/section.go:150-160`，tag `ch8.5.6`）：

```go
// DecompressSection 按节标志解压 DWARF 节数据（ch8.5.6）：
// compressed=true 表示节头带 SHF_COMPRESSED 标志。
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

`compressed=false` 时它把输入原样返回，不做复制也不校验；`compressed=true` 时先看前 4 字节是否为 `"ZLIB"`，是就调用 `DecompressZDebug`，否则调用 `DecompressSHFCompressed`。这个分发只看数据开头，不看节名，也不读 ELF 节头。`compressed` 由调用方给出：如果照函数注释，直接传 `sec.Flags&elf.SHF_COMPRESSED != 0`，那么 `.zdebug_*` 节（没有该标志）会被当成未压缩原样返回；想处理它们，调用方得根据节名前缀等额外信息传 `true`。另外，代码只接受压缩类型 1（zlib），遇到 zstd（`ELFCOMPRESS_ZSTD=2`）等其他类型会报 `unsupported compression type`；而 go1.24.13 的 `debug/elf` 已经同时支持 zlib 和 zstd。

从调用关系看，这三个函数在 tag `ch8.5.6` 中只被 `section_compress_test.go` 直接调用。示例 `examples/linker-dwarf/main.go:52` 只是用 `sec.Flags&elf.SHF_COMPRESSED != 0` 判断标志并打印，该文件第 69 行还写着“第8.5.6节将自研解析……”，没有调用解压函数。实际读取调试节的测试路径（`pkg/dwarf/line_test.go:27`、`pkg/dwarf/frame_test.go:25`，tag `ch8.5.6`）用的仍是 `debug/elf` 的 `Section.Data()`，且 fixtures 以 `-compressdwarf=false` 构建。Go 1.24.13 的 `debug/elf` 在 `Section.Open()` 中会识别 `SHF_COMPRESSED` 和 `.zdebug` 前缀并解压，`Section.Data()` 得到的已经是解压后的字节。也就是说，godbgv2 这几个函数目前还是按格式自研的教学实现，尚未接入主读取链路；若把已经由 `Section.Data()` 解压过的数据再次送进 `DecompressSection`，就会重复解压而失败。

测试位于 `pkg/dwarf/section_compress_test.go`。`TestDecompressSHFCompressed`（`section_compress_test.go:10-29`，tag `ch8.5.6`）如下：

```go
// TestDecompressSHFCompressed 验证 SHF_COMPRESSED（Chdr+zlib）解压
// 往返一致（ch8.5.6）。
func TestDecompressSHFCompressed(t *testing.T) {
	orig := []byte("DWARF debugging information for compression test, 压缩测试数据")
	compressed := zlibCompress(t, orig)

	// 32 位大小的 Chdr 头
	buf := []byte{}
	buf = binary.LittleEndian.AppendUint32(buf, 1) // zlib
	buf = binary.LittleEndian.AppendUint32(buf, uint32(len(orig)))
	buf = append(buf, compressed...)

	got, err := DecompressSHFCompressed(buf)
	if err != nil {
		t.Fatalf("DecompressSHFCompressed error: %v", err)
	}
	if !bytes.Equal(got, orig) {
		t.Fatalf("roundtrip mismatch: got %q", got)
	}
}
```

它先压缩一段字符串，再按 `type=1`、`uint32(len(orig))`、zlib 数据的顺序手工拼出一个 8 字节头，最后验证解压结果与原文相等。测试注释把它叫作“32 位大小的 Chdr 头”，但实际只写了 `ch_type` 和 `ch_size` 两个 4 字节字段，没有 `ch_addralign`。`TestDecompressZDebug`（`section_compress_test.go:31-47`）按 `"ZLIB"` + 大端 8 字节长度 + zlib 数据构造输入；`TestDecompressThenParseLine`（`section_compress_test.go:49-76`）分别用 `compressed=true` 和 `false` 调用 `DecompressSection`，检查解压结果以及未压缩数据的透传。它们都是往返测试，头部的字节由测试自己按当前实现的约定拼出，没有从真实 ELF 或 `.zdebug_*` 文件读取，也没有覆盖 64 位大小分支和错误分支。因此这些测试通过，只能说明压缩再解压的往返成立，不能说明 `DecompressSHFCompressed` 兼容真实 ELF 的 Chdr。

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
