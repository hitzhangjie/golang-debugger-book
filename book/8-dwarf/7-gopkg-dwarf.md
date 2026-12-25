## 用Go标准库读取DWARF

前面 8.1–8.5 我们讲的是 DWARF 的数据模型，8.6 看了 Go 工具链怎么生成这些数据。这一节回到调试器开发者的视角，需要了解如何读取这些 DWARF 调试信息。Go 标准库提供了 `debug/dwarf` 包，用于读取和解析 DWARF 调试信息。接下来将介绍 `debug/dwarf` 能读取哪些信息、如何使用，以及是否存在功能上的局限。

### DWARF数据存储

Go 工具链默认会压缩 DWARF 节：早期版本使用 `.zdebug_*` 节名，较新版本统一使用 `.debug_*` 节名，并在 ELF 节头中设置 `SHF_COMPRESSED` 标志。`debug/elf` 与 `debug/dwarf` 已经透明兼容这两种格式的解压缩，调用方无需关心底层细节。`debug/dwarf` 不支持读取 `.debug_frame` 中的调用帧信息（CFI），这部分需要自行实现。

### 数据类型及关系

8.3–8.5 介绍过 DWARF 的数据模型：`.debug_info` 中由 Tag 和 Attr 构成的 DIE 树，以及 `.debug_line` 中按编译单元组织的行号表。`debug/dwarf` 的核心数据结构正是这些概念的直接映射，结合下面的类图，就能看到这些数据在标准库中的对应关系。

package `debug/dwarf` 中的相关重要数据结构如下图所示：

![image-20201206022523363](assets/image-20201206022523363.png)

当我们打开了一个elf.File之后，便可以读取DWARF数据，当我们调用 `file.DWARF()`时便可以返回读取、解析后的DWARF数据（即类图中Data），接下来便是在此基础上进一步读取DWARF中的各类信息，以及与对源码的理解结合起来。

通过Data可以获取一个reader，该reader能够读取并解析.[z]debug_info section的数据，通过这个reader可以遍历DIE（即类图中Entry），每个DIE都由一个Tag和一系列Attr构成。

当我们读取到一个Tag类型为DW_TAG_compile_unit的DIE时，表明当前是一个编译单元，每个编译单元都有一个自己的行号表，通过Data即该DIE，可以得到一个读取.[z]debug_line的LineReader，通过它可以读取行号表中的记录（即类图中LineEntry），它记录了虚拟内存地址、源文件名、行号、列号等的一些对应关系。

### 常用操作及示例

