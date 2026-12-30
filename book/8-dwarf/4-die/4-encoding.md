## DIE数据编码

DWARF中的所有调试信息条目（DIE, Debugging Information Entry），它们可以用来描述程序中的数据、类型、代码，在之前内容中我们已经见识过了描述不同类型程序构造的DIE Tags、Attributes。DIE之间还存在两种可能的链接或者引用关系：1）Children关系：表示DIE与其子DIE之间的父子关系；2）Siblings关系：表示同级DIE之间的兄弟关系。这种结构使得DWARF能够完整地描述程序的调试信息，如果要不加优化完整地存储这样的结构，也会面临数据冗余和存储空间问题。

所以本节我们来看看DIE数据的编码和存储方式。这里的“编码”有两层：一层是DIE树如何在`.debug_info`里排布，另一层是DIE的缩写码、tag、属性名和属性值怎样落到字节上。前者靠前序扁平化和缩写表，后者会用到LEB128这样的变长整数编码。8.5.5还会从DWARF通用编码的角度完整推导LEB128；本节则把这条编码规则和godbgv2的代码对应起来，不重复推导。

### 数据压缩的必要性

DWARF调试信息通常包含大量重复和冗余数据，例如：

- 相同类型的变量可能有相同的属性列表
- 相似的函数可能有相似的结构信息
- 大量的类型信息可能被多次引用

为了减少存储空间占用，DWARF提供了几种数据压缩的措施。

### 措施1：树前序遍历扁平化

**原理**：

- 采用前序遍历的方式访问DIE树
- 按照访问顺序将DIE依次存储
- 不再显式存储DIE之间的链接关系

**实现方式**：

- 按前序把DIE一次写出，父DIE之后紧跟第一个子DIE，兄弟DIE在存储上依次相邻；
- 用缩写表里的`has_children`标志和0终止符恢复DIE之间的父子、兄弟关系；
- `DW_AT_sibling`：可选属性，指向当前DIE的下一个兄弟DIE，消费者可以借此跳过当前DIE的整棵子树；
- `DW_AT_type`：指向类型DIE的引用，用于表达类型关系，不是树结构本身。

**优势**：

- 消除了显式的链接指针
- 简化了数据存储结构
- 便于顺序访问和解析

落到`.debug_info`的字节流，一条DIE大致由三部分组成（DWARF v4 §7.5.2）：

1. 缩写码，使用ULEB128编码；读到0表示这是一条null entry，用来结束子节点列表；
2. 属性值列表，按缩写表声明的属性顺序排列，每个值按其`DW_FORM_*`形式解码；
3. 如果缩写表的`has_children`为真，后面紧跟子DIE列表，并以一条null entry结束。

也就是说，树的形状是从线性字节流里的`has_children`标志、每个属性值的长度和null entry推导出来的，不需要为每个节点保存一组子节点指针。

### 措施2：缩写表机制(Abbreviation Table)

**原理**：

- 将DIE的tag值和attributes类型存储在缩写表中
- DIE中只存储缩写表的索引和属性值
- 通过复用相同的tag和属性列表来减少存储空间

**缩写表结构**：

每个缩写的声明包含：

- 缩写码：DIE在`.debug_info`里引用它的编号（ULEB128编码）
- tag值：DIE的类型（ULEB128编码）
- has_children标志：指示该DIE是否有子DIE
- 属性列表：包含属性类型和值类型；每项由属性名`DW_AT_*`（ULEB128编码）和属性形式`DW_FORM_*`（ULEB128编码）组成

一份缩写表以缩写码为0的表项结束，每个属性列表以属性名为0、形式为0的表项结束。每个编译单元头部通过`debug_abbrev_offset`指向自己的缩写表，多个编译单元可以共用同一份表。

**示例**：
假设有多个变量DIE，它们具有相同的tag(DW_TAG_variable)和属性列表(DW_AT_name, DW_AT_type)，但属性值不同：

- 在缩写表中存储一次tag和属性列表
- 每个DIE只存储缩写表索引和具体的属性值
- 大大减少了重复数据的存储

**图 9 缩写表示例**：

![img](assets/clip_image011.png)

