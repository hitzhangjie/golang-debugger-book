## 描述数据和类型

软件调试期间，我们经常打印变量值、查看变量类型、修改变量值，如dlv的print、whatis、set操作，这些操作的实现就离不开DWARF对数据和数据类型的描述。

不同的编程语言都定义了内置的数据类型，也提供了自定义数据类型的方法。在不同编程语言中，即使是看上去名字一样的基本数据类型，在相同硬件、OS上可能也是不同的，更不用说不同硬件、OS上的情况下了，如int在C和Go中的不同，Go int在32位、64位下的不同。

如果DWARF要对不同编程语言实现精准的低级表示、描述，应该怎么做？DWARF首先根据机器硬件抽象出几种基本类型（数值类型），在此基础上可以通过基本数据类型的组合来构建其他复合数据类型，这些新数据类型也可以进一步用于构建其他自定义的数据类型。

下面我们来看看如何使用DIE来描述数据和数据类型。

### 基本类型

每种编程语言都定义了一些基本数据类型，并内置到语言的类型系统中。例如，C、Go和Java 都定义了 int，Java提供了明确的定义，int在任何平台上都是4字节，但 C、Go 只指定了一些一般特征，允许编译器选择最适合目标平台的实际规格，如Go在32位和64位操作系统上分别是4字节和8字节。有些语言更特殊，如 Pascal 甚至允许定义新的基本类型，例如可以容纳 0 到 100 之间的整数值的整数类型。

```go
// see: src/cmd/compile/internal/types2/sizes.go
var gcArchSizes = map[string]*gcSizes{
    "386":      {4, 4},  // 32-bit
    "amd64":    {8, 8},  // 64-bit
    "amd64p32": {4, 8},  // 32-bit pointers on 64-bit CPU
    // ...
}

type gcSizes struct {
    WordSize int64 // word size in bytes - must be >= 4 (32bits)
    MaxAlign int64 // maximum alignment in bytes - must be >= 1
}
```

简言之，就是不同编程语言、平台存在这样的事实：

- 相同语言在不同硬件平台上，数据类型相同的情况下，其尺寸可能也不同；
- 不同语言在相同的硬件平台上，数据类型名字相同的情况下，其尺寸也可能不同。

在 DWARF v1及其他调试信息格式中，编译器和调试器应该就 int 究竟多少字节达成一种一致，类似硬编码的方式。但是当同一硬件可以支持不同大小的整数，或者当不同的编译器对同一目标处理器做出不同的实现决策时，这会变得有些尴尬。这些通常没有记录在调试信息中的假设，将使得不同编译器或调试器之间，甚至同一工具的不同版本之间难以实现兼容性。

如何将这些编程语言中的基本类型也能够灵活地映射为不同软硬件平台上的bytesize？C语言还支持位字段，即使存储分配上分配了N字节，但是实际上有可能仅使用一部分bits，这种又如何描述？

对于前面这些跨语言、跨平台的尺寸差异，DWARF v1 中硬编码的字节数约定，以及基本类型、位字段如何描述，DWARF v2已经解决。它提供了一种低级映射方案，可以实现“**简单数据类型**”和“**目标软硬件平台上的实现**”之间的灵活映射。

**DW_TAG_base_type**，对应的attributes包括（可以参考DWARFv2-Appendix: Current Attributes by Tag Value)：

| Attributes       | Description                                                                                                           |
| :--------------- | :-------------------------------------------------------------------------------------------------------------------- |
| DW_AT_name       | 类型名称，如 int                                                                                                      |
| DW_AT_encoding   | 指示应该如何编码、解读该数据，如 address、boolean、float、signed、unsigned、signed char、unsigned char、packed、UTF等 |
| DW_AT_byte_size  | 需要占据多少字节                                                                                                      |
| DW_AT_bit_size   | 实际使用多少bits                                                                                                      |
| DW_AT_bit_offset | 实际使用的bitsize个bits在bytesize个字节中的起始偏移量                                                                 |
| DW_AT_sibling    | 指向兄弟DIE，DWARF信息生成时，如果认为有必要快速跳过children而扫描Siblings更重要时，会生成该属性                      |

属性 `DW_AT_encoding` 是不同基本数据类型差异的体现，它指示了不同基本数据类型，应该如何编码、如何解读。下面是几个示例，帮助大家加深理解，对应的语言编译工具链生成DWARF信息的时候参考这个生成即可，调试器读取的时候参考这个读取、解读数据即可。

Figure 2a 定义类型 int 在32位处理器上是4字节有符号数, 图 2b 定义类型 int 在16位处理器上是2字节有符号数。

<img alt="basetype" src="assets/clip_image003.png" width="480px"/>

图 3 定义类型word是16位有符号数值，但该类型实际占用4字节，但只有高位2个字节被使用，低位2个字节全部为0。

<img alt="basetype" src="assets/clip_image004.png" width="480px"/>

注意，上图示例取自DWARF v2的官方示例，在DWARF v4中已经废弃了DW_AT_bit_offset，而是用DW_AT_data_bit_offset代替。在 DWARF v2、v3 中，该属性 DW_AT_bit_offset 表示从容器最高有效位到该字段最高有效位的比特偏移，这种定义适合大端位字段，用在小端上则有些浪费。

### 复合类型

如Figure 4所示，先来看一个描述有名变量的例子。首先有一个 DW_TAG_variable类型的DIE描述这个变量 x，这个DIE的属性 `DW_AT_name=x` 表示变量名为x，`DW_AT_type=<1>` 则表示该属性是一个类型引用，变量类型由 `<1>`指向的DIE确定。而 `<1>` 这个DIE表示是一个大小为4字节的有符号整数。最终我们可以得知，这里定义了一个类型为4字节有符号整数的变量x。