前面大致介绍了标准库提供的支持、局限性，以及标准库的大致使用方式，接下来我们提供几个示例来演示如何读取并解析DWARF调试信息，如何从中提取我们关心的内容。完整可运行的配套示例代码位于 [godwarf_test](https://github.com/hitzhangjie/godwarf_test)。

#### 读取DWARF数据

首先要打开elf文件，然后再读取DWARF相关的多个section数据并解析，go标准库已经帮我们实现了DWARF数据是否压缩、是否需要解压缩的问题。

下面的程序打开一个elf文件并返回解析后的DWARF数据：

```go
import (
    "debug/elf"
    "fmt"
)
func main() {
    if len(os.Args) != 2 {
        fmt.Fprintln(os.Stderr, "usage: go run main.go <prog>")
        os.Exit(1)
    }
    prog := os.Args[1]

    // open elf
    file, err := elf.Open(prog)
    if err != nil {
        panic(err)
    }
  
    // dwarf调试信息遍历
    dw, err := file.DWARF()
    if err != nil {
        panic(err)
    }
    fmt.Println("read dwarf ok")
}
```

运行测试 `go run main.go ../testdata/demo`，程序只是简单地打印一行读取成功的信息，在此基础上我们将实现DWARF数据中各类信息的读取。

#### 读取编译单元信息

当从 ELF 文件拿到 `dwarf.Data` 之后，就可以从中读取感兴趣的数据。在读取之前，需要先理解 DWARF 数据的组织方式，以及 Go 工具链在编译单元划分上的特点。

C/C++ 通常每个源文件对应一个编译单元。Go 则以 package 为单位组织编译单元：一个包内的 Go 源文件合并为一个编译单元，每个汇编文件单独作为一个编译单元。生成调试信息时，每个编译单元对应一个 `DW_TAG_compile_unit` 类型的 DIE，其子 DIE 包含函数、变量等信息。

`rd := dwarf.Data.Reader()`会返回一个reader对象，通过 `rd.Next()`能够让我们遍历ELF文件中所有的DIE，因为所有的编译单元、类型、变量、函数这些都是通过DIE来表示的，我们也就具备了遍历ELF文件中所有编译单元及编译单元中定义的类型、变量、函数的能力。

下面我们先尝试遍历所有的编译单元信息。

```go
package main

import (
    "debug/dwarf"
    "debug/elf"
    "fmt"
    "os"
    "text/tabwriter"
)

func main() {
    ...
    dw, err := file.DWARF()
    ...
  
    err = iterateComplilationUnit(dw)
    if err != nil {
        fmt.Println(err)
    }
}

func iterateComplilationUnit(dw *dwarf.Data) error {
    rd := dw.Reader()

    tw := tabwriter.NewWriter(os.Stdout, 0, 4, 3, ' ', 0)
    fmt.Fprintf(tw, "No.\tTag\tName\tLanguage\tStmtList\tLowPC\tRanges\tOthers\n")
    defer tw.Flush()

    for idx := 0; ; idx++ {
        entry, err := rd.Next()
        if err != nil {
            return fmt.Errorf("iterate entry error: %v", err)
        }
        if entry == nil {
            fmt.Println("iterate entry finished")
            return nil
        }
        if entry.Tag != dwarf.TagCompileUnit {
            continue
        }
        fmt.Fprintf(tw, "%d\t%s\t%v\t%v\t%v\t%v\t%v\n",
            idx,
            entry.Tag.String(), entry.Field[0].Val,
            entry.Field[1].Val, entry.Field[2].Val,
            entry.Field[3].Val, entry.Field[4].Val, )
    }
}
```

执行测试 `go run main.go ../testdata/demo`，程序输出了如下信息：

```bash
 $ go run main.go ../testdata/demo

Tag           Name                      Language   StmtList   LowPC     Ranges   Others
CompileUnit   sync                      22         0          4724928   0
CompileUnit   internal/cpu              22         3626       4198400   32
CompileUnit   internal/cpu              22         4715       4201888   80
CompileUnit   runtime/internal/sys      22         4846       4202336   112
CompileUnit   fmt                       22         5513       4906048   144
CompileUnit   runtime/internal/atomic   22         14330      4202560   176
CompileUnit   strconv                   22         160219     4653184   944
...........   .......                   ..         ......     .......   ...
CompileUnit   syscall                   22         167358     4883104   992
CompileUnit   internal/oserror          22         170142     4882624   1040
CompileUnit   io                        22         170356     4881888   1072
CompileUnit   internal/fmtsort          22         170746     4873280   1104
CompileUnit   sort                      22         171968     4870400   1136    // <= 1个CU，但路径下有多个go文件
CompileUnit   unicode/utf8              22         172957     4676128   1168
CompileUnit   reflect                   22         174048     4767616   1200
CompileUnit   sync/atomic               22         194816     4658240   1248
CompileUnit   sync/atomic               22         195127     4658976   1280
CompileUnit   unicode                   22         195267     4742624   1312
CompileUnit   runtime                   22         195635     4631616   1344
CompileUnit   reflect                   22         195725     4855840   1376
```

这里显示了每个编译单元的信息，如名称、编程语言（22为go语言）、语句列表数量、地址范围。

#### 读取函数定义

DIE描述代码，前面提到了编译单元是tag为DW_TAG_compile_unit的DIE来描述的，读取完该DIE之后，可继续读取编译单元中的函数定义，即tag为DW_TAG_subprogram的一系列DIE。读取了每个函数的同时，函数内部又包含一些局部变量定义等，即tag为DW_TAG_variable的一系列DIE。

它们之间的关系，大致如下所示：

```bash
  DW_TAG_compile_unit
    ...
    DW_TAG_subprogram
      ...
      DW_TAG_variable
        DW_AT_name: "a"
        DW_AT_type: (signature) 0xd681845c 21a14576
        DW_AT_location: ...
    ...
```

这里我们以读取main.main为例，演示下如何读取编译单元中的函数、变量信息。

**main.go**

```go
package main

import (
    "debug/dwarf"
    "debug/elf"
    "fmt"
    "os"
)

func main() {
    ...
    dw, err := file.DWARF()
    ...
  
    err = parseDwarf(dw)
    if err != nil {
        fmt.Println(err)
    }
}

// Variable 函数局部变量信息
type Variable struct {
    Name string
}

// Function 函数信息，包括函数名、定义的源文件、包含的变量
type Function struct {
    Name      string
    DeclFile  string
    Variables []*Variable
}

// CompileUnit 编译单元，包括一系列源文件、函数定义
type CompileUnit struct {
    Source []string
    Funcs  []*Function
}

var compileUnits = []*CompileUnit{}

func parseDwarf(dw *dwarf.Data) error {
    rd := dw.Reader()

    var curCompileUnit *CompileUnit
    var curFunction *Function

    for idx := 0; ; idx++ {
        entry, err := rd.Next()
        if err != nil {
            return fmt.Errorf("iterate entry error: %v", err)
        }
        if entry == nil {
            return nil
        }

        // parse compilation unit
        if entry.Tag == dwarf.TagCompileUnit {
            lrd, err := dw.LineReader(entry)
            if err != nil {
                return err
            }

            cu := &CompileUnit{}
            curCompileUnit = cu
    
            // record the files contained in this compilation unit
            for _, v := range lrd.Files() {
                if v == nil {
                    continue
                }
                cu.Source = append(cu.Source, v.Name)
            }
            compileUnits = append(compileUnits, cu)
        }

        // pare subprogram
        if entry.Tag == dwarf.TagSubprogram {
            fn := &Function{
                Name:     entry.Val(dwarf.AttrName).(string),
                DeclFile: curCompileUnit.Source[entry.Val(dwarf.AttrDeclFile).(int64)-1],
            }
            curFunction = fn
            curCompileUnit.Funcs = append(curCompileUnit.Funcs, fn)

            // 如果是main.main函数，打印一下entry，方便我们印证
            if fn.Name == "main.main" {
                printEntry(entry)
                fmt.Printf("main.main is defined in %s\n", fn.DeclFile)
            }
        }

        // parse variable
        if entry.Tag == dwarf.TagVariable {
            variable := &Variable{
                Name: entry.Val(dwarf.AttrName).(string),
            }
            curFunction.Variables = append(curFunction.Variables, variable)
            // 如果当前变量定义在main.main中，打印一下entry，方便我们印证
            if curFunction.Name == "main.main" {
                printEntry(entry)
            }
        }
    }
    return nil
}

// 打印每个DIE的详细信息，调试使用，方便我们根据具体结构编写代码
func printEntry(entry *dwarf.Entry) {
    fmt.Println("children:", entry.Children)
    fmt.Println("offset:", entry.Offset)
    fmt.Println("tag:", entry.Tag.String())
    for _, f := range entry.Field {
        fmt.Println("attr:", f.Attr, f.Val, f.Class)
    }
}
```

在执行测试之前，我们也说一下用来测试的源程序，注意我们在main.main中定义了一个变量pid。

**testdata/demo.go**

```go
 1  package main
 2  
 3  import "fmt"
 4  import "os"
 5  import "time"
 6  
 7  func init() {
	....
14  }
15  func main() {
16      pid := os.Getpid()
17      for {
18          fmt.Println("main.main pid:", pid)
19          time.Sleep(time.Second * 3)
20      }
21  }

```

执行测试 `go run main.go ../testdata/demo`，程序输出如下信息：

```bash
$ go run main.go ../testdata/demo 
children: true
offset: 324423
tag: Subprogram
attr: Name main.main ClassString
attr: Lowpc 4949376 ClassAddress
attr: Highpc 4949656 ClassAddress
attr: FrameBase [156] ClassExprLoc
attr: DeclFile 2 ClassConstant
attr: External true ClassFlag

main.main is defined in /root/debugger101/testdata/demo.go

children: false
offset: 324457
tag: Variable
attr: Name pid ClassString
attr: DeclLine 16 ClassConstant
attr: Type 221723 ClassReference
attr: Location [145 160 127] ClassExprLoc
```

上面程序中打印了main.main对应的subprogram的详细信息，并展示了main.main是定义在testdata/demo.go这个源文件中（行信息依赖行表，稍后介绍），还展示了main.main中定义的局部变量pid。

遍历编译单元CompileUnit，并从编译单元中依次读取各个函数Subprogram，以及函数中定义的一系列变量Variable的过程，大致可以由上述示例所覆盖。当然我们还要提取更多信息，比如函数定义在源文件中的行号信息、变量在源文件中的行号、列号信息等等。

#### 读取行号表信息

每个编译单元CompileUnit都有自己的行号表信息，当我们从DWARF数据中读取出一个tag类型为DW_TAG_compile_unit的DIE时，就可以尝试去行表.[z]debug_line中读取行号表信息了。这里debug/dwarf也提供了对应的实现，dwarf.LineReader每次从指定编译单元中读取一行行表信息dwarf.LineEntry。

行号表建立的是源文件位置与虚拟地址之间的双向映射。调试器既要根据 `file:line` 找到可以下断点的 PC，也要在程序停住时根据当前 PC 反查出所属函数以及源文件行号。配套示例 `04-line-table` 同时演示这两个方向，完整代码见 [godwarf_test](https://github.com/hitzhangjie/godwarf_test)。

配套示例当前使用的测试程序如下。第 10 行是 `pid := os.Getpid()`，第 13 行是 `time.Sleep(time.Second * 3)`：

**testdata/demo.go**

```go
 1  package main
 2
 3  import (
 4      "fmt"
 5      "os"
 6      "time"
 7  )
 8
 9  func main() {
10      pid := os.Getpid()
11      for {
12          fmt.Println("main.main pid:", pid)
13          time.Sleep(time.Second * 3)
14      }
15  }
```

示例通过命令行参数指定目标 ELF，以及要查找的源文件名后缀和行号；也可以直接给出一个 PC 做反向查找：

```bash
go run main.go <elf-prog> [file-suffix] [line]
go run main.go <elf-prog> --pc <hex-pc>
```

未指定文件和行号时，默认查找 `testdata/demo.go:10`。文件名按后缀匹配，因此不必写编译时记录在 DWARF 里的绝对路径。

我们先把各编译单元的行号表读出来，再按源文件名后缀和行号做正向查找：

```go
type CompileUnit struct {
    Source []string
    Lines  []*dwarf.LineEntry
}

var compileUnits []*CompileUnit

func parseLineTables(dw *dwarf.Data) error {
    rd := dw.Reader()

    for {
        entry, err := rd.Next()
        if err != nil {
            return fmt.Errorf("iterate entry error: %w", err)
        }
        if entry == nil {
            return nil
        }
        if entry.Tag != dwarf.TagCompileUnit {
            continue
        }

        lrd, err := dw.LineReader(entry)
        if err != nil {
            return err
        }
        if lrd == nil {
            continue
        }

        cu := &CompileUnit{}
        for _, f := range lrd.Files() {
            if f != nil {
                cu.Source = append(cu.Source, f.Name)
            }
        }
        for {
            var e dwarf.LineEntry
            err := lrd.Next(&e)
            if err == io.EOF {
                break
            }
            if err != nil {
                return err
            }
            cu.Lines = append(cu.Lines, &e)
        }
        compileUnits = append(compileUnits, cu)
    }
}

// findPC 正向查找：根据源文件名后缀和行号，查找对应的 PC 地址
func findPC(fileSuffix string, lineno int) (uint64, error) {
    for _, cu := range compileUnits {
        for _, e := range cu.Lines {
            if e.File == nil || !strings.HasSuffix(e.File.Name, fileSuffix) {
                continue
            }
            if e.Line != lineno {
                continue
            }
            if !e.IsStmt {
                continue
            }
            return e.Address, nil
        }
    }
    return 0, errors.New("not found")
}
```

这里有两点需要留意。第一，`LineEntry.File` 可能为 `nil`，读取 `e.File.Name` 之前要先做空指针检查。第二，行号表里保存的是编译时的源文件路径，用 `strings.HasSuffix` 按后缀匹配即可，调用方只需传入 `testdata/demo.go` 这样的相对路径。

正向查找得到 PC 之后，示例会拿这个 PC，以及函数体内部的 `pc+1`，继续做反向查找：根据 PC 找回所属函数和源文件行号。`pc+1` 通常落在某条语句的指令区间内部，用来验证反向查找按覆盖区间匹配，PC 位于语句内部时也能回到正确的函数和行号。

```go
func main() {
    // ... 打开 ELF、读取 DWARF、parseLineTables ...

    // 方式一：直接给出一个 PC，做反向查找 pc -> 函数名 + 源文件:行号
    //   go run main.go <elf-prog> --pc <pc>
    if len(os.Args) >= 3 && os.Args[2] == "--pc" {
        pc, err := strconv.ParseUint(strings.TrimPrefix(os.Args[3], "0x"), 16, 64)
        if err != nil {
            panic(err)
        }
        if err := printLocationByPC(dw, pc, ""); err != nil {
            panic(err)
        }
        return
    }

    // 方式二：给出源文件名后缀和行号，做正向查找 file:line -> pc，
    // 再拿查到的 pc 以及函数体内部的 pc+1 做反向查找
    //   go run main.go <elf-prog> [file-suffix] [line]
    targetFile := "testdata/demo.go"
    targetLine := 10
    if len(os.Args) >= 3 {
        targetFile = os.Args[2]
    }
    if len(os.Args) >= 4 {
        n, err := strconv.Atoi(os.Args[3])
        if err != nil {
            panic(err)
        }
        targetLine = n
    }

    pc, err := findPC(targetFile, targetLine)
    if err != nil {
        panic(err)
    }
    fmt.Printf("[file:line -> pc] %s:%d -> %#x\n\n", targetFile, targetLine, pc)

    if err := printLocationByPC(dw, pc, "断点位置"); err != nil {
        panic(err)
    }
    if err := printLocationByPC(dw, pc+1, "pc+1，位于函数体内部"); err != nil {
        panic(err)
    }
}
```

反向查找分成两步：先根据 PC 在 `.debug_info` 中找到覆盖它的函数，再根据 PC 在 `.debug_line` 中找到覆盖它的行号表记录。

**PC -> 所属函数。** 遍历 `.debug_info` 中的 `DW_TAG_subprogram` DIE，判断其地址范围是否覆盖当前 PC。函数的地址范围可能由 `DW_AT_low_pc` + `DW_AT_high_pc` 描述，也可能由 `DW_AT_ranges` 描述（函数被拆成多个不连续的区间时）。并且 `DW_AT_high_pc` 既可能是绝对地址（`ClassAddress`），也可能是相对 `DW_AT_low_pc` 的偏移量（`ClassConstant`）。直接调用标准库的 `dw.Ranges(entry)`，它会把这些情况统一转换成 `[][2]uint64` 形式的 `[low, high)` 区间，只需判断 `r[0] <= pc && pc < r[1]` 即可。

如果 PC 落在某个内联函数（`DW_TAG_inlined_subroutine`）中，示例会优先返回最内层的内联函数。内联函数实例自身可能没有 `DW_AT_name`，这时通过 `DW_AT_abstract_origin` 找到其抽象定义，再读取名字。

```go
// findFuncByPC 遍历 .debug_info 中的 DW_TAG_subprogram，找出地址范围覆盖 pc 的函数。
// 地址范围交给 dw.Ranges(entry) 统一处理：它同时覆盖
// DW_AT_low_pc/DW_AT_high_pc（high_pc 可以是绝对地址或相对偏移）以及 DW_AT_ranges。
func findFuncByPC(dw *dwarf.Data, pc uint64) (string, [][2]uint64, error) {
    rd := dw.Reader()

    var (
        funcName   string
        funcRanges [][2]uint64
        inlineName string
        inlineRngs [][2]uint64
        inlineSize = ^uint64(0)
    )

    for {
        entry, err := rd.Next()
        if err != nil {
            return "", nil, fmt.Errorf("iterate entry error: %w", err)
        }
        if entry == nil {
            break
        }
        if entry.Tag != dwarf.TagSubprogram && entry.Tag != dwarf.TagInlinedSubroutine {
            continue
        }

        ranges, err := dw.Ranges(entry)
        if err != nil {
            return "", nil, err
        }
        for _, r := range ranges {
            if !(r[0] <= pc && pc < r[1]) {
                continue
            }
            if entry.Tag == dwarf.TagSubprogram {
                funcName, _ = entry.Val(dwarf.AttrName).(string)
                funcRanges = ranges
            } else if size := r[1] - r[0]; size < inlineSize {
                inlineName = entryName(dw, entry)
                inlineRngs = ranges
                inlineSize = size
            }
            break
        }
    }

    if inlineName != "" {
        return inlineName + " (inlined into " + funcName + ")", inlineRngs, nil
    }
    if funcName != "" {
        return funcName, funcRanges, nil
    }
    return "", nil, fmt.Errorf("no function covers pc %#x", pc)
}

// entryName 读取 DIE 的 DW_AT_name；内联函数实例自身可能没有名字，
// 这时通过 DW_AT_abstract_origin 找到其抽象定义，再读取名字
func entryName(dw *dwarf.Data, entry *dwarf.Entry) string {
    if name, ok := entry.Val(dwarf.AttrName).(string); ok {
        return name
    }
    off, ok := entry.Val(dwarf.AttrAbstractOrigin).(dwarf.Offset)
    if !ok {
        return "<unknown>"
    }
    rd := dw.Reader()
    rd.Seek(off)
    origin, err := rd.Next()
    if err != nil || origin == nil {
        return "<unknown>"
    }
    if name, ok := origin.Val(dwarf.AttrName).(string); ok {
        return name
    }
    return "<unknown>"
}
```

**PC -> 源文件:行号。** 行号表中的每条记录描述的是从 `e.Address` 开始的一段地址范围，直到同一序列中下一条记录的地址为止。序列以 `EndSequence` 记录结束，其地址为该序列的结束地址，不包含在序列内。一行源码通常对应多条指令，所以 PC 不一定正好等于某条记录的 `e.Address`，不能用 `e.Address == pc` 来匹配，而应找出满足 `e.Address <= pc`、并且离 PC 最近的、非 `EndSequence` 的记录。

标准库的 `LineReader.SeekPC(pc, &entry)` 做的也是同样的事情，但它每次只能在一个编译单元的行号表中查找。示例已经把所有行号表读到了 `cu.Lines` 中，直接遍历即可。

```go
// findLineByPC 反向查找：根据 PC 在行号表中查找对应的源文件和行号。
func findLineByPC(pc uint64) (file string, line int, start uint64, err error) {
    for _, cu := range compileUnits {
        var best *dwarf.LineEntry
        for _, e := range cu.Lines {
            if e.EndSequence {
                // 一个序列结束：如果 pc 落在 best 与序列结束地址之间，best 就是答案
                if best != nil && pc < e.Address {
                    if best.File == nil {
                        return "", 0, 0, errors.New("line entry has no file")
                    }
                    return best.File.Name, best.Line, best.Address, nil
                }
                best = nil
                continue
            }
            if e.Address <= pc {
                best = e
            }
        }
    }
    return "", 0, 0, fmt.Errorf("no line entry covers pc %#x", pc)
}

// printLocationByPC 反向查找：根据 PC 查找所属函数以及源文件:行号。
// 函数名从 .debug_info 的 DW_TAG_subprogram 读取，行号从 .debug_line 读取。
// .gopclntab 是 Go runtime 的私有格式，调试器不走这条路。
// .debug_frame 的 FDE 虽有 [initial_location, initial_location+address_range)，
// 但不保存函数名，也不指向 .debug_info 中的 DIE；FDE 只用于栈展开。
func printLocationByPC(dw *dwarf.Data, pc uint64, note string) error {
    if note != "" {
        note = "（" + note + "）"
    }
    fmt.Printf("[pc -> func + file:line] pc=%#x%s\n", pc, note)

    fn, ranges, err := findFuncByPC(dw, pc)
    if err != nil {
        return err
    }
    var parts []string
    for _, r := range ranges {
        parts = append(parts, fmt.Sprintf("[%#x, %#x)", r[0], r[1]))
    }
    fmt.Printf("  func: %s %s\n", fn, strings.Join(parts, " "))

    file, line, start, err := findLineByPC(pc)
    if err != nil {
        return err
    }
    fmt.Printf("  line: %s:%d (行号表记录起始地址 %#x)\n\n", file, line, start)
    return nil
}
```

执行默认的正向查找，再对查到的 PC 以及 `pc+1` 做反向查找：

```bash
$ go run main.go ../testdata/demo

[file:line -> pc] testdata/demo.go:10 -> 0x4bce32

[pc -> func + file:line] pc=0x4bce32（断点位置）
  func: main.main [0x4bce20, 0x4bcf05)
  line: /Users/zhangjie/hitzhangjie/godwarf_test/testdata/demo.go:10 (行号表记录起始地址 0x4bce32)

[pc -> func + file:line] pc=0x4bce33（pc+1，位于函数体内部）
  func: main.main [0x4bce20, 0x4bcf05)
  line: /Users/zhangjie/hitzhangjie/godwarf_test/testdata/demo.go:10 (行号表记录起始地址 0x4bce32)
```

`0x4bce32` 正好是第 10 行对应行号表记录的起始地址；`0x4bce33` 落在这条语句的指令区间内部，反向查找仍然回到 `main.main` 和 `testdata/demo.go:10`。输出里的源文件路径是编译时写入 DWARF 的绝对路径，不同机器上会不一样，读者对照时看路径后缀和行号即可。PC 的具体数值也会随 Go 版本、编译环境变化，应以自己机器上的实际输出为准。

也可以直接给出一个位于函数体内部的 PC。例如下面这个地址落在第 13 行对应语句的指令区间内部，行号表记录的起始地址是 `0x4bcee6`：

```bash
$ go run main.go ../testdata/demo --pc 0x4bcee8

[pc -> func + file:line] pc=0x4bcee8
  func: main.main [0x4bce20, 0x4bcf05)
  line: /Users/zhangjie/hitzhangjie/godwarf_test/testdata/demo.go:13 (行号表记录起始地址 0x4bcee6)
```

到这里，源文件位置和虚拟地址之间的双向转换就都能做了。接下来需要把两件容易混淆的事情说清楚：为什么不用 `.gopclntab` 查函数名，以及 `.debug_frame` 里的 FDE 和 `.debug_info` 各自负责什么。

Go 程序里其实还有一份 `.gopclntab`，Go runtime 用它打印 panic 调用栈、配合 GC 等内部工作。它是 Go 特有的私有格式，会随 Go 版本变化，并且只适用于 Go 程序。我们的调试器明确不走 `.gopclntab` 这条路，统一使用标准 DWARF（`.debug_info` + `.debug_line`）完成符号化。

读者也可能会问：`.debug_frame` 里的 FDE 同样带有地址范围 `[initial_location, initial_location + address_range)`，这个范围确实能覆盖函数体内部的 PC，因此根据 PC 可以找到对应的 FDE，并拿到函数入口地址 `initial_location`。不过，FDE 本身既不保存函数名，也不保存指向 `.debug_info` 中对应 DIE 的偏移。找到 FDE 之后，手里仍然只是一个地址；要得到函数名，最终还是得拿这个地址去查 `.debug_info` 中的 `DW_TAG_subprogram`。另外，内联函数（`DW_TAG_inlined_subroutine`）与外层函数共用同一个 FDE，只看 FDE 只能看到外层函数，看不到被内联进去的函数。

因此二者分工明确：`.debug_frame`（FDE）只负责展开调用栈，按当前 PC 找到对应的 FDE，计算出 CFA，并恢复每一层栈帧的返回 PC，逐层向上回溯；拿到每一层的 PC 之后，再统一交给 `.debug_info` + `.debug_line`，把 PC 翻译成函数名 + 源文件:行号。符号化这件事，由 `.debug_info` 和 `.debug_line` 完成。

#### 读取调用栈信息

调用栈展开依赖 `.debug_frame` 中的调用帧信息（CFI）。`debug/dwarf` 不支持读取这一节，需要自行实现。我们将在后续章节中解释如何读取、解析并应用这些信息。如前所述，FDE 解决的是“如何从当前 PC 展开到上一层栈帧”；每一层 PC 对应哪一个函数、哪一行源码，仍然要回到 `.debug_info` 和 `.debug_line` 去查。

### 本节小结

本节介绍了go标准库debug/dwarf的设计以及应用，举了几个读取DWARF数据并解析编译单元、函数定义、变量、行号表信息相关的示例。行号表示例进一步演示了 `file:line -> pc` 的正向查找，以及 `pc -> 所属函数 + 源文件:行号` 的反向查找：函数名来自 `.debug_info` 中覆盖该 PC 的 `DW_TAG_subprogram`（地址范围用 `dw.Ranges` 统一处理），源文件行号来自 `.debug_line` 中覆盖该 PC 的行号表记录。调试器做符号化时统一走标准 DWARF，不使用 Go 私有的 `.gopclntab`；`.debug_frame` 中的 FDE 只负责栈展开。

标准库能读 `.debug_info`、`.debug_line`，但读不了 `.debug_frame`，也没有提供类型、变量、函数这些更高层的查询接口。这正是 8.8 要比较标准库和 delve、并说明 godbgv2 为什么自研的原因，也是第9章实现符号层时要自己补上的部分。如果你对 DIE、Tag、Attribute、行号表这些概念还不熟，可以回到 8.3–8.5 再看一遍。

### 参考内容

1. How to Fool Analysis Tools, https://tuanlinh.gitbook.io/ctf/golang-function-name-obfuscation-how-to-fool-analysis-tools
2. Go 1.2 Runtime Symbol Information, Russ Cox, https://docs.google.com/document/d/1lyPIbmsYbXnpNj57a261hgOYVpNRcgydurVQIyZOz_o/pub
3. Some notes on the structure of Go Binaries, https://utcc.utoronto.ca/~cks/space/blog/programming/GoBinaryStructureNotes
4. Buiding a better Go Linker, Austin Clements, https://docs.google.com/document/d/1D13QhciikbdLtaI67U6Ble5d_1nsI4befEd6_k1z91U/view
5. Time for Some Function Recovery, https://www.mdeditor.tw/pl/2DRS/zh-hk