缩写表解决的是“tag和属性名重复”的问题，属性值本身还要按各自的`DW_FORM_*`形式编码。例如`DW_FORM_udata`把常量存成ULEB128，`DW_FORM_sdata`存成SLEB128，`DW_AT_name`使用`DW_FORM_strp`时存的是字符串表偏移，`DW_AT_type`使用`DW_FORM_ref4`时存的是当前编译单元内的偏移。因此解析一条DIE的字节时不能根据属性名猜宽度：要先读开头的缩写码（ULEB128），查缩写表，再按表里声明的form逐个解码属性值。

### 措施3：跨编译单元引用

DIE的属性可以引用其他DIE。同一编译单元内的引用通常使用相对该编译单元起始位置的偏移；需要指向其他编译单元时，使用`DW_FORM_ref_addr`，它的值是相对`.debug_info`节开头的偏移，因而可以指向任意编译单元中的DIE。

跨编译单元引用并不是DWARF v3才引入的：`DW_FORM_ref_addr`在DWARF v2中已经存在，v2按目标地址宽度处理它的大小，v3起明确按offset的宽度处理。DWARF v4还允许把类型DIE放进`.debug_types`、用签名引用共享类型信息，DWARF v5废弃了`.debug_types`，又把类型移回`.debug_info`。

这种机制让多个编译单元可以共享一部分调试信息，从而减少重复；是否采用、在哪些属性上采用，由编译器和链接器决定。和树内的父子、兄弟关系不同，这类引用表达的是DIE之间的语义关系（例如“这个变量的类型是哪个DIE”），把它们也算进去以后，DIE之间的关系是一个有向图，甚至可能成环，例如结构体通过指针类型引用回自身。

### godbgv2 实现：ULEB128/SLEB128

在tag `ch8.4.4`（提交`9464cd1`）中，godbgv2只改动了三个文件：新增`pkg/dwarf/leb128.go`和`pkg/dwarf/leb128_test.go`，并从`pkg/dwarf/op.go`删除了原先定义在其中的`readULEB`/`readSLEB`。这次提交没有改DIE读取器，也没有改缩写表解析。

在这个tag里，`pkg/dwarf/reader.go:9-17`的`Reader`包装的是标准库`debug/dwarf.Data`，注释写明“底层复用标准库的 DIE 流与属性原始值解码；语义建模（类型、变量、函数）为自研实现”。因此这里的自研范围要分清楚：

1. `.debug_abbrev`的解析、缩写表的展开、`.debug_info`中DIE的遍历和属性原始值解码，由标准库`debug/dwarf`完成，不是godbgv2自研；
2. `pkg/dwarf/leb128.go`自研的是ULEB128/SLEB128的读写原语；
3. 这些原语在`pkg/dwarf/op.go`中被位置表达式求值用来读取操作数；`AppendULEB128`/`AppendSLEB128`在该tag的仓库里只有测试调用，还没有被其他非测试代码使用。

所以严格地说，本节讲的是DIE字节流中所用的变长整数编码的自研实现，以及它如何被位置表达式求值使用，而不是一套自研的DIE或缩写表读取器。两层的分工是：标准库读出DIE属性原始值（例如`DW_AT_location`用exprloc形式时对应的表达式字节），`op.go`再对这段字节求值；表达式内部`DW_OP_constu`的操作数是ULEB128，`DW_OP_consts`的操作数是SLEB128，这些操作数的读取才由这里的函数负责。到该tag为止，`OpContext.Eval`的调用者还只有包内测试`pkg/dwarf/op_test.go`和`pkg/dwarf/loclist_test.go`，符号层尚未接入。

`leb128.go`顶部的注释说明编码依据DWARF v4 §7.6，并列出了标准附录中的例子（`pkg/dwarf/leb128.go:5-18`，tag `ch8.4.4`）：

```text
2            → 0x02
127          → 0x7f
128          → 0x80 0x01
129          → 0x81 0x01
624485       → 0xe5 0x8e 0x26
-2 (SLEB)    → 0x7e
-624485      → 0x9b 0xf1 0x59
```