<img alt="compositetype" src="assets/dwarf_desc_variable.png" width="480px"/>

接下来我们再继续看，通过组合这些基本数据类型，我们可以构造更复杂的复合数据类型。Figure 5中，定义了一个变量px，其类型通过 `DW_AT_type=<2>` 引用另一个编号为 `<2>`的DIE。

编号为 `<2>` 这个DIE的TAG为 `DW_TAG_pointer_type`，说明它是一个指针类型，该DIE内部又通过 `Attribute DW_AT_type=<3>`引用另一个描述数据类型的编号为 `<3>`的DIE，`<3>`这个DIE的TAG为 `DW_TAG_base_type`，表示它是一个基本数据类型，具体为4字节有符号整数。基本数据类型不依赖任何其他类型，分析结束。

这样，一连串分析下来，最终我们可以确定变量px是一个4字节位宽的指针，这个指针指向1个4字节的有符号整数int。

<img alt="compositetype" src="assets/clip_image005.png" width="480px"/>

其他数据类型也可以通过链接多个DIE（DW_TAG…+DW_AT_type…）来定义一个新的数据类型，例如可以在DW_TAG_pointer_type基础上扩展来支持描述C++的引用类型，或者在基本类型基础上扩展来支持描述Go uintptr的，进而Unsafe.Pointer。

> ps：**关于引用属性的取值的一点补充？**
>
> 这里为了好理解，引用DIE时使用了一个自然编号。真实DWARF数据存储中，这里不是编号，而是一个偏移量。需要区分编码形式和调试器最终拿到的值：`DW_FORM_ref1`/`ref2`/`ref4` 等 CU 内引用形式里存的是相对编译单元开头的偏移，`DW_FORM_ref_addr` 则是节内偏移；标准库 `debug/dwarf` 在返回属性值时，会统一换算成被引用 DIE 在 `.debug_info` 节中的偏移（`dwarf.Offset`）。godbgv2 的 `typeOfAttr` 拿到的就是这个值，直接用它 `Seek` 到目标 DIE。

### 数组类型

**DW_TAG_array_type，结合一些相关attributes共同来描述数组。**

数组对应的DIE，该DIE包含了这样的一些属性来描述数组元素：

- **DW_AT_ordering**：描述数组是按照“**行主序**”还是按照“**列主序**”存储，如Fortran是按照列主序存储，C和C++是按照行主序存储。如果未指定该属性值，则使用DW_AT_language指定编程语言的默认数组排列规则；
- **DW_AT_type**：描述数组中各个元素的类型信息；
- **DW_AT_byte_stride/DW_AT_bit_stride**：如果数组中每个元素的实际大小和分配的空间大小不同的话，可以通过这两个属性来说明；
- **数组的索引值范围**，DIE中也需要通过指定最小、最大索引值来给出一个有效的索引值区间。这样DWARF就可以既能够描述C风格的数组（用0作为数组起始索引），也能够描述Pascal和Ada的数组（其数组最小索引值、最大索引值是可以变化的）。

  数组维度一般是通过换一个TAG为**DW_TAG_subrange_type**或者**DW_TAG_enumeration_type**的DIE来描述。
- 其他；

通过上述这些属性以及描述数组维度相关的DIE，来共同明确描述一个数组。

举个例子，我们创建一个数组，然后编译构建 `go build -o main -gcflags 'all=-N -l' main.go`, 然后使用作者提供的工具dwarfviewer来可视化文件中DIE之间的依赖关系。

```go
$ cat main.go
package main

func main() {
    var nums [16]int
    _ = nums
}
```

运行 `dwarfviewer -file main -webui`，然后搜索main.main并一级一级展开nums相关的DIE定义，作者已经将array相关的重要信息在截图中进行了标注，结合上述文字描述应该不难理解。

<img alt="dwarf_desc_array" src="assets/dwarf_desc_array.png" width="720px"/>

### Struct, Classe, Union, and Interface

大多数编程语言都允许通过组合多种不同的数据类型来定义一个新的数据类型，DWARF中也需要支持对这种能力的描述，因此DWARF中定义了下面的TAG类型：

- **DW_TAG_structure_type**，描述结构体struct；
- **DW_TAG_class_type**，描述类class；
- **DW_TAG_union_type**，描述联合union；
- **DW_TAG_interface_type**，描述interface；

struct允许组合多个不同类型的成员。C语言中联合union也允许这样做，但是不同的成员共享相同的存储空间，同一时刻只能按其中一个成员来解释。C++ struct相比C语言又增加了一些特性，允许添加一些成员函数。C++中class和Java中interface、class有相似之处，但也有不同。另外，不同语言一般都有相似的组合数据类型，只是取的名字可能不同，比如C++中叫class和class members（类和类成员），在Pascal中叫Record和Fields（记录和字段）。DWARF抽象这些描述时也要选个合适的名字，DWARF中采用了C++中的术语。描述class的DIE是描述该class members的诸多DIE的父DIE，每个class都有一个名字和可能的属性（成员）。如果class实例的大小在编译时可以确定，描述class的DIE就会多一个属性DW_AT_byte_size。class及class member的描述与基本数据类型描述的方式并没有太大的不同，可能会增加一些其他的描述信息，如class member的访问修饰符。C\C++中也支持结构体位字段，即struct中多个成员可以共享同一个字节，只是不同的成员可以使用位数不同的相邻的比特。需要通过多个属性来描述，DW_AT_byte_size描述结构体实际占用多少个字节，属性DW_AT_bit_offset和DW_AT_bit_size描述位字段实际占用哪些比特，从第几个bit开始存储，一共占用多少个比特。

