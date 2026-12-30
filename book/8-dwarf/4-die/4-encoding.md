## DIE数据编码

DWARF中的所有调试信息条目（DIE, Debugging Information Entry），它们可以用来描述程序中的数据、类型、代码，在之前内容中我们已经见识过了描述不同类型程序构造的DIE Tags、Attributes。DIE之间还存在两种可能的链接或者引用关系：1）Children关系：表示DIE与其子DIE之间的父子关系；2）Siblings关系：表示同级DIE之间的兄弟关系。这种结构使得DWARF能够完整地描述程序的调试信息，如果要不加优化完整地存储这样的结构，也会面临数据冗余和存储空间问题。

所以本节我们来看看DIE数据的编码和存储方式。这里的“编码”有两层：一层是DIE树如何在`.debug_info`里排布，另一层是DIE的缩写码、tag、属性名和属性值怎样落到字节上。前者靠前序扁平化和缩写表，后者会用到LEB128这样的变长整数编码。第 8.5.5 节会从DWARF通用编码的角度推导LEB128；本节把这条编码规则和godbgv2的代码对应起来。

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

`DW_FORM_ref_addr` 在 DWARF v2 中已经存在：v2 按目标地址宽度处理它的大小，v3 起明确按 offset 的宽度处理。DWARF v4 还允许把类型 DIE 放进 `.debug_types`、用签名引用共享类型信息；DWARF v5 废弃了 `.debug_types`，又把类型移回 `.debug_info`。

这种机制让多个编译单元可以共享一部分调试信息，从而减少重复；是否采用、在哪些属性上采用，由编译器和链接器决定。和树内的父子、兄弟关系不同，这类引用表达的是DIE之间的语义关系（例如“这个变量的类型是哪个DIE”），把它们也算进去以后，DIE之间的关系是一个有向图，甚至可能成环，例如结构体通过指针类型引用回自身。

### godbgv2 设计实现

godbgv2对DIE的解析复用标准库`debug/dwarf`：`Reader`持有`*stddwarf.Data`，DIE树的遍历和属性原始值解码都由标准库完成。自研的变长整数读写原语位于`pkg/dwarf/leb128.go`，读取函数在`pkg/dwarf/op.go`的位置表达式求值中使用。

`leb128.go`顶部的注释说明编码依据DWARF v4 §7.6，并给出了标准附录中的例子：

```text
2            → 0x02
127          → 0x7f
128          → 0x80 0x01
129          → 0x81 0x01
624485       → 0xe5 0x8e 0x26
-2 (SLEB)    → 0x7e
-624485      → 0x9b 0xf1 0x59
```

编码规则是“7位一组、最高位做延续位、最后一位的0x40做符号位”。下面看代码怎样实现这些规则。

#### 读取：readULEB/readSLEB

`readULEB`（`pkg/dwarf/leb128.go:21-37`）：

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

关键有两点。第一，`v |= uint64(b&0x7f) << shift`把当前字节的低7位放到结果的正确位置，`shift`每轮加7。第二，`b&0x80`是延续位；读到延续位为0的字节就结束，并把`*data`前移到终结字节之后。参数用`*[]byte`而不是`[]byte`，是为了让调用者可以把表达式字节流当成游标，连续读取多个操作数。字节流提前结束时函数返回错误，此时`*data`保持不变。

`readSLEB`（`pkg/dwarf/leb128.go:40-59`）：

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

#### 写入：AppendULEB128/AppendSLEB128

`AppendULEB128`（`pkg/dwarf/leb128.go:62-74`）：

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

`AppendSLEB128`（`pkg/dwarf/leb128.go:77-88`）：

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

这两个函数把编码结果追加到调用者传入的`buf`末尾，并返回新的切片，所以调用者要接收返回值。它们没有`error`返回值，因为对固定宽度的`uint64`/`int64`编码总能完成。

`AppendULEB128`每轮先取低7位，右移后如果`v`仍不为0，就给这一组置上延续位`0x80`；否则结束。这正是把整数按7位一组、低位在前输出的过程，得到的也是最短编码。

`AppendSLEB128`的终止条件还多了符号判断：最后一组的`0x40`位要和剩余`v`的符号一致，只有`(v == 0 && signBit == 0) || (v == -1 && signBit != 0)`时才结束，否则补上延续位再写一组。这里`v >>= 7`对`int64`做的是算术右移，负数右移后仍是负数（例如`-1 >> 7`仍为-1），所以剩余值最终会落到0或-1，循环自然结束。

#### 测试：编解码与往返

`pkg/dwarf/leb128_test.go`用四个测试函数验证这些原语：

- `TestReadULEB128`用`0x00`、`0x02`、`0x7f`、`0x80 0x01`、`0x81 0x01`、`0xe5 0x8e 0x26`等标准示例验证`readULEB`的解码结果，并检查读取后`data`恰好为空，确认函数只消费自己那段编码；
- `TestReadSLEB128`用`0x00`、`0x01`、`0x7f`、`0x7e`、`0x3f`、`0x40`、`0xc0 0x00`、`0xbf 0x7f`、`0x9b 0xf1 0x59`等用例验证`readSLEB`的符号扩展；
- `TestLEB128Roundtrip`对无符号集合`0, 1, 127, 128, 129, 255, 624485, 1<<32, ^uint64(0)`和有符号集合`0, 1, -1, -2, 63, -64, 64, -65, 624485, -624485, 1<<31, -1<<31`，先用`Append*`编码再用`read*`解码，检查往返一致；
- `TestAppendLEB128Boundary`比较编码结果与标准示例，`AppendULEB128(nil, 624485)`应得到`0xe5 0x8e 0x26`，`AppendSLEB128(nil, -624485)`应得到`0x9b 0xf1 0x59`。

#### 调用点：位置表达式中的操作数

`op.go`里用`readULEB`/`readSLEB`读取位置表达式的操作数。以`DW_OP_constu`和`DW_OP_consts`为例（`pkg/dwarf/op.go:146-158`）：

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

`readULEB`/`readSLEB`在`op.go`的调用点如下：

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

这些调用处理的不是DIE开头的缩写码，而是DIE属性值（例如`DW_AT_location`的exprloc块）内部的操作数。DIE层的LEB128字段和表达式层的LEB128操作数，用的是同一套编码规则；前者由标准库`debug/dwarf`解码，后者由这里的读取函数读取。

### 本节小结

DWARF的数据编码和压缩策略主要针对DIE树结构：1）扁平化存储减少链接开销；2）缩写表机制减少重复数据；3）跨编译单元引用提供额外的优化空间。通过这些策略的共同作用，显著减少了调试信息在二进制文件中的存储空间占用，同时保持了调试信息的完整性和可访问性。

在字节层面，DIE字节流中反复出现的缩写码、tag、属性名、form以及部分属性值都采用ULEB128/SLEB128，位置表达式中的常量、寄存器编号和偏移量也使用同一套编码。godbgv2将这两种变长整数的读写放在`pkg/dwarf/leb128.go`：读取函数服务于`op.go`中的表达式求值，写入函数完成反向编码；DIE流和缩写表的解析由标准库`debug/dwarf`完成。