这些值会在后面的编码、解码测试中全部出现。8.5.5已经从编码规则的角度讲清了“7位一组、最高位做延续位、最后一位的0x40做符号位”的原理，这里不再重复，只看代码怎样实现这些规则，以及实现和测试覆盖到了哪些边界。

#### 读取：readULEB/readSLEB

`readULEB`（`pkg/dwarf/leb128.go:20-37`，tag `ch8.4.4`）：

```go
// readULEB 从字节流读取无符号 LEB128（见 op.go 使用处）
func readULEB(data *[]byte) (uint64, error) {
	buf := *data
	var v uint64
	var shift uint
	for i := 0; ; i++ {
		if i >= len(buf) {
			return 0, fmt.Errorf("unexpected end of ULEB128")
		}
		b := buf[i]
		v |= uint64(b&0x7f) << shift
		if b&0x80 == 0 {
			*data = buf[i+1:]
			return v, nil
		}
		shift += 7
	}
}
```

关键有两点。第一，`v |= uint64(b&0x7f) << shift`把当前字节的低7位放到结果的正确位置，`shift`每轮加7。第二，`b&0x80`是延续位；读到延续位为0的字节就结束，并把`*data`前移到终结字节之后。参数用`*[]byte`而不是`[]byte`，就是为了让调用者可以把表达式字节流当成游标，连续读取多个操作数。

边界行为如下：

- 字节流为空，或者最后一个字节设置了延续位、后面却已经没有字节，返回`unexpected end of ULEB128`；
- 报错路径不会更新`*data`，因为`*data = buf[i+1:]`只在成功路径执行，调用者可以保留原游标；
- 实现没有检查编码长度。64位整数的规范编码最多10字节，但这里没有判断`shift`是否已经达到64，也没有拒绝“本来一个字节就够、却放了多个延续字节”的非最短编码。按Go的移位规则，`shift >= 64`的贡献为0，所以多余的组会被忽略，只要最终遇到延续位为0的字节，函数仍可能成功返回。

对编译器产出的规范DWARF数据，这种实现足够；如果把它当作解析不可信输入的通用解码器，就需要补上长度、溢出和最短编码的检查。

`readSLEB`（`pkg/dwarf/leb128.go:39-59`，tag `ch8.4.4`）：

```go
// readSLEB 从字节流读取有符号 LEB128
func readSLEB(data *[]byte) (int64, error) {
	buf := *data
	var v int64
	var shift uint
	for i := 0; ; i++ {
		if i >= len(buf) {
			return 0, fmt.Errorf("unexpected end of SLEB128")
		}
		b := buf[i]
		v |= int64(b&0x7f) << shift
		shift += 7
		if b&0x80 == 0 {
			if b&0x40 != 0 {
				v |= ^0 << shift
			}
			*data = buf[i+1:]
			return v, nil
		}
	}
}
```

有符号版本在读到终结字节后多了一步符号扩展：如果终结字节的第6位（`0x40`）为1，说明这个7位组的最高位已经是符号位，此时`v`已经有`shift`位数据，把`^0 << shift`（高位的全1）或进去，负数就被还原出来。例如单字节`0x7e`读出的低7位是126，`shift`为7，`0x40`被置位，符号扩展后得到`...1111_1110`，即-2。注意`shift += 7`是在判断终结之前执行的，所以符号扩展正好从下一组的最高位开始，不会覆盖刚读入的7位。

`readSLEB`和`readULEB`的边界相同：输入不足时报`unexpected end of SLEB128`，成功才推进`*data`，同样没有显式检查编码长度、溢出和非最短编码。

#### 写入：AppendULEB128/AppendSLEB128

`AppendULEB128`（`pkg/dwarf/leb128.go:61-74`，tag `ch8.4.4`）：

```go
// AppendULEB128 将无符号整数编码为 ULEB128 追加到 buf
func AppendULEB128(buf []byte, v uint64) []byte {
	for {
		b := byte(v & 0x7f)
		v >>= 7
		if v != 0 {
			b |= 0x80
		}
		buf = append(buf, b)
		if v == 0 {
			return buf
		}
	}
}
```

`AppendSLEB128`（`pkg/dwarf/leb128.go:76-88`，tag `ch8.4.4`）：