由于这几种类型所描述程序构造的差异，DWARf要为其定义对应的一些attributes才能精确地描述不同语言中的这些共性、差异性。由于篇幅原因，就不一一列举和对比了。感兴趣的话，您可以参考DWARF v4的 $5.5章节来详细了解。

这里我们来看一个go中进行类型定义的示例，这里定义了一个结构体类型Student，并且通过匿名嵌套定义了一个CollegeStudent，然后main函数中创建二者的变量。

```go
$ cat main.go
package main

type Student struct {
    Name   string
    Age    int
    Sex    int
    Grades map[string]float32
}

type CollegeStudent struct {
    Student
    Clubs []string
}

func main() {
    var s1 Student
    var s2 CollegeStudent
    _ = s1
    _ = s2
}
```

注意编译构建的时候仍然关掉内联和其他优化，我们来可视化看下生成的DIE信息，作者已经在途中通过图例进行了标注，结合前面的介绍，也是很容易理解的：

<img alt="dwarf_desc_struct" src="assets/dwarf_desc_struct.png" width="720px"/>

### 变量定义

**DW_TAG_variable，用来描述变量**，前面给出的示例中已经多次进行了提及。变量通常非常简单，变量有变量名（DW_AT_name），程序中使用变量名来代指变量在内存或者寄存器中的值。变量的类型描述了值的类型以及访问修饰（如只读const）。另外需要注意的是，DWARF中将variables分成3类：constants（常量）、formal parameters（函数形参）、variables（变量）。这里我们先只关注variables就可以，后续有的是机会遇到constants、formal parameters，那时候再介绍不迟。

对变量进行区分的两个要素是变量的**存储位置**和**作用域：**

- **变量的存储位置**：一个变量可以被存储在全局数据区（.data section）、栈、堆或者寄存器中；
- **变量的作用域**：描述了它在程序中什么时候是可见的，某种程度上，变量作用域是由其声明时的位置确定的。DWARF中通过三元组（文件名，行号，列号）对变量声明位置进行描述；

在我们进行调试时，我们既然能拿到变量在内存中的位置信息，那我们就可以通过PTRACE_PEEKDATA操作读取到对应的数据，要读取多少数据，以及如何解释这些数据，就需要再参考这里变量引用的类型信息。有了数据，有了类型，有反射编程经验的同学，自然就会觉得轻车熟路了，还有啥玩不转的？对吧。

前面给出的demo截图中，眼睛敏锐的读者应该发现问题了，变量地址值显示的更像是乱码？没错，DW_AT_location属性的值是一个byte数组，在dwarfviewer server端回包时会将其先进行base64编码，返回给前端后就直接展示出来了，所以地址值显示为了一个诡异的字符串。那么直接显示这个byte数组可以吗？不行的。这就是接下来要介绍的内容，该byte数组中存储的并不是一个地址值，而是一个位置表达式，是一串地址的计算规则。我们要执行这里的计算规则，才能得到有效地址。我们对dwarfviewer逻辑进行了调整，使得它可以将上述byte数组，转换成可读的位置表达式。

变量位置demo：下面示例及截图中正常展示了变量的位置信息，在我们的例子中，变量的位置表达式是基于fbreg的寻址规则，这里先不展开，介绍完位置表达式内容之后大家自然会明白。

```go
package main

func main() {
    var a string = "helloworld"
    var b int = 100
    _ = a
    _ = b
}
```

<img alt="dwarf_desc_variable" src="assets/dwarf_desc_variable_location.png" width="720px">

变量作用域demo：我们还需要展示一个情况，就是在不同作用域中定义变量的问题，微调下示例代码，再执行下测试。

```go
package main

func main() {
    var a string = "helloworld"
    var b int = 100
    _ = a
    _ = b
    {
        var a string = "helloworld2"
        _ = a
    }
}
```

然后我们再来可视化生成的DIE信息，看下有什么不同，我们注意到作用域的表示是通过 `DW_TAG_lexical_block` 来实现的：

<img alt="dwarf_desc_variable" src="assets/dwarf_desc_variable_scopes.png" width="720px">

### godbgv2 实现：Reader 与标准库的分工（ch8.4.1）

