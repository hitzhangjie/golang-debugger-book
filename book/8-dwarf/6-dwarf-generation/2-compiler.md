## go tool compile: DWARF调试信息生成

编译器按包编译。每编译一个包，它在生成机器指令的同时，把将来调试器要用的信息编码成一个个 `LSym`：编译单元信息、包级变量和常量、每个函数的 DIE、行号表，最后还有跨包内联变量的修正。这些符号的类型是 `SDWARF*`，而不是最终的 `.debug_*` section——把它们合并、补地址、排布成 section 是链接器的事（8.6.3）。本节沿着 `gc.Main()` 的调度流程，看编译器依次做了哪几件事、每一步产出了什么符号。

第7章 7.3 画过一张从 `go tool compile` 到 `go tool link` 的整体流程图。下面先看其中编译器这一段，方便把本节要讲的 DWARF 生成，放到 `*.go` 编译成 `*.o` 的流程里定位。

<div style="max-width:720px; width:100%; aspect-ratio:170/160.5; overflow:hidden;">
  <img alt="go tool compile 编译流程" src="../../7-headto-sym-debugger/assets/how_objfile_created.svg" style="width:100%; height:auto; display:block;" />
</div>

### gc.Main()→dwarfgen.RecordFlags()

**把影响构建结果的编译参数记录进 DWARF，方便调试器查看 tracee 的构建配置**

这个函数的主要目的是将编译器的命令行参数记录到 DWARF 调试信息中。DWARF 是一种调试信息格式，用于帮助调试器理解程序的内部结构。具体来说：
1. 函数接收一系列标志名称作为参数，这些标志是编译器命令行参数
2. 对于每个标志，函数会：
    - 检查标志是否存在
    - 检查标志值是否与默认值不同（如果相同则跳过）
    - 根据标志类型（布尔型、计数型或普通型）以不同格式记录到缓冲区中
3. 特殊处理：
    - 对于布尔型标志（如 -race），如果值为 true，只记录标志名
    - 对于计数型标志（如 -l），如果值为 1，只记录标志名
    - 对于取值为 false 的布尔标志和普通标志，记录标志名和值（如 -dwarf=false）
4. 如果缓冲区非空，最后这些参数会被存储在一个特殊的符号中：
    - 符号名格式为 dwarf.CUInfoPrefix + "producer." + base.Ctxt.Pkgpath
    - 符号类型设置为 objabi.SDWARFCUINFO（表示这是编译单元信息）
    - 允许重复（因为测试时可能会链接多个 main 包）
    - 将参数信息存储在符号的数据中
这样做的目的是让调试器能够知道程序是如何被编译的，这对于调试和问题诊断很有帮助。比如，如果程序是用 -race 编译的，调试器就能知道这是一个竞态检测版本的程序。
开启 DWARF 时，链接器会把这些内容拼进编译单元的 `DW_AT_producer` 属性，用 `readelf --debug-dump=info` 就能看到。这些信息可以帮助开发者更好地理解程序的编译环境和配置。

> `RecordFlags` 的源码见 `cmd/compile/internal/dwarfgen/dwarf.go`（go1.24）。

### gc.Main()→DWARF 相关开关设置

**根据 `-dwarf` 等参数决定是否生成 DWARF，并设置编译器侧的 `DebugInfo`、`GenAbstractFunc`、`DwFixups`**

- `DebugInfo`：为每个函数提供作用域树和内联调用信息；
- `GenAbstractFunc`：补写缺失的抽象函数 DIE；
- `DwFixups`：修正跨包内联引用。

```go
if base.Flag.Dwarf {
    base.Ctxt.DebugInfo = dwarfgen.Info
    base.Ctxt.GenAbstractFunc = dwarfgen.AbstractFunc
    base.Ctxt.DwFixups = obj.NewDwarfFixupTable(base.Ctxt)
} else {
    // turn off inline generation if no dwarf at all
    base.Flag.GenDwarfInl = 0
    base.Ctxt.Flag_locationlists = false
}
if base.Ctxt.Flag_locationlists && len(base.Ctxt.Arch.DWARFRegisters) == 0 {
    log.Fatalf("location lists requested but register mapping not available on %v", base.Ctxt.Arch.Name)
}
// ...
if base.Flag.Dwarf {
    dwarf.EnableLogging(base.Debug.DwarfInl != 0)
}
```