```go
// AppendSLEB128 将有符号整数编码为 SLEB128 追加到 buf
func AppendSLEB128(buf []byte, v int64) []byte {
	for {
		b := byte(v & 0x7f)
		v >>= 7
		signBit := b & 0x40
		if (v == 0 && signBit == 0) || (v == -1 && signBit != 0) {
			buf = append(buf, b)
			return buf
		}
		buf = append(buf, b|0x80)
	}
}
```

这两个函数把编码结果追加到调用者传入的`buf`末尾，并返回新的切片，所以调用者要接收返回值；它们没有`error`返回值，因为对固定宽度的`uint64`/`int64`编码总能完成，且循环最多迭代10次。

`AppendULEB128`的终止条件是右移后`v == 0`：每轮先取低7位，只有高位还有数据时才置延续位，因此生成的总是最短编码。0编码成单字节`0x00`，`^uint64(0)`（64位全1）编码成9个`0xff`再加1个`0x01`，共10字节；读函数能按移位把它读回。

`AppendSLEB128`的终止条件多了一个符号判断：最后一组的`0x40`位必须和剩余`v`的符号一致，也就是`(v == 0 && signBit == 0) || (v == -1 && signBit != 0)`，否则还要再补一组。这里`v >>= 7`对`int64`做的是算术右移，所以负数右移后仍然是负数（例如`-1 >> 7`仍为-1）。这组条件解释了LEB128中最容易读错的几个值：

- 63编码为单字节`0x3f`，-64编码为单字节`0x40`；
- 64编码为`0xc0 0x00`，因为如果只写`0x40`，读函数会按负数理解成-64，必须再补一个符号扩展组`0x00`；
- -65编码为`0xbf 0x7f`，同理必须再补一个全1的符号扩展组。

正因如此，63、-64、64、-65这几个看起来不起眼的值，恰好是SLEB128编码和符号扩展的分界点，测试里专门包含了它们。

#### 测试用例覆盖了什么

`pkg/dwarf/leb128_test.go`在同一tag中新增，共有四个测试函数。

`TestReadULEB128`（`pkg/dwarf/leb128_test.go:8-34`，tag `ch8.4.4`）的用例表（只摘录用例声明，省略函数外壳）：

```go
cases := []struct {
	bytes []byte
	want  uint64
}{
	{[]byte{0x00}, 0},
	{[]byte{0x02}, 2},
	{[]byte{0x7f}, 127},
	{[]byte{0x80, 0x01}, 128},
	{[]byte{0x81, 0x01}, 129},
	{[]byte{0xe5, 0x8e, 0x26}, 624485},
}
```

这个测试除了比较解码值，还在第30-32行检查`len(data) != 0`，即要求函数恰好消费完整段字节，不把后面的字节一起吞掉。这一点对表达式的连续读取很重要。

`TestReadSLEB128`（`pkg/dwarf/leb128_test.go:36-62`，tag `ch8.4.4`）的用例表（同样只摘录用例声明）：

```go
cases := []struct {
	bytes []byte
	want  int64
}{
	{[]byte{0x00}, 0},
	{[]byte{0x01}, 1},
	{[]byte{0x7f}, -1},
	{[]byte{0x7e}, -2},
	{[]byte{0x3f}, 63},
	{[]byte{0x40}, -64},
	{[]byte{0xc0, 0x00}, 64},
	{[]byte{0xbf, 0x7f}, -65},
	{[]byte{0x9b, 0xf1, 0x59}, -624485},
}
```

这组用例覆盖了符号位判断（`0x3f`/`0x40`）、为保持符号正确而补出的扩展组（`0xc0 0x00`、`0xbf 0x7f`），以及跨三个字节的负数（`0x9b 0xf1 0x59`）。和`TestReadULEB128`不同，`TestReadSLEB128`只比较了解码值，没有检查剩余字节是否为空。

`TestLEB128Roundtrip`（`pkg/dwarf/leb128_test.go:64-85`）把编码和解码接起来做往返验证：