前面几节讲的是 DWARF 规范如何描述类型。把规范落到代码里，godbgv2 的做法是在标准库 `debug/dwarf` 已经解析出的 DIE 流之上，再实现一层查询和类型建模。本节配套代码在 [hitzhangjie/godbgv2](https://github.com/hitzhangjie/godbgv2) 的 tag `ch8.4.1`，下面的代码片段都取自这个 tag；master 上后续增加的接口在后面的“后续 master 扩展（ch9.2.x）”小节单列。

`pkg/dwarf.Reader` 只有一个字段：

`pkg/dwarf/reader.go:15-22`（tag `ch8.4.1`）：

```go
type Reader struct {
	d *stddwarf.Data
}

// NewReader 基于标准库解析出的 DWARF 数据创建 Reader
func NewReader(d *stddwarf.Data) *Reader {
	return &Reader{d: d}
}
```

`stddwarf` 是 `debug/dwarf` 的导入别名（`pkg/dwarf/reader.go:6`）。`Reader` 保存的是 `*stddwarf.Data`，不是 `*stddwarf.Reader`；`Data` 里装着解析后的各个调试节。godbgv2 的 `NewReader` 不负责打开 ELF，也不负责解码 DIE，只是把标准库已经准备好的数据包一层。测试里从 ELF 文件得到 `Data` 的方式很直接：

`pkg/dwarf/reader_test.go:9-27`（tag `ch8.4.1`）：

```go
// openLoop 打开 loop fixture 的 DWARF 数据
func openLoop(t *testing.T) (*Reader, func()) {
	t.Helper()
	bin := "../../_fixtures/loop"
	if _, err := exec.LookPath(bin); err != nil {
		t.Skipf("fixture %s not built, run `make fixtures` first", bin)
	}

	f, err := elf.Open(bin)
	if err != nil {
		t.Fatalf("elf open error: %v", err)
	}
	d, err := f.DWARF()
	if err != nil {
		f.Close()
		t.Fatalf("dwarf error: %v", err)
	}
	return NewReader(d), func() { f.Close() }
}
```

标准库的 `debug/dwarf.Data` 提供了 `Reader()`，返回一个从 `.debug_info` 顺序读取 DIE 的游标。`CompileUnits` 用这个游标把顶层条目扫一遍，收集 `DW_TAG_compile_unit`：

`pkg/dwarf/reader.go:24-41`（tag `ch8.4.1`）：

```go
// CompileUnits 返回全部编译单元的 DIE 条目
func (r *Reader) CompileUnits() ([]*stddwarf.Entry, error) {
	cus := []*stddwarf.Entry{}
	reader := r.d.Reader()
	for {
		entry, err := reader.Next()
		if err != nil {
			return nil, err
		}
		if entry == nil {
			break
		}
		if entry.Tag == stddwarf.TagCompileUnit {
			cus = append(cus, entry)
		}
	}
	return cus, nil
}
```

godbgv2 的每个查询都会新建一个标准库 Reader，再用 `Seek` 定位到 CU 或 DIE 的偏移，这样查询之间不会互相影响游标位置。职责划分可以概括为：标准库负责调试节的读取和 DIE/属性的二进制解码，`pkg/dwarf.Reader` 负责按名称查找、遍历 DIE 树，以及把 DIE 解释成 godbgv2 自己的类型模型。`pkg/dwarf/doc.go:1-18` 的包注释也说明，`pkg/dwarf` 复用标准库的 DIE 流与属性解码，类型模型等语义层为自研实现。

以 `FindType` 为例，它先遍历所有 CU，然后在每个 CU 的 DIE 树里找标签是类型、且 `DW_AT_name` 等于目标名称的条目：

`pkg/dwarf/reader.go:94-118`（tag `ch8.4.1`）：

```go
// FindType 按名称查找类型 DIE（ch8.4.1）
func (r *Reader) FindType(name string) (*stddwarf.Entry, error) {
	cus, err := r.CompileUnits()
	if err != nil {
		return nil, err
	}
	for _, cu := range cus {
		reader := r.d.Reader()
		reader.Seek(cu.Offset)
		var found *stddwarf.Entry
		if err := walkEntry(reader, false, func(e *stddwarf.Entry) bool {
			if isTypeTag(e.Tag) && e.Val(stddwarf.AttrName) == name {
				found = e
				return true
			}
			return false
		}); err != nil {
			return nil, err
		}
		if found != nil {
			return found, nil
		}
	}
	return nil, fmt.Errorf("type %q not found", name)
}
```

`isTypeTag` 决定哪些标签会被视为类型：

`pkg/dwarf/reader.go:184-193`（tag `ch8.4.1`）：

```go
// isTypeTag 判断 DIE 标签是否为类型描述
func isTypeTag(tag stddwarf.Tag) bool {
	switch tag {
	case stddwarf.TagBaseType, stddwarf.TagPointerType, stddwarf.TagStructType,
		stddwarf.TagArrayType, stddwarf.TagTypedef, stddwarf.TagConstType,
		stddwarf.TagVolatileType, stddwarf.TagSubroutineType, stddwarf.TagEnumerationType:
		return true
	}
	return false
}
```

这里要留意一个边界：`isTypeTag` 认出的是 base、pointer、structure、array、typedef、const、volatile、subroutine、enumeration 这些标签，而 `TypeFromDIE` 目前只实现了其中的 base、pointer、structure、array、typedef 五个分支。如果 `FindType` 按名称命中了 const、volatile、subroutine、enumeration 这些标签的 DIE，继续调用 `TypeFromDIE` 会得到 `unsupported type tag`。这是 ch8.4.1 的阶段范围，后面的章节会按调试器的需要再补。

`FindType` 调用的 `walkEntry` 是 `Reader` 里统一的 DIE 树遍历函数（`pkg/dwarf/reader.go:141-182`）。它从当前游标位置开始深度优先读，靠 `entry.Children` 累加深度，遇到 `Tag==0` 的空条目就减少深度，深度回到 0 时说明当前子树结束，函数返回。这个边界判断让按名字查找限定在当前 CU 的子树里，不会一路读到文件末尾、误匹配到其他 CU 里的同名 DIE。

### godbgv2 实现：类型模型与 TypeFromDIE（ch8.4.1）

godbgv2 的类型模型没有复用标准库的 `debug/dwarf.Type`，而是自己定义一个 `Type` 接口。这样做的原因在 `pkg/dwarf/type.go` 开头的注释里：从 DIE 树解析类型，是理解 DWARF 类型系统的基础。接口只有两个方法：

`pkg/dwarf/type.go:13-18`（tag `ch8.4.1`）：

```go
type Type interface {
	// String 返回类型的可读表示
	String() string
	// Size 返回类型占用的字节数
	Size() int64
}
```

实现这个接口的是四个具体类型，字段与 DIE 属性的对应关系如下（只列结构体定义，`String`/`Size` 方法从略）：

`pkg/dwarf/type.go:20-26、34-38、46-58、66-71`（tag `ch8.4.1`）：

```go
// BasicType 基础类型（DW_TAG_base_type）：如 int、byte、string 底层等
type BasicType struct {
	Name      string // 类型名（如 "int"、"uint8"）
	SizeInBit int64  // 位宽
	Encoding  int64  // DW_ATE_* 编码
	ByteSize  int64  // 占用字节数（DW_AT_byte_size）
}

// PointerType 指针类型（DW_TAG_pointer_type）
type PointerType struct {
	Type     Type  // 指向的类型
	ByteSize int64 // 指针宽度（8）
}

// StructField 结构体字段（DW_TAG_member）
type StructField struct {
	Name       string
	Type       Type
	ByteOffset int64 // 字段在结构体内的字节偏移（DW_AT_data_member_location）
}

// StructType 结构体类型（DW_TAG_structure_type）
type StructType struct {
	Name     string
	ByteSize int64
	Fields   []StructField
}

// ArrayType 数组类型（DW_TAG_array_type）
type ArrayType struct {
	Type     Type  // 元素类型
	Count    int64 // 元素个数（DW_TAG_subrange_type 的 DW_AT_count）
	ByteSize int64
}
```

- `BasicType` 对应 `DW_TAG_base_type`：`Name` 来自 `DW_AT_name`，`SizeInBit` 来自 `DW_AT_bit_size`，`Encoding` 来自 `DW_AT_encoding`，`ByteSize` 来自 `DW_AT_byte_size`。
- `PointerType` 对应 `DW_TAG_pointer_type`：`Type` 是被指向的类型，`ByteSize` 是指针本身的宽度。
- `StructType` 对应 `DW_TAG_structure_type`：`Fields` 里每个 `StructField` 的 `Type` 是字段类型，`ByteOffset` 来自 `DW_AT_data_member_location`。
- `ArrayType` 对应 `DW_TAG_array_type`：`Type` 是元素类型，`Count` 是元素个数，`ByteSize` 是数组总大小。

`String` 和 `Size` 的实现很直接：`BasicType` 的 `String` 返回类型名、`Size` 返回 `ByteSize`；`PointerType` 的 `String` 返回 `"*"+Type.String()`、`Size` 返回 `ByteSize`；`StructType` 的 `String` 返回 `Name`；`ArrayType` 的 `String` 返回 `[Count]ElemType`。这些方法都在 `pkg/dwarf/type.go:28-79` 内。

真正把 DIE 转成这些对象的是 `TypeFromDIE`：

`pkg/dwarf/type.go:81-159`（tag `ch8.4.1`）：

```go
// TypeFromDIE 从类型 DIE 解析教学类型模型（ch8.4.1）。
//
// 类型 DIE 之间通过 DW_AT_type 属性引用关联（指向被引用 DIE 在
// 节中的偏移），解析时需在 DIE 树中按偏移查找被引用条目。
func (r *Reader) TypeFromDIE(entry *stddwarf.Entry) (Type, error) {
	switch entry.Tag {
	case stddwarf.TagBaseType:
		return &BasicType{
			Name:      entry.Val(stddwarf.AttrName).(string),
			SizeInBit: asInt64(entry.Val(stddwarf.AttrBitSize)),
			Encoding:  asInt64(entry.Val(stddwarf.AttrEncoding)),
			ByteSize:  asInt64(entry.Val(stddwarf.AttrByteSize)),
		}, nil

	case stddwarf.TagPointerType:
		pointee, err := r.typeOfAttr(entry, stddwarf.AttrType)
		if err != nil {
			return nil, err
		}
		return &PointerType{
			Type:     pointee,
			ByteSize: asInt64(entry.Val(stddwarf.AttrByteSize)),
		}, nil

	case stddwarf.TagStructType:
		st := &StructType{
			Name:     entry.Val(stddwarf.AttrName).(string),
			ByteSize: asInt64(entry.Val(stddwarf.AttrByteSize)),
		}
		// 遍历子条目中的字段（DW_TAG_member）
		reader := r.d.Reader()
		reader.Seek(entry.Offset)
		if err := walkEntry(reader, false, func(e *stddwarf.Entry) bool {
			if e.Tag == stddwarf.TagMember {
				fldType, err := r.typeOfAttr(e, stddwarf.AttrType)
				if err != nil {
					return false // 忽略无法解析的字段类型
				}
				st.Fields = append(st.Fields, StructField{
					Name:       e.Val(stddwarf.AttrName).(string),
					Type:       fldType,
					ByteOffset: asInt64(e.Val(stddwarf.AttrDataMemberLoc)),
				})
			}
			return false
		}); err != nil {
			return nil, err
		}
		return st, nil

	case stddwarf.TagArrayType:
		at := &ArrayType{
			ByteSize: asInt64(entry.Val(stddwarf.AttrByteSize)),
		}
		elem, err := r.typeOfAttr(entry, stddwarf.AttrType)
		if err != nil {
			return nil, err
		}
		at.Type = elem
		// 子条目 subrange_type 的 count 为元素个数
		reader := r.d.Reader()
		reader.Seek(entry.Offset)
		if err := walkEntry(reader, false, func(e *stddwarf.Entry) bool {
			if e.Tag == stddwarf.TagSubrangeType {
				at.Count = asInt64(e.Val(stddwarf.AttrCount))
			}
			return false
		}); err != nil {
			return nil, err
		}
		return at, nil

	case stddwarf.TagTypedef:
		return r.typeOfAttr(entry, stddwarf.AttrType)

	default:
		return nil, fmt.Errorf("unsupported type tag %v", entry.Tag)
	}
}
```

这个 switch 就是 DIE 标签到类型模型的映射：

- `DW_TAG_base_type`：读出名称、位宽、编码、字节数，构造 `BasicType`。
- `DW_TAG_pointer_type`：先用 `typeOfAttr` 解析 `DW_AT_type` 指向的 DIE，再构造 `PointerType`。
- `DW_TAG_structure_type`：填好名称和大小，然后新建 Reader，`Seek` 到结构体 DIE 的偏移，用 `walkEntry` 扫描子树里的 `DW_TAG_member`。每个成员的类型也通过 `DW_AT_type` 递归解析，偏移通过 `DW_AT_data_member_location` 读取。字段类型解析失败时直接跳过该字段，函数继续处理其他成员。
- `DW_TAG_array_type`：先解析 `DW_AT_type` 得到元素类型，再扫描子条目里的 `DW_TAG_subrange_type`，读它的 `DW_AT_count` 作为元素个数。ch8.4.1 只处理 `DW_TAG_subrange_type` 的 `DW_AT_count`，没有处理 `DW_TAG_enumeration_type` 维度，也没有回退到 `DW_AT_upper_bound`。
- `DW_TAG_typedef`：直接返回 `DW_AT_type` 指向的类型，typedef 名本身不进入模型。
- 其他标签：返回 `unsupported type tag`。

上面这些“解析 `DW_AT_type` 指向的类型”的递归，最终都由 `typeOfAttr` 完成：

`pkg/dwarf/type.go:161-182`（tag `ch8.4.1`）：

```go
// TypeOfEntry 解析任意 DIE（变量、函数参数等）的 DW_AT_type 引用类型
func (r *Reader) TypeOfEntry(entry *stddwarf.Entry) (Type, error) {
	return r.typeOfAttr(entry, stddwarf.AttrType)
}

// typeOfAttr 解析 DIE 的 DW_AT_type 属性引用的类型
func (r *Reader) typeOfAttr(entry *stddwarf.Entry, attr stddwarf.Attr) (Type, error) {
	off, ok := entry.Val(attr).(stddwarf.Offset)
	if !ok {
		return nil, fmt.Errorf("entry %v has no %s attribute", entry.Tag, attr)
	}
	reader := r.d.Reader()
	reader.Seek(off)
	target, err := reader.Next()
	if err != nil {
		return nil, err
	}
	if target == nil {
		return nil, fmt.Errorf("type reference %#x not found", uint64(off))
	}
	return r.TypeFromDIE(target)
}
```

`typeOfAttr` 先确认 DIE 的指定属性值是一个 `stddwarf.Offset`，再用这个偏移新建 Reader、`Seek`、`Next`，拿到被引用的 DIE，最后调用 `TypeFromDIE`。`TypeOfEntry` 只是把属性名固定成 `DW_AT_type`，用于变量、函数参数这类 DIE。这样一条属性就能串起完整的解析链：

`变量 DIE --DW_AT_type(Offset)--> typeOfAttr --Seek/Next--> 类型 DIE --Tag--> TypeFromDIE --> BasicType/PointerType/StructType/ArrayType`

其中 `BasicType` 是叶子；`PointerType`、`StructType`、`ArrayType` 的分支还会继续通过 `typeOfAttr` 递归，所以正常解析时复合类型最终都会落到 `BasicType`（或 typedef 背后的类型）上。几个入口的职责可以对照着看：

| 调用 | 输入 | 作用 |
| :--- | :--- | :--- |
| `FindType(name)` | 类型名 | 在 CU 中按 `DW_AT_name` 找到类型 DIE |
| `TypeFromDIE(entry)` | 类型 DIE | 按 `Tag` 构造具体 `Type` |
| `TypeOfEntry(entry)` | 变量、参数等 DIE | 解析其 `DW_AT_type` 引用的类型 |
| `typeOfAttr(entry, attr)` | DIE 和属性 | 按属性里的偏移取出被引用 DIE 并递归解析 |

把数值属性统一成 `int64` 的是 `asInt64`（`pkg/dwarf/type.go:184-200`），它接受 `int64`、`uint64`、`int32`、`int`，属性缺失或其他类型时返回 0。比如 `DW_AT_data_member_location` 在这几个分支里就是按整数偏移读取的。

回到“变量定义”里的场景：`FindVariable`（`pkg/dwarf/reader.go:69-92`）找到局部变量的 DIE 后，`TypeOfEntry` 读取它的 `DW_AT_type`，就得到变量类型。`FindVariable` 只匹配 `DW_TAG_variable`；函数形参是 `DW_TAG_formal_parameter`，但同样可以用 `TypeOfEntry` 解析。测试正是这样验证的：

`pkg/dwarf/reader_test.go:46-66`（tag `ch8.4.1`）：

```go
// TestFindVariableAndType 验证能查找局部变量并解析其类型（ch8.4.1）。
// loop 的 main 中变量 i 为 int（DW_AT_type 引用 base_type "int"）。
func TestFindVariableAndType(t *testing.T) {
	r, close := openLoop(t)
	defer close()

	v, err := r.FindVariable("main.main", "i")
	if err != nil {
		t.Fatalf("FindVariable error: %v", err)
	}

	// 变量 DIE 通过 DW_AT_type 引用其类型
	typ, err := r.TypeOfEntry(v)
	if err != nil {
		t.Fatalf("TypeOfEntry error: %v", err)
	}
	bt, ok := typ.(*BasicType)
	if !ok || bt.Name != "int" {
		t.Fatalf("expect variable i of type int, got %s (%T)", typ.String(), typ)
	}
}
```

如果已经按名称拿到了类型 DIE，则直接调用 `TypeFromDIE`。`TestFindType`（`pkg/dwarf/reader_test.go:68-89`）先 `FindType("int")`，再解析成 `*BasicType`，并断言 `Name == "int"`、`ByteSize == 8`。`TestStructType`（`pkg/dwarf/reader_test.go:91-119`）则查找 `debug/dwarf.StructField` 这个结构体类型 DIE，检查解析出的 `StructType` 至少有一个字段，并打印每个字段的偏移和类型。三个测试分别覆盖了按名称找类型、按变量 DIE 解析类型、解析结构体成员三条路径。

最后提醒一句：ch8.4.1 的 `TypeFromDIE` 没有环检测，也没有限制只遍历结构体的直接子成员。对于运行时的自引用类型，或内嵌成员自身还带子条目的情况，这套实现需要后续修正；master 上的处理见下一小节。

### godbgv2 实现：后续 master 扩展（ch9.2.x）

ch8.4.1 之后，godbgv2 的 master 又给 `Reader` 补了两个类型相关的接口：`TypeEntries` 和 `StructFieldOffsets`（提交 cffd447，对应 tag `ch9.2.30`），并在 `type.go` 里加了类型环检测和直接成员遍历（提交 5795c6c，对应 `ch9.2.03`）。它们不在 ch8.4.1 tag 里，但实际调试代码会用到，这里一并说明，代码位置都以 master 为准。

`TypeEntries` 返回所有带名字的类型/子程序类型 DIE。与 `FindType` 的区别是它不比对名字，一次把候选类型都收集出来，调用方可以据此列类型或建索引：

`pkg/dwarf/reader.go:153-175`（master）：

```go
// TypeEntries 返回所有带名字的类型/子程序类型 DIE。
func (r *Reader) TypeEntries() ([]*stddwarf.Entry, error) {
	out := []*stddwarf.Entry{}
	cus, err := r.CompileUnits()
	if err != nil {
		return nil, err
	}
	for _, cu := range cus {
		reader := r.d.Reader()
		reader.Seek(cu.Offset)
		if err := walkEntry(reader, false, func(e *stddwarf.Entry) bool {
			if isTypeTag(e.Tag) {
				if name, _ := e.Val(stddwarf.AttrName).(string); name != "" {
					out = append(out, e)
				}
			}
			return false
		}); err != nil {
			return nil, err
		}
	}
	return out, nil
}
```

它和 `FindType` 共用 `isTypeTag` 过滤。结果没有去重：同一个类型可能在不同 CU 中各有一条 DIE，调用方要自己做去重，例如 master 的 `ListTypes` 就用 `seen` map 去重排序（`pkg/proc/variables.go:797` 起）。

`StructFieldOffsets` 不构造完整的类型模型，只把指定类型的直接成员名映射到字节偏移。注释里说了原因：`TypeFromDIE` 需要递归解析字段类型，遇到自引用类型或函数类型字段就不好处理；而像 goroutine 信息里解析 `runtime._defer`，只需要知道各个字段在结构体里的偏移：

`pkg/dwarf/reader.go:177-227`（master）：

```go
// StructFieldOffsets resolves a named runtime type (following typedefs)
// and returns its direct member offsets. Unlike TypeFromDIE this does not
// model field types, so self-referential types and func-typed members
// (e.g. runtime._defer.link/fn) still yield usable offsets.
func (r *Reader) StructFieldOffsets(typeName string) (map[string]uint64, error) {
	e, err := r.FindType(typeName)
	if err != nil {
		return nil, err
	}
	reader := r.d.Reader()
	// Follow DW_TAG_typedef chains (bounded to avoid malformed cycles).
	for n := 0; n < 8 && e.Tag == stddwarf.TagTypedef; n++ {
		off, ok := e.Val(stddwarf.AttrType).(stddwarf.Offset)
		if !ok {
			break
		}
		reader.Seek(off)
		e, err = reader.Next()
		if err != nil || e == nil {
			return nil, fmt.Errorf("resolve typedef %q: %v", typeName, err)
		}
	}
	if e.Tag != stddwarf.TagStructType {
		return nil, fmt.Errorf("%q is %v, not a struct", typeName, e.Tag)
	}
	reader.Seek(e.Offset)
	if _, err := reader.Next(); err != nil {
		return nil, err
	}
	out := map[string]uint64{}
	for {
		m, err := reader.Next()
		if err != nil {
			return nil, err
		}
		if m == nil || m.Tag == 0 {
			break
		}
		if m.Tag == stddwarf.TagMember {
			name, _ := m.Val(stddwarf.AttrName).(string)
			off, _ := m.Val(stddwarf.AttrDataMemberLoc).(int64)
			if name != "" {
				out[name] = uint64(off)
			}
		}
		if m.Children {
			reader.SkipChildren()
		}
	}
	return out, nil
}
```

函数先 `FindType` 找到类型 DIE，然后最多跟随 8 层 `DW_TAG_typedef` 找到实际的 `DW_TAG_structure_type`；如果不是结构体就报错。之后 `Seek` 到结构体 DIE、`Next` 跳过结构体自身，逐条读取直接成员，把 `DW_TAG_member` 的非空名字和 `DW_AT_data_member_location` 放进 `map[string]uint64`。读到的每个子条目如果还带子级，都用 `SkipChildren` 跳过，保证只收集直接成员。调用方在 `pkg/proc/goroutines.go:162-169` 用它取 `runtime._defer` 的 `sp`、`pc`、`fn`、`link` 偏移。

master 对 `TypeFromDIE` 的递归也做了两处补强（提交 5795c6c，ch9.2.03）。第一处是环检测：`TypeFromDIE` 现在只是出入口，真正的解析在 `typeFromDIE` 里，用 `seen` 记录当前解析路径上的 DIE 偏移；再次遇到同一个偏移就报 `cyclic type reference`，解析返回时再从 `seen` 中删除。这样“结构体的字段是指针，指针又指回这个结构体”会得到一个错误，而不是无限递归；不同字段引用同一个类型仍然可以正常解析，因为回溯时会删掉路径标记。

`pkg/dwarf/type.go:94-106`（master）：

```go
func (r *Reader) TypeFromDIE(entry *stddwarf.Entry) (Type, error) {
	return r.typeFromDIE(entry, map[stddwarf.Offset]bool{})
}

// typeFromDIE 带环检测的类型解析
func (r *Reader) typeFromDIE(entry *stddwarf.Entry, seen map[stddwarf.Offset]bool) (Type, error) {
	if seen[entry.Offset] {
		return nil, fmt.Errorf("cyclic type reference at %#x (%v)", uint64(entry.Offset), entry.Tag)
	}
	// 标记当前解析路径（回溯时删除——同类型被多个兄弟字段
	// 引用是合法的，只有同一路径上的重复才是环）
	seen[entry.Offset] = true
	defer delete(seen, entry.Offset)
```

第二处是子条目遍历。master 不再用 `walkEntry` 扫描整个结构体子树，而是 `Seek` 后先 `Next` 跳过结构体自身，再循环读取直接子条目，并且在每次读完后 `SkipChildren`（`pkg/dwarf/type.go:132-156`）。数组的 `subrange_type` 遍历也做了同样处理（`pkg/dwarf/type.go:168-181`），避免嵌套条目的成员被误当成当前结构体的成员。这些改动和 `StructFieldOffsets` 的思路一致：要字段偏移时，直接读成员，不要在解析过程中递归展开所有类型。

另外，master 在 `pkg/dwarf/type.go:28-32` 增加了 `DW_ATE_boolean`、`DW_ATE_signed` 两个基础类型编码常量，供后续变量求值时判断基础类型，不改变这里的 DIE 解析流程。

### 了解更多

- Debugging Using DWARF (2012), https://www.scribd.com/document/403070136/Debugging-Using-DWARF-2012
- Types of Declarations, 请参考 DWARF v2 章节3.2.2.1 和 章节3.2.2.2；
- Accessibility of Declarations, 有些语言提供了对对象或者其他实体的访问控制，可以通过指定属性 DW_AT_accessibility 来实现, 可取值 DW_ACCESS_public, DW_ACCESS_private, DW_ACCESS_protected；
- Visualbility of Declarations, 指定声明的可见性，声明是否在其它模块中可见，还是只在当前声明模块中可见，可以通过指定属性 attribute DW_AT_visualbility 来实现, 可取值 DW_VIS_local, DW_VIS_exported, DW_VIS_qualified；
- Virtuality of Declarations, C++提供了虚函数、纯虚函数支持，可以通过指定属性 DW_AT_virtuality 来实现, 可取值 DW_VIRTUALITY_none, DW_VIRTUALITY_virtual, DW_VIRTUALITY_pure_virtual；
- Artificial Entries, 编译器可能希望为那些不是在程序源码中声明的对象或类型添加调试信息条目，举个例子，C++中类成员函数（非静态成员），每个形式参数都有一个形参描述条目，此外还需要多加一个描述隐式传递的this指针；
- Declaration coordinates, 每个描述对象、模块、函数或者类型的DIE（调试信息条目）都会有下面几个属性 DW_AT_decl_file、DW_AT_decl_line、DW_AT_decl_column，这几个属性描述了声明在源文件中出现的位置；

### 本节小结

本文介绍了DWARF中如何描述数据和数据类型。主要内容包括:

- DWARF通过基本类型的组合来构建复杂的数据类型,以适应不同编程语言和平台的需求；
- 使用DW_TAG_base_type及其属性来描述基本数据类型,包括类型名称、编码方式、大小等信息；
- 使用DW_AT_type属性来引用使用到的类型DIE；
- 使用DW_AT_byte_size, DW_AT_bit_size, DW_AT_bit_offset来表示分配的字节数、实际使用的bits数以及偏移量；
- 变量的作用域通过DW_TAG_lexical_block来表示,可以准确描述不同作用域中的同名变量；
- 通过DW_AT_location属性来描述变量的位置信息,它存储了一个位置表达式而不是直接的地址值；

godbgv2 的实现部分补充了 `pkg/dwarf` 从 DIE 到类型模型的路径：

- `pkg/dwarf.Reader` 包装标准库的 `debug/dwarf.Data`，标准库负责 DIE 流和属性解码，godbgv2 负责查询、遍历和类型建模；
- `TypeFromDIE` 按 `Tag` 构造 `BasicType`、`PointerType`、`StructType`、`ArrayType`，`typeOfAttr` 依据 `DW_AT_type` 属性里的 `dwarf.Offset` 取出被引用 DIE 并递归解析；
- `FindType`、`TypeOfEntry` 和 `TypeFromDIE` 分别对应按名称找类型、按变量/参数 DIE 解析类型、把类型 DIE 转成模型三个入口；
- master 后续增加的 `TypeEntries`、`StructFieldOffsets`，以及类型环检测和结构体/数组的直接子条目遍历，不在 ch8.4.1 tag 中，阅读时注意版本。

这种灵活的类型描述机制使得DWARF能够精确地表达各种编程语言中的数据类型，并支持调试器正确地访问和显示变量信息。同时通过位置表达式和作用域的描述,也能准确地定位和区分变量。下一节我们将详细介绍下DW_AT_location位置信息是如何设计的。

### 参考文献

1. DWARF, https://en.wikipedia.org/wiki/DWARF
2. DWARFv1, https://dwarfstd.org/doc/dwarf_1_1_0.pdf
3. DWARFv2, https://dwarfstd.org/doc/dwarf-2.0.0.pdf
4. DWARFv3, https://dwarfstd.org/doc/Dwarf3.pdf
5. DWARFv4, https://dwarfstd.org/doc/DWARF4.pdf
6. DWARFv5, https://dwarfstd.org/doc/DWARF5.pdf
7. DWARFv6 draft, https://dwarfstd.org/languages-v6.html
8. Introduction to the DWARF Debugging Format, https://dwarfstd.org/doc/Debugging-using-DWARF-2012.pdf
9. dwarfviewer, https://github.com/hitzhangjie/dwarfviewer