### gc.Main()→dwarfgen.RecordPackageName()

**记录当前包的包名：生成一个 `SDWARFCUINFO` 符号，符号内容是 `types.LocalPkg.Name`**

```go
// RecordPackageName records the name of the package being
// compiled, so that the linker can save it in the compile unit's DIE.
func RecordPackageName() {
    s := base.Ctxt.Lookup(dwarf.CUInfoPrefix + "packagename." + base.Ctxt.Pkgpath)
    s.Type = objabi.SDWARFCUINFO
    // Sometimes (for example when building tests) we can link
    // together two package main archives. So allow dups.
    s.Set(obj.AttrDuplicateOK, true)
    base.Ctxt.Data = append(base.Ctxt.Data, s)
    s.P = []byte(types.LocalPkg.Name)
}
```

### gc.Main()→dumpGlobal(n)/dumpGlobalConst(n)

**把当前包的全局变量、常量登记成 DWARF 符号**

下面按调用顺序摘录了 `cmd/compile/internal/gc/main.go`、`cmd/compile/internal/gc/obj.go`、`cmd/internal/obj/dwarf.go`、`cmd/internal/dwarf/dwarf.go` 中的相关代码。

```go
for nextFunc, nextExtern := 0, 0; ; {
        ...
        if nextExtern < len(typecheck.Target.Externs) {
            switch n := typecheck.Target.Externs[nextExtern]; n.Op() {
            case ir.ONAME:
                dumpGlobal(n)
            case ir.OLITERAL:
                dumpGlobalConst(n)
            ...
            }
            nextExtern++
            continue
        }
        ...
}

func dumpGlobal(n *ir.Name) {
    ...
    if n.Class == ir.PFUNC { return }
    if n.Sym().Pkg != types.LocalPkg { return }
    ...
    base.Ctxt.DwarfGlobal(types.TypeSymName(n.Type()), n.Linksym())
}

// DwarfGlobal creates a link symbol containing a DWARF entry for
// a global variable.
func (ctxt *Link) DwarfGlobal(typename string, varSym *LSym) {
    myimportpath := ctxt.Pkgpath
    if myimportpath == "" || varSym.Local() {
        return
    }
    varname := varSym.Name
    dieSym := &LSym{
        Type: objabi.SDWARFVAR,
    }
    varSym.NewVarInfo().dwarfInfoSym = dieSym
    ctxt.Data = append(ctxt.Data, dieSym)
    typeSym := ctxt.Lookup(dwarf.InfoPrefix + typename)
    dwarf.PutGlobal(dwCtxt{ctxt}, dieSym, typeSym, varSym, varname)
}

// PutGlobal writes a DIE for a global variable.
func PutGlobal(ctxt Context, info, typ, gvar Sym, name string) {
    Uleb128put(ctxt, info, DW_ABRV_VARIABLE)
    putattr(ctxt, info, DW_ABRV_VARIABLE, DW_FORM_string, DW_CLS_STRING, int64(len(name)), name)
    putattr(ctxt, info, DW_ABRV_VARIABLE, DW_FORM_block1, DW_CLS_ADDRESS, 0, gvar)
    putattr(ctxt, info, DW_ABRV_VARIABLE, DW_FORM_ref_addr, DW_CLS_REFERENCE, 0, typ)
    putattr(ctxt, info, DW_ABRV_VARIABLE, DW_FORM_flag, DW_CLS_FLAG, 1, nil)
}

func dumpGlobalConst(n *ir.Name) {
    ...
    base.Ctxt.DwarfIntConst(n.Sym().Name, types.TypeSymName(t), ir.IntVal(t, v))
}

// DwarfIntConst creates a link symbol for an integer constant with the
// given name, type and value.
func (ctxt *Link) DwarfIntConst(name, typename string, val int64) {
    myimportpath := ctxt.Pkgpath
    if myimportpath == "" {
        return
    }
    s := ctxt.LookupInit(dwarf.ConstInfoPrefix+myimportpath, func(s *LSym) {
        s.Type = objabi.SDWARFCONST
        ctxt.Data = append(ctxt.Data, s)
    })
    dwarf.PutIntConst(dwCtxt{ctxt}, s, ctxt.Lookup(dwarf.InfoPrefix+typename), myimportpath+"."+name, val)
}

// PutIntConst writes a DIE for an integer constant
func PutIntConst(ctxt Context, info, typ Sym, name string, val int64) {
    Uleb128put(ctxt, info, DW_ABRV_INT_CONSTANT)
    putattr(ctxt, info, DW_ABRV_INT_CONSTANT, DW_FORM_string, DW_CLS_STRING, int64(len(name)), name)
    putattr(ctxt, info, DW_ABRV_INT_CONSTANT, DW_FORM_ref_addr, DW_CLS_REFERENCE, 0, typ)
    putattr(ctxt, info, DW_ABRV_INT_CONSTANT, DW_FORM_sdata, DW_CLS_CONSTANT, val, nil)
}
```

