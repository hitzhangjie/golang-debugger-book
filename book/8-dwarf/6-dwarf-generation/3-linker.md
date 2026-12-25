## go tool link: 调试信息生成

上一节结束时，编译器把编译单元信息、包级变量和常量、函数 DIE、行号表等内容编码成了 `SDWARF*` 类型的 `LSym`，符号之间用重定位相互引用，还没有最终地址。链接器要做的，是把所有目标文件里的这些符号收集起来，补上链接期才能确定的信息，合并成 `.debug_*` section，最后按需压缩。

`ld.Main` 里与 DWARF 有关的处理分三步：`dwarfGenerateDebugInfo` 在符号名 mangle 之前生成内容，`dwarfGenerateDebugSyms` 在 text 地址分配之后生成布局，`dwarfcompress` 在最后压缩 section。

同一张流程图的下半部分，是 `go tool link` 把各个包的 `*.o` 链接成可执行文件的过程。下面先看链接器这一段，方便把本节要讲的 DWARF 生成，放到合并符号、写出 `.debug_*` 的流程里定位。

<div style="max-width:720px; width:100%; aspect-ratio:170/54.3; overflow:hidden;">
  <img alt="go tool link 链接流程" src="../../7-headto-sym-debugger/assets/how_objfile_created.svg" style="width:100%; height:auto; display:block; margin-top:-95.41%;" />
</div>

### ld.Main()→DWARF 生成三步

file: cmd/link/internal/ld/main.go

```go
func Main(arch *sys.Arch, theArch Arch) {
    ...

    bench.Start("dwarfGenerateDebugInfo")
    dwarfGenerateDebugInfo(ctxt)
    ...

    bench.Start("mangleTypeSym")
    ctxt.mangleTypeSym()
    ...

    bench.Start("textaddress")
    ctxt.textaddress()
    ...

    bench.Start("dwarfGenerateDebugSyms")
    dwarfGenerateDebugSyms(ctxt)
    ...

    bench.Start("dwarfcompress")
    dwarfcompress(ctxt)
    ...
}
```

两个入口的分工见源码注释：

```go
// dwarfGenerateDebugInfo generated debug info entries for all types,
// variables and functions in the program.
// Along with dwarfGenerateDebugSyms they are the two main entry points into
// dwarf generation: dwarfGenerateDebugInfo does all the work that should be
// done before symbol names are mangled while dwarfGenerateDebugSyms does
// all the work that can only be done after addresses have been assigned to
// text symbols.
```

`dwarfGenerateDebugInfo` 要在 `mangleTypeSym` 之前执行：在共享库、插件等构建中，后者会把过长的类型符号名（`type:...`）改写成哈希，而 DWARF 生成还要按原始类型名建立 DIE、写类型引用。`dwarfGenerateDebugSyms` 则要等 `textaddress` 给 text 符号分配地址之后，才能生成行号表、地址范围等依赖地址的内容。

整个流程可以用一张表概括：

| 阶段 | 执行时机 | 主要职责 |
|---|---|---|
| `dwarfGenerateDebugInfo` | 符号名被 mangle 之前 | 初始化 DWARF 上下文；生成类型 DIE；处理编译单元；收集变量和函数信息 |
| `dwarfGenerateDebugSyms` | text 符号地址分配之后 | 生成 `.debug_abbrev`、`.debug_frame`、`.debug_loc`、`.debug_line`、`.debug_ranges`，并写出 `.debug_info` |
| `dwarfcompress` | 所有 section 生成之后 | 按需压缩调试 section |

### ld.Main()→dwarfGenerateDebugInfo()

第一步在 `mangleTypeSym` 之前完成，把 `type:` 类型描述和编译器留下的 `SDWARF*` 符号整理成完整的 DIE 树。主要工作：

- 先建好 DIE 树根和运行时必需的类型（`unsafe.Pointer`、`uintptr`、`internal/abi` 里的描述结构等）；
- 把该包的常量符号（如果有）挂到第一个 CU 的 `unit.Consts`；
- 为 CU 补 `DW_AT_language`、`DW_AT_comp_dir`、`DW_AT_producer`、`DW_AT_go_package_name`。producer 由链接器拼成 `Go cmd/compile <版本>`，编译参数部分来自 8.6.2 的 `producer.*` 符号；包名来自 `packagename.*` 符号，两者都是 `SDWARFCUINFO`；
- 遍历 `unit.Textp`，调 `dwarfVisitFunction`，为函数引用到的类型建 DIE、登记抽象函数、收集地址范围符号；
- 最后扫描所有可达数据符号，把编译器生成的全局变量 DIE（`GetVarDwarfAuxSym`）挂到所属 CU 的 `VarDIEs`，并为 map、slice、chan、string 等合成运行时需要的类型 DIE。

file: cmd/link/internal/ld/dwarf.go