- 无符号集合（第66行）：`0, 1, 127, 128, 129, 255, 624485, 1<<32, ^uint64(0)`，其中`^uint64(0)`覆盖了10字节最大值；
- 有符号集合（第76行）：`0, 1, -1, -2, 63, -64, 64, -65, 624485, -624485, 1<<31, -1<<31`。

`TestAppendLEB128Boundary`（`pkg/dwarf/leb128_test.go:87-95`）把编码结果逐字节与标准示例比较：

- `AppendULEB128(nil, 624485)`应得到`0xe5 0x8e 0x26`；
- `AppendSLEB128(nil, -624485)`应得到`0x9b 0xf1 0x59`。

把四个测试合起来看，测试锁住的是：标准示例的解码、符号扩展的分界值、编码解码往返一致（含`uint64`最大值和`int64`的±2^31），以及两组长编码的精确字节输出。没有覆盖的是：截断输入的错误路径、非最短或超长的编码、`int64`的最小值和最大值。读函数只把“字节流不够”当作错误，对溢出和编码规范性不做检查，这一点从实现和测试里都能看出来。

#### 调用点：位置表达式中的操作数

`op.go`里用这些原语读取位置表达式的操作数。以`DW_OP_constu`和`DW_OP_consts`为例（`pkg/dwarf/op.go:146-158`，tag `ch8.4.4`）：

```go
		case op == 0x10: // DW_OP_constu (ULEB128)
			v, err := readULEB(&expr)
			if err != nil {
				return 0, err
			}
			push(v)

		case op == 0x11: // DW_OP_consts (SLEB128)
			v, err := readSLEB(&expr)
			if err != nil {
				return 0, err
			}
			push(uint64(v))
```

这里的`expr`是切片，`readULEB(&expr)`或`readSLEB(&expr)`成功后会把`expr`前移若干个字节，下一轮循环读到的就是下一个操作码。如果输入在操作数中间截断，函数返回错误，`Eval`随之中止，不会拿一个部分读取的值继续执行。

该tag中`readULEB`/`readSLEB`在`op.go`的调用点如下：

| 行号 | 函数 | 读取的内容 |
| --- | --- | --- |
| `pkg/dwarf/op.go:84` | `readSLEB` | `DW_OP_breg0..breg31`的偏移量 |
| `pkg/dwarf/op.go:147` | `readULEB` | `DW_OP_constu`的无符号常量 |
| `pkg/dwarf/op.go:154` | `readSLEB` | `DW_OP_consts`的有符号常量 |
| `pkg/dwarf/op.go:227` | `readULEB` | `DW_OP_plus_uconst`的无符号加数 |
| `pkg/dwarf/op.go:315` | `readULEB` | `DW_OP_regx`的寄存器编号 |
| `pkg/dwarf/op.go:322`、`:326` | `readULEB`、`readSLEB` | `DW_OP_bregx`的寄存器编号和偏移量 |
| `pkg/dwarf/op.go:333` | `readSLEB` | `DW_OP_fbreg`的帧基址偏移 |
| `pkg/dwarf/op.go:344` | `readULEB` | `DW_OP_piece`的片段字节数 |

这些调用处理的不是DIE开头的缩写码，而是DIE属性值（例如`DW_AT_location`的exprloc块）内部的操作数。DIE层的LEB128字段和表达式层的LEB128操作数，用的是同一套编码规则；在这个tag里，前者由标准库解码，后者由这里自研的函数读取。

### 本节小结

DWARF的数据编码和压缩策略主要针对DIE树结构：1）扁平化存储减少链接开销；2）缩写表机制减少重复数据；3）跨编译单元引用提供额外的优化空间。通过这些策略的共同作用，显著减少了调试信息在二进制文件中的存储空间占用，同时保持了调试信息的完整性和可访问性。

在实现层面，DIE字节流中反复出现的缩写码、tag、属性名、form以及部分属性值都采用ULEB128/SLEB128。godbgv2在tag `ch8.4.4`把这两种变长整数的读写收拢到`pkg/dwarf/leb128.go`：读取函数被位置表达式求值使用，写入函数目前由测试驱动；DIE流和缩写表的解析在该tag仍然复用标准库`debug/dwarf`。分清这两层，才能把本节讲的DIE编码机制和godbgv2已经写下的代码对应起来。