### gc.Main()→enqueueFunc(f)+compilequeue

```
gc.Main()
   \-> enqueueFunc
   \-> compileFunctions
         \-> ssagen.Compile
               \-> genssa
               \-> (*Progs).Flush
                     \-> obj.Flushplist
                           \-> (*Link).populateDWARF
```

OK，详细展开看看。`Main` 摘自 `cmd/compile/internal/gc/main.go`（go1.24，package gc）；下面只摘核心调度循环：

```go
func Main(archInit func(*ssagen.ArchInfo)) {
    ...
    for nextFunc, nextExtern := 0, 0; ; {
        ...
        if nextFunc < len(typecheck.Target.Funcs) {
            enqueueFunc(typecheck.Target.Funcs[nextFunc])
            nextFunc++
            continue
        }
  
        // The SSA backend supports using multiple goroutines, so keep it
        // as late as possible to maximize how much work we can batch and
        // process concurrently.
        if len(compilequeue) != 0 {
            compileFunctions(profile)
            continue
        }

        // Finalize DWARF inline routine DIEs, then explicitly turn off
        // further DWARF inlining generation to avoid problems with
        // generated method wrappers.
        //
        // Note: The DWARF fixup code for inlined calls currently doesn't
        // allow multiple invocations, so we intentionally run it just
        // once after everything else. Worst case, some generated
        // functions have slightly larger DWARF DIEs.
        if base.Ctxt.DwFixups != nil {
            base.Ctxt.DwFixups.Finalize(base.Ctxt.Pkgpath, base.Debug.DwarfInl != 0)
            base.Ctxt.DwFixups = nil
            base.Flag.GenDwarfInl = 0
            continue // may have called reflectdata.TypeLinksym (#62156)
        }
        ...
    }
}

// 对 fn 及其闭包逐个做编译前处理，然后把 fn 加入 compilequeue
func enqueueFunc(fn *ir.Func) {
    todo := []*ir.Func{fn}
    for len(todo) > 0 {
        next := todo[len(todo)-1]
        todo = todo[:len(todo)-1]

        prepareFunc(next)
        todo = append(todo, next.Closures...)
    }
    ...

    // Enqueue just fn itself. compileFunctions will handle
    // scheduling compilation of its closures after it's done.
    compilequeue = append(compilequeue, fn)
}

// compileFunctions compiles all functions in compilequeue.
// It fans out nBackendWorkers to do the work
// and waits for them to complete.
func compileFunctions(profile *pgoir.Profile) {
    ...
    var compile func([]*ir.Func)
    compile = func(fns []*ir.Func) {
        for _, fn := range fns {
            fn := fn
            queue(func(worker int) {
                ssagen.Compile(fn, worker, profile)
                compile(fn.Closures)
            })
        }
    }
    ...
    compile(compilequeue)
}

// Compile builds an SSA backend function,
// uses it to generate a plist,
// and flushes that plist to machine code.
// worker indicates which of the backend workers is doing the processing.
func Compile(fn *ir.Func, worker int, profile *pgoir.Profile) {
    f := buildssa(fn, worker, inline.IsPgoHotFunc(fn, profile) || inline.HasPgoHotInline(fn))
    ...
    pp := objw.NewProgs(fn, worker)
    defer pp.Free()
    genssa(f, pp)
    ...
    pp.Flush() // assemble, fill in boilerplate, etc.
    ...
}

// Flush converts from pp to machine code.
func (pp *Progs) Flush() {
    plist := &obj.Plist{Firstpc: pp.Text, Curfn: pp.CurFunc}
    obj.Flushplist(base.Ctxt, plist, pp.NewProg)
}

func Flushplist(ctxt *Link, plist *Plist, newprog ProgAlloc) {
    ...
    ctxt.populateDWARF(plist.Curfn, s)
    ...
}

// populateDWARF fills in the DWARF Debugging Information Entries for
// TEXT symbol 's'. The various DWARF symbols must already have been
// initialized in InitTextSym.
func (ctxt *Link) populateDWARF(curfn Func, s *LSym) {
    // see more details below
    ...
}
```