```go
func dwarfGenerateDebugInfo(ctxt *Link) {
    ...
    d := &dwctxt{
        linkctxt: ctxt,
        ldr:      ctxt.loader,
        arch:     ctxt.Arch,
        tmap:     make(map[string]loader.Sym),
        tdmap:    make(map[loader.Sym]loader.Sym),
        rtmap:    make(map[loader.Sym]loader.Sym),
    }
    ...
    for _, lib := range ctxt.Library {
        consts := d.ldr.Lookup(dwarf.ConstInfoPrefix+lib.Pkg, 0)
        for _, unit := range lib.Units {
            // We drop the constants into the first CU.
            if consts != 0 {
                unit.Consts = sym.LoaderSym(consts)
                d.importInfoSymbol(consts)
                consts = 0
            }
            ctxt.compUnits = append(ctxt.compUnits, unit)

            // 补 DW_AT_language、DW_AT_comp_dir、DW_AT_producer、
            // DW_AT_go_package_name 等编译单元属性
            ...

            // Scan all functions in this compilation unit, create
            // DIEs for all referenced types, find all referenced
            // abstract functions, visit range symbols. Note that
            // Textp has been dead-code-eliminated already.
            for _, s := range unit.Textp {
                d.dwarfVisitFunction(loader.Sym(s), unit)
            }
        }
    }

    // Make a pass through all data symbols, looking for those
    // corresponding to reachable, Go-generated, user-visible
    // global variables. For each global of this sort, locate
    // the corresponding compiler-generated DIE symbol and tack
    // it onto the list associated with the unit.
    for idx := loader.Sym(1); idx < loader.Sym(d.ldr.NDef()); idx++ {
        ...
        gt := d.ldr.SymGoType(idx)
        ...
        varDIE := d.ldr.GetVarDwarfAuxSym(idx)
        if varDIE != 0 {
            unit := d.ldr.SymUnit(idx)
            d.defgotype(gt)
            unit.VarDIEs = append(unit.VarDIEs, sym.LoaderSym(varDIE))
        }
    }

    d.synthesizestringtypes(ctxt, dwtypes.Child)
    d.synthesizeslicetypes(ctxt, dwtypes.Child)
    d.synthesizemaptypes(ctxt, dwtypes.Child)
    d.synthesizechantypes(ctxt, dwtypes.Child)
}
```

### ld.Main()→dwarfGenerateDebugSyms()

第二步在 text 地址分配之后执行。`dwarfGenerateDebugSyms` 只是一个包装，真正的工作在 `(*dwctxt).dwarfGenerateDebugSyms()` 里：

1. 写 `.debug_abbrev` 缩写表，计算并按起始地址排序所有编译单元；
2. 为 `.debug_frame`、`.debug_loc`、`.debug_line`、`.debug_ranges`、`.debug_info` 创建 section 符号；
3. 并行生成 `.debug_frame`，并按 CU 并行执行 `dwUnitPortion`；后者调用 `writelines`、`writepcranges`、`collectUnitLocs`、`writeUnitInfo`，把行号表、地址范围、位置列表和 DIE 写成符号；
4. 把各 CU 的符号拼接成输出文件中的 section。

行号表、地址范围这些依赖 text 地址的内容，到这一步才能生成。

file: cmd/link/internal/ld/dwarf.go

```go
// dwarfGenerateDebugSyms constructs debug_line, debug_frame, and
// debug_loc. It also writes out the debug_info section using symbols
// generated in dwarfGenerateDebugInfo2.
func dwarfGenerateDebugSyms(ctxt *Link) {
    if !dwarfEnabled(ctxt) {
        return
    }
    d := &dwctxt{
        linkctxt: ctxt,
        ldr:      ctxt.loader,
        arch:     ctxt.Arch,
        dwmu:     new(sync.Mutex),
    }
    d.dwarfGenerateDebugSyms()
}
```

### ld.Main()→dwarfcompress(*Link)

**section 生成完后，链接器按需压缩调试数据**

`dwarfcompress` 在所有 `.debug_*` section 都生成之后执行。ELF 上它默认用 zlib 压缩，并把 section 标记为 `SHF_COMPRESSED`；通过 `-ldflags=-compressdwarf=false` 可以关闭。压缩后 section 名仍是 `.debug_*`，调试器需要识别 `SHF_COMPRESSED` 并解压，Go 的 `debug/elf` 已经处理了这一层。具体选项、压缩效果和验证方法见 8.5.6。

file: cmd/link/internal/ld/dwarf.go

```go
// dwarfcompress compresses the DWARF sections. Relocations are applied
// on the fly. After this, dwarfp will contain a different (new) set of
// symbols, and sections may have been replaced.
func dwarfcompress(ctxt *Link) {
    ...
}
```

### 本节小结

本节把链接器的 DWARF 处理分成三步：`dwarfGenerateDebugInfo` 在符号名 mangle 前生成类型 DIE、收集各编译单元的变量和函数 DIE；`dwarfGenerateDebugSyms` 在 text 地址分配后生成 `.debug_abbrev`、`.debug_line`、`.debug_frame`、`.debug_loc`、`.debug_ranges`，并把 `.debug_info` 写出；`dwarfcompress` 最后按需压缩 section。到这里，编译器产出 `SDWARF*` 符号、链接器消费并布局的流水线闭合，可执行文件里就有了调试器可以读取的 `.debug_*` section。8.7 会看如何用 Go 标准库把这些数据读出来，第 9 章再基于它们实现自己的符号级调试器。