### (*Link).populateDWARF(Func, *LSym)

这是编译器为单个函数生成 DWARF 的入口，每个函数编译完都会走一次。

file: cmd/internal/obj/dwarf.go

```go
// populateDWARF fills in the DWARF Debugging Information Entries for
// TEXT symbol 's'. The various DWARF symbols must already have been
// initialized in InitTextSym.
func (ctxt *Link) populateDWARF(curfn Func, s *LSym) {
    ...
    info, loc, ranges, absfunc, lines := ctxt.dwarfSym(s)
    ...
    var scopes []dwarf.Scope
    var inlcalls dwarf.InlCalls
    if ctxt.DebugInfo != nil {
        scopes, inlcalls = ctxt.DebugInfo(ctxt, s, info, curfn)
    }
    var err error
    dwctxt := dwCtxt{ctxt}
    startPos := ctxt.InnermostPos(textPos(s))
    ...
    fnstate := &dwarf.FnState{
        Name:          s.Name,
        Info:          info,
        Loc:           loc,
        Ranges:        ranges,
        Absfn:         absfunc,
        StartPC:       s,
        Size:          s.Size,
        StartPos:      startPos,
        External:      !s.Static(),
        Scopes:        scopes,
        InlCalls:      inlcalls,
        UseBASEntries: ctxt.UseBASEntries,
    }
    if absfunc != nil {
        err = dwarf.PutAbstractFunc(dwctxt, fnstate)
        if err != nil {
            ctxt.Diag("emitting DWARF for %s failed: %v", s.Name, err)
        }
        err = dwarf.PutConcreteFunc(dwctxt, fnstate, s.Wrapper())
    } else {
        err = dwarf.PutDefaultFunc(dwctxt, fnstate, s.Wrapper())
    }
    if err != nil {
        ctxt.Diag("emitting DWARF for %s failed: %v", s.Name, err)
    }
    // Fill in the debug lines symbol.
    ctxt.generateDebugLinesSymbol(s, lines)
}
```

file: cmd/internal/dwarf/dwarf.go

```go
// 下面是 populateDWARF 往下调用的主要环节，只列调用关系，签名从简。
func PutAbstractFunc(ctxt Context, s *FnState) error {...}
func putAbstractVar(...)
func putattr(...)
...
// 写具体函数实例的 DIE
func PutConcreteFunc(ctxt Context, s *FnState, isWrapper bool) error {...}
func PutDefaultFunc(ctxt Context, s *FnState, isWrapper bool) error {...}
func concreteVar(...)
func inlinedVarTable(...)
...
// 写函数体中的作用域、参数和局部变量
func putPrunedScopes(...)
func putscope(...)
func putparamtypes(...)
...
func putInlinedFunc(...)
...
func Uleb128put(...)
```

行号表由 `cmd/internal/obj/dwarf.go` 的 `generateDebugLinesSymbol` 生成，`putpclcdelta` 负责把 PC 和行号的增量编码进去。

### gc.Main()→ foreach func → (*DwarfFixupTable).Finalize()

**收尾：补写跨包内联引用的抽象 DIE，再应用挂起的修正**

所有函数编译完后，`gc.Main` 调用一次 `DwFixups.Finalize`。前面生成函数 DIE 时，如果引用了某个内联函数的局部变量，而该函数定义在别的包、抽象 DIE 还没生成，就会先登记一个 fixup。`Finalize` 收集这些待处理的函数，按符号名排序后逐个补写抽象函数 DIE，再统一应用修正。它只运行一次，所以 `gc.Main` 在调用后立刻把 `DwFixups` 置空、关闭后续内联 DWARF 生成，避免包装方法等生成的函数再次触发不支持的多次修正。

file: cmd/internal/obj/dwarf.go

```go
// Called after all functions have been compiled; the main job of this
// function is to identify cases where there are outstanding fixups.
// This scenario crops up when we have references to variables of an
// inlined routine, but that routine is defined in some other package.
// This helper walks through and locate these fixups, then invokes a
// helper to create an abstract subprogram DIE for each one.
func (ft *DwarfFixupTable) Finalize(myimportpath string, trace bool) {
    ...
    // Collect up the keys from the precursor map, then sort the
    // resulting list (don't want to rely on map ordering here).
    fns := make([]*LSym, len(ft.precursor))
    idx := 0
    for fn := range ft.precursor {
        fns[idx] = fn
        idx++
    }
    slices.SortFunc(fns, func(a, b *LSym) int {
        return strings.Compare(a.Name, b.Name)
    })
    ...

    // Generate any missing abstract functions.
    for _, s := range fns {
        absfn := ft.AbsFuncDwarfSym(s)
        slot, found := ft.symtab[absfn]
        if !found || !ft.svec[slot].defseen {
            ft.ctxt.GenAbstractFunc(s)
        }
    }

    // Apply fixups.
    for _, s := range fns {
        absfn := ft.AbsFuncDwarfSym(s)
        slot, found := ft.symtab[absfn]
        if !found {
            ft.ctxt.Diag("internal error: DwarfFixupTable.Finalize orphan abstract function for %v", s)
        } else {
            ft.processFixups(slot, s)
        }
    }
}
```

### DWARF数据最终记录在哪里了？

OK, 先说结论：编译器把待生成的程序构造（变量定义、常量定义、函数定义等）表示为 `link.LSym`，并把符号类型 `link.LSym.Type` 设成对应的 `SDWARF*` 类型。一个构造可能对应多个符号，比如函数除了 DIE 符号，还有地址范围、位置列表和行号表符号。DWARF 编码数据按标准和 Go 工具链内部的约定写入 `link.LSym.P`。类型定义不在这条路径上：编译器留下的是 `type:` 运行时类型描述，由链接器据此生成类型 DIE。

file: cmd/internal/obj/link.go

```go
// An LSym is the sort of symbol that is written to an object file.
// It represents Go symbols in a flat pkg+"."+name namespace.
type LSym struct {
    Name string
    Type objabi.SymKind // <= 编译器把符号类型标成 SDWARF*
                        //    1) 链接器会把这些符号统一生成到 .debug_* section
                        //    2) 所有 DWARF 信息都通过 LSym 记录吗？可以这么说，
                        //       链接器负责整合、再加工，再生成到 .debug_* section
    Attribute

    Size   int64
    Gotype *LSym
    P      []byte       // <= DWARF编码数据会记录在这里
    R      []Reloc

    Extra *interface{} // *FuncInfo, *VarInfo, *FileInfo, or *TypeInfo, if present

    Pkg    string
    PkgIdx int32
    SymIdx int32
}
```

file: cmd/internal/obj/dwarf.go（DwarfAbstractFunc）、cmd/internal/dwarf/dwarf.go（PutAbstractFunc、Uleb128put）

```go
func (ctxt *Link) DwarfAbstractFunc(curfn Func, s *LSym) {
    ...
    if err := dwarf.PutAbstractFunc(dwctxt, &fnstate); err != nil {
        ctxt.Diag("emitting DWARF for %s failed: %v", s.Name, err)
    }
}

// Emit DWARF attributes and child DIEs for an 'abstract' subprogram.
// The abstract subprogram DIE for a function contains its
// location-independent attributes (name, type, etc). Other instances
// of the function (any inlined copy of it, or the single out-of-line
// 'concrete' instance) will contain a pointer back to this abstract
// DIE (as a space-saving measure, so that name/type etc doesn't have
// to be repeated for each inlined copy).
func PutAbstractFunc(ctxt Context, s *FnState) error {
    if logDwarf {
        ctxt.Logf("PutAbstractFunc(%v)\n", s.Absfn)
    }

    abbrev := DW_ABRV_FUNCTION_ABSTRACT
    Uleb128put(ctxt, s.Absfn, int64(abbrev))
    ...
}

// Uleb128put appends v to s using DWARF's unsigned LEB128 encoding.
func Uleb128put(ctxt Context, s Sym, v int64) {
    b := sevenBitU(v)
    if b == nil {
        var encbuf [20]byte
        b = AppendUleb128(encbuf[:0], uint64(v))
    }
    ctxt.AddBytes(s, b)
}
```

file: cmd/internal/dwarf/dwarf.go（Context）、cmd/internal/obj/dwarf.go（dwCtxt.AddBytes）

```go
// A Context specifies how to add data to a Sym.
type Context interface {
    PtrSize() int
    Size(s Sym) int64
    AddInt(s Sym, size int, i int64)
    AddBytes(s Sym, b []byte)
    AddAddress(s Sym, t interface{}, ofs int64)
    AddCURelativeAddress(s Sym, t interface{}, ofs int64)
    AddSectionOffset(s Sym, size int, t interface{}, ofs int64)
    AddDWARFAddrSectionOffset(s Sym, t interface{}, ofs int64)
    CurrentOffset(s Sym) int64
    RecordDclReference(from Sym, to Sym, dclIdx int, inlIndex int)
    RecordChildDieOffsets(s Sym, vars []*Var, offsets []int32)
    AddString(s Sym, v string)
    Logf(format string, args ...interface{})
}

func (c dwCtxt) AddBytes(s dwarf.Sym, b []byte) {
    ls := s.(*LSym)
    ls.WriteBytes(c.Link, ls.Size, b)
}
```

file: cmd/internal/obj/data.go

```go
// WriteBytes writes a slice of bytes into s at offset off.
func (s *LSym) WriteBytes(ctxt *Link, off int64, b []byte) int64 {
    s.prepwrite(ctxt, off, len(b))
    copy(s.P[off:], b)
    return off + int64(len(b))
}
```

把上面各步骤的产物汇总一下（类型名取自 `objabi.SymKind`）：

| 符号类型 | 生成位置 | 内容 | 链接器用途 |
|---|---|---|---|
| `SDWARFCUINFO` | `RecordFlags` / `RecordPackageName` | 构建参数、包名 | 写入 CU 的 `DW_AT_producer`、`DW_AT_go_package_name` |
| `SDWARFCONST` | `DwarfIntConst` | 包级整型常量 DIE | 挂到该包第一个 CU |
| `SDWARFVAR` | `DwarfGlobal` | 全局变量 DIE | 挂到变量所属 CU 的 `VarDIEs` |
| `SDWARFFCN` | `populateDWARF` | 函数 DIE（含作用域、参数、局部变量） | 写出 `.debug_info` |
| `SDWARFABSFCN` | `populateDWARF` / `Finalize` | 内联抽象函数 DIE | 具体实例引用它 |
| `SDWARFRANGE` / `SDWARFLOC` | `populateDWARF` | 地址范围、位置列表 | `.debug_ranges` / `.debug_loc` |
| `SDWARFLINES` | `generateDebugLinesSymbol` | 行号表 | `.debug_line` |

类型 DIE（`SDWARFTYPE`）由链接器根据 Go 运行时类型描述（`type:` 符号）生成，本节没有展开。

### 本节小结

本节沿 `gc.Main()` 看了编译器生成 DWARF 的四个环节：记录编译单元信息（`SDWARFCUINFO`）、记录包级变量和常量（`SDWARFVAR`/`SDWARFCONST`）、为每个函数写 DIE 与行号表（`SDWARFFCN`/`SDWARFABSFCN`/`SDWARFLINES`）、收尾内联修正。编译器只负责把这些构造编码成带类型的 `LSym`，此时还没有最终地址，跨符号引用留给链接器。下一节顺着 `ld.Main()` 看链接器如何消费这些符号、生成类型 DIE，并最终写出 `.debug_*` section。
