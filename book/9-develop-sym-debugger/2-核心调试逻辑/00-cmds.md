## 核心调试命令

在第 5 章《调试器概貌》我们分析了调试器的功能性需求、非功能性需求和大致的实现方案；第 6 章介绍了指令级调试器的设计实现；第 7 章介绍了 ELF、编译器、链接器、加载器以及地址换算；第 8 章介绍了 DWARF 如何描述源程序的数据、指令和运行时视图。9.1 对现代调试器的整体架构做了介绍，本节开始进入具体调试命令的设计与实现。

在开始前，我们再次重申调试器的功能性需求、非功能性需求，以及大致的技术方案。对于列出的完整功能列表，由于篇幅和时间限制，我们没法做到全部实现、逐一介绍，因此我们会特别说明各个功能会实现到什么程度。配套实现是 godbgv2，它只保留 linux/amd64 的 native backend。下面的表格按命令列出计划支持、已经支持和 dlv 是否支持，方便对照 godbgv2 做到了哪一步、和 dlv 相比还差哪些能力。后文每个小节都会对应一个 godbgv2 tag（如 `ch9.2.22`），读者可以用 `git checkout` 复现该节完成时的代码。

> 历史说明：第 9 章早期版本以 tinydbg（基于 go-delve/delve 裁剪的符号级调试器）为 demo；现在配套实现是 godbgv2。两者的命令形态有继承关系，但代码与能力边界以 godbgv2 为准。

> 图例：计划支持表示本书是否打算做到；已经支持表示 godbgv2 当前是否可用；dlv是否支持表示 go-delve/delve 是否提供对应能力。Y 表示是，N 表示否，桩表示命令已注册但尚未真正实现，部分表示可用但有明确边界，尚未实现表示当前还不能用。能力判定以命令可用性为准。

### 支持多种调试对象

| 命令 | 描述 | 对象类型 | 计划支持 | 已经支持 | dlv是否支持 |
| --- | --- | --- | --- | --- | --- |
| `godbg attach <pid>` | 调试一个正在运行的进程；支持 `--waitfor`（等待指定 pid 出现） | process | Y | Y | Y |
| `godbg exec <prog>` | 启动并调试指定的可执行文件；支持 `--` 之后的参数透传、`--disable-aslr` | executable | Y | Y | Y |
| `godbg debug [dir\|file]` | 编译并调试 main 包；固定 `-N -l -compressdwarf=false`，产物 `__debug_bin__` | go main package | Y | Y | Y |
| `godbg test` | 调试测试函数 | test package | N | N | Y |
| `godbg core <corefile> <executable>` | 调试 core 文件。尚未实现，见 [#254](https://github.com/hitzhangjie/golang-debugger-book/issues/254) | core dump | Y | 尚未实现 | Y |
| `godbg connect <addr>` | 连接 headless 调试服务端；仅 TCP | remote | Y | Y | Y |

> ps：为什么不支持 `godbg test` ？
>
> go语言有原生的单元测试框架，`go test` 大家对此应该不陌生，对于测试包的调试，我们可以这样做：`go test -c -gcflags 'all=-N -l'` 然后再 `godbg exec ./xxxx.test`，但是如果能够一条命令 `godbg test` 搞定上述构建、运行测试的操作，会便利一点。
>
> 尽管如此，但这个并不涉及增量的核心调试逻辑，只是一个编译构建、启动测试的优化，为了让 godbgv2 更加精简、节省介绍篇幅，我们不实现 `godbg test`。dlv 提供 `dlv test`。

### 支持多种调试模式

| 命令 | 模式 | 计划支持 | 已经支持 | dlv是否支持 |
| --- | --- | --- | --- | --- |
| `godbg debug/exec/attach` | 本地调试模式；本地也走进程内 RPC（`net.Pipe`），见 9.2.16 | Y | Y | Y |
| `godbg debug/exec/attach --headless --listen <addr>` | 启动调试服务器，允许调试客户端远程连接 (JSON-RPC)；只支持 TCP | Y | Y | Y |
| `godbg connect <addr>` | 启动调试客户端，连接远程调试服务器；只支持 TCP | Y | Y | Y |
| `godbg dap` | 启动调试服务器，且支持DAP协议，允许VSCode等通过DAP集成 | N | N | Y |
| `godbg trace` | 跟踪程序执行的函数。godbgv2 在调试会话内提供 `trace`，没有顶层 `godbg trace`；dlv 同时提供会话内 `trace` 和顶层 `dlv trace` | Y | bp-based | bp-based + ebpf-based |
| `godbg <...> --disable-aslr` | 禁用ASLR地址随机化；通过 `setarch -R` 实现 | Y | Y | Y |
| `godbg --backend=gdb/lldb/rr` | 使用其他调试器实现代替native实现 | N | N | Y |
| `godbg --accept-multiclient` | 同一调试服务端接受多个客户端 | N | N | Y |

> **命令形态注意**：godbgv2 **没有顶层 `godbg trace` 命令**。`trace` 是进入调试会话后的断点族命令（`godbg> trace main.*`），见 9.2.17（后端）和 9.2.25（命令）。dlv 的顶层命令是 `dlv trace`，会话内也可以使用 `trace`。

> ps: 描述下这里的裁剪逻辑？
>
> 1. 为什么去掉 `godbg dap` 支持？
>
>    - 也是以--headless模式启动调试器服务端，只是协议编解码逻辑不是使用JSON-RPC，而是使用DAP；
>    - 尽管DAP是VSCode等IDE与调试器进行集成的一个流行的协议，但是它并不是调试器核心逻辑，我们知道它的用途即可；
> 2. 为什么去掉 `godbg tracepoint` 的ebpf-based实现？
>
>    - ebpf-based tracing这部分细节非常多，介绍Linux ebpf子系统、ebpf程序编写会花非常多篇幅；
>    - breakpoint-based tracing在内容上更紧凑，也可以实现tracing能力，尽管它性能比较差；
>    - 我们在扩展阅读部分提到了 ebpf-based tracing工具 [go-ftrace] 的设计实现，读者可以在这里了解更多；
> 3. 为什么去掉 `godbg --backend` 的实现？
>
>    - 支持不同backend实现涉及到gdbserial支持，以及与gdb、mozillar rr对接，代码量大、介绍起来篇幅大；
>    - 支持lldb和支持gdb类似，而且 godbgv2 只支持linux/amd64，保留macOS lldb支持没意义；
>    - 先让大家掌握linux/amd64下的native backend实现，才是本书重点，我们会在扩展部分介绍如何进行这方面的扩展；
> 4. 为什么不支持 `--accept-multiclient`？
>
>    - 多客户端要求每个连接拥有独立的调试会话；godbgv2 目前所有连接共享同一个 `debugger.Debugger`；
>    - 会话隔离属于扩展能力，相关设计见 9.3.108。
>
> 通过这里的部分裁剪，我们保留了符号级调试器的核心设计实现，而且篇幅也不会拉的很长，比较适合读者朋友学习。`--disable-aslr` 在 godbgv2 中已经实现，dlv 也支持该选项。

### 支持常见调试操作

#### 执行相关操作

| 命令 | 别名 | 描述 | 计划支持 | 已经支持 | dlv是否支持 |
| --- | --- | --- | --- | --- | --- |
| `godbg> call` | - | 在调试过程中注入一次函数调用；godbgv2 仅支持整型实参、最多 9 个 | Y | 部分 | Y |
| `godbg> continue` | c | 运行到下一个断点或进程结束 | Y | Y | Y |
| `godbg> next` | n | 单步执行到下一源码行；当前是桩，打印 `TODO(ch9.2.28)` 后返回 | Y | 桩 | Y |
| `godbg> restart` | r | 重新启动被调试进程 | N | N | Y |
| `godbg> step` | s | 单步执行；godbgv2 的 `step` 是指令级单步 | Y | Y | Y |
| `godbg> step-instruction` | si | 单步执行一条 CPU 指令；godbgv2 不单独提供，`step` 本身即指令级 | N | N | Y |
| `godbg> next-instruction` | ni | 单步执行下一条 CPU 指令，跳过函数调用 | N | N | Y |
| `godbg> stepout` | so、finish | 执行到当前函数返回；`finish` 别名存在，但被同名桩遮蔽（见 9.2.39） | Y | Y | Y |
| `godbg> rewind` | | 反向运行到断点或记录历史的起点 | N | N | Y |
| `godbg> checkpoints` | | 打印已有 checkpoint 信息 | N | N | Y |
| `godbg> rev` | | 类似gdb rnext, rstep...改变next、step、continue的direction | N | N | Y |

> ps: 描述下这里不支持 rewind、checkpoints、rev 操作的原因？
>
> mozilla rr，使得一次录制后就可以稳定重放调试过程、确定性地进行调试，方便我们定位到故障源头，不支持它的原因主要有：
>
> 1) 尽管在此基础上构建起确定性调试很美好，但是设计实现也会让调试器本身变得很复杂；
>    - 通过gdbserial与rr通信；
>    - 必要时与rr进行交互改变程序执行方向；
>    - 代码实现上要补充大量正向执行、反向执行的控制逻辑；
> 2) rev改变程序执行方向的操作（影响命令next/step的方向），以及continue的反向版本rewind，这些功能的实现依赖rr backend；
> 3) checkpoints的功能实现也依赖rr；
>
> 我们会在扩展阅读部分介绍 mozilla rr 的录制、重放原理，以及如何集成它，但是我们不会在 godbgv2 中实现这部分逻辑。
>
> `godbg> restart` 需要在启动时记下命令与参数，并在会话中重新拉起进程。godbgv2 已经记录了这些启动信息，restart 命令本身尚未实现，本书核心章节也不展开。dlv 支持 `restart`。
>
> `step-instruction` / `next-instruction` 在 dlv 中是独立命令。godbgv2 的 `step` 已经按指令步进，因此不再单独提供这两条命令。

#### 断点相关操作

| 命令 | 别名 | 描述 | 计划支持 | 已经支持 | dlv是否支持 |
| --- | --- | --- | --- | --- | --- |
| `godbg> break` | b、breakpoint | 设置断点；支持 locspec 全形式、`--name/-n` 命名、`if <cond>` 条件 | Y | Y | Y |
| `godbg> breakpoints` | bp、bs | 列出逻辑断点、地址、命中计数、启用状态 | Y | Y | Y |
| `godbg> clear` | | 按编号删除断点 | Y | Y | Y |
| `godbg> clearall` | | 删除全部断点 | Y | Y | Y |
| `godbg> condition` | cond | 设置或清除条件断点条件 | Y | Y | Y |
| `godbg> on` | | 断点命中时执行一条命令 | N | N | Y |
| `godbg> toggle` | | 启用或禁用断点；禁用时还原物理指令并回退 PC | Y | Y | Y |
| `godbg> trace` | t | 按正则批量设置跟踪点，命中打印后自动继续 | Y | Y | Y |
| `godbg> watch` | wa | 设置硬件监视点；使用 DR0-DR3/DR6/DR7，固定 4 字节窗口 | Y | Y | Y |

这些断点相关的操作，是比较常用的核心调试命令，这些操作的实现都会予以保留、介绍。

> ps: 为什么不支持 `godbg> on`？
>
> dlv 的 `on` 会在断点命中时自动执行命令，实现上依赖 starlark。starlark 能让调试会话按脚本自动推进，但它不是符号级调试的核心逻辑。本书在 9.3.100 介绍如何集成 starlark，godbgv2 本身不实现 `on`。

#### 数据读写操作

| 命令 | 别名 | 描述 | 计划支持 | 已经支持 | dlv是否支持 |
| --- | --- | --- | --- | --- | --- |
| `godbg> args` | | 打印函数实参 | Y | N | Y |
| `godbg> display` | | 每次停止时打印表达式；当前是桩 | Y | 桩 | Y |
| `godbg> pmem` | | 查看内存；`--count/--fmt/--size`。dlv 对应命令是 `examinemem` / `x` | Y | Y | Y |
| `godbg> setmem` | | 写内存。dlv 通过 `set` 写内存 | Y | Y | Y |
| `godbg> locals` | | 打印局部变量 | Y | N | Y |
| `godbg> print` | p | 求值表达式；支持标识符、字段、下标、解引用、取址、算术、比较、逻辑、`len`、`cap` | Y | 部分 | Y |
| `godbg> pregs` | | 查看寄存器。dlv 对应命令是 `regs` | Y | Y | Y |
| `godbg> setreg` | | 修改寄存器。dlv 通过表达式路径写寄存器 | Y | Y | Y |
| `godbg> set` | | 修改变量；教学版仅支持基本类型，支持 `pt.X`、`arr[1]` 等 lvalue | Y | 部分 | Y |
| `godbg> vars` | | 打印包级变量 | Y | N | Y |
| `godbg> whatis` | | 打印表达式的类型 | Y | N | Y |
| `godbg> ptypes` | | 打印类型细节，包括字段和方法。dlv 用 `whatis` 查看类型，不提供 `ptype` | Y | 桩 | N |

这些读写寄存器、读写内存、查看实参、查看局部变量、打印变量、查看表达式类型、查看类型细节相关的操作，是调试过程中比较常用的核心调试命令。`print`、`set`、`pmem`、`pregs` 已经可用；`args`、`locals`、`vars`、`whatis` 计划在后续小节补齐，目前可用 `print` 逐个查看。值得一提的是，gdb中的调试操作ptype可以打印一个变量的类型细节信息，dlv中的类似操作是whatis，但是whatis只能打印类型的字段信息，不能打印出类型上定义的方法集，这样的话就不是很方便。

所以我们希望支持一个新的调试命令ptype，这个过程中也可以让读者朋友们活学活用DWARF来进行调试器的功能扩展。godbgv2 里对应命令是 `ptypes`，当前仍是桩。

> `print` 支持标识符、字段、下标、解引用、取址、算术、比较、逻辑、`len`、`cap`。函数调用、复合字面量、map/channel 操作、方法调用、接口断言、切片表达式、类型转换目前会返回明确错误，例如 `print int(i)` 报 `function calls not supported (教学版能力边界)`。具体边界见 9.2.18 与 9.2.36。

#### 线程协程切换

| 命令 | 别名 | 描述 | 计划支持 | 已经支持 | dlv是否支持 |
| --- | --- | --- | --- | --- | --- |
| `godbg> goroutine` | gr | 显示或切换当前 goroutine；跨 M 运行中的 goroutine 有限制 | Y | 部分 | Y |
| `godbg> goroutines` | grs | 列出全部 goroutine（goid、状态、入口） | Y | Y | Y |
| `godbg> thread` | tr | 切换到指定线程；`thread -r` 复位 | Y | Y | Y |
| `godbg> threads` | | 列出全部被跟踪线程（tid、PC、位置，`*` 标当前事件线程） | Y | Y | Y |

不同编程语言提供的并发编程接口也不同，如C、C++、Java、Rust等提供了面向线程的并发编程接口，而Go不同它提供的是面向协程goroutine的并发编程接口。但是软件调试在支持保护模式的操作系统上，调试的实现本质上是利用了内核提供的能力，比如Linux下基于ptrace操作实现对进程指令、数据的读写控制，实现对进程调度的控制、状态获取等等。Go比较特殊的是它实现了一个面向goroutine的调度系统，俗称GMP调度。P这个虚拟处理器资源上的任务队列（待调度执行的G），最终是由M执行的。G的调度由Go运行时GMP调度器调度，线程M的调度则由内核调度器控制，而调试器就是通过ptrace系统调用来影响内核对目标调试线程的调度，从而实现调试。

所以，对于Go调试器，为了更灵活地控制，需要知道当前有哪些线程 `threads`、有哪些协程 `goroutines`，以及在此基础上实现线程切换 `thread n`、协程切换 `goroutine m`。

#### 调用栈相关操作

| 命令 | 别名 | 描述 | 计划支持 | 已经支持 | dlv是否支持 |
| --- | --- | --- | --- | --- | --- |
| `godbg> backtrace` | bt | 按 `.debug_frame` CFI 逐帧回溯。dlv 对应命令是 `stack` / `bt` | Y | Y | Y |
| `godbg> stack` | | 打印调用栈。godbgv2 中 `stack` 仍是桩；输入 `bt` 会命中 `backtrace` 的别名 | Y | 桩 | Y |
| `godbg> frame` | | 选择当前栈帧，或在指定栈帧上执行命令；当前是桩 | Y | 桩 | Y |
| `godbg> up` | | 将当前栈帧上移一层 | Y | N | Y |
| `godbg> down` | | 将当前栈帧下移一层 | Y | N | Y |
| `godbg> deferred` | | 在某个 defer 调用的上下文中执行命令 | Y | N | Y |

这部分是跟调用栈相关的操作，bt查看调用栈、frame选择栈帧查看栈帧内的参数、变量状态，up、down方便我们在调用栈中移动，本质上和frame操作一样。deferred比较特殊，是面向Go语言defer函数的特别支持，我们一个函数可以有多个defer函数调用，`defer <n>` 可以方便对第n个defer函数添加断点，并且能够在执行到该处时执行特定的命令，如打印locals。

这些对于Go语言来说是比较常用的核心调试命令。`backtrace` 已经可用；`frame`、`up`、`down`、`deferred` 计划在后续实现，dlv 已经支持这些命令。

> `cmd/debug/bt.go` 里的 `bt` 桩与 `backtrace` 的 `bt` 别名冲突，正常输入 `bt` 会命中 `backtrace`，而 `stack` 会命中桩；这个桩属于待清理代码，详见 `godbgv2/docs/FEATURE-MATRIX.md` §11。

#### 源码相关操作

| 命令 | 别名 | 描述 | 计划支持 | 已经支持 | dlv是否支持 |
| --- | --- | --- | --- | --- | --- |
| `godbg> list` | ls / l | 按当前上下文或 locspec 展示源码，前后各 5 行，`=>` 标当前行 | Y | Y | Y |
| `godbg> disass` | dis、disassemble | 反汇编；`--count`、`--syntax`、`--clearall`。dlv 对应命令是 `disassemble` | Y | Y | Y |
| `godbg> types` | | 打印类型列表 | Y | N | Y |
| `godbg> funcs` | fn | 按正则列出函数 | Y | Y | Y |
| `godbg> libraries` | | 列出已加载的动态库 | N | N | Y |

这部分是跟源代码相关的操作，如查看源码、反汇编源码、查看类型列表、函数列表，以及源码依赖的共享库列表。这部分中list、disassemble是比较常用的操作，是我们重点介绍的对象。types、funcs在我们介绍通过DWARF可以获取什么的用例演示时已经介绍过了。`funcs` 已经可用；`types` 计划后续补齐。动态库支持不在本书范围，dlv 提供 `libraries`。

#### 脚本自动化调试

| 命令 | 别名 | 描述 | 计划支持 | 已经支持 | dlv是否支持 |
| --- | --- | --- | --- | --- | --- |
| `godbg> source` | | 执行包含调试命令的脚本文件。godbgv2 目前只有 `--init` 批量回放，供测试使用 | N | N | script of dlv commands + script of starlark |
| `godbg> sources` | | 打印源文件列表 | Y | N | Y |

自动化调试过程中，我们会写好一些调试命令，然后调试会话中source后执行，这个用的可能不多，但是在特定场景下还是有点用处的。dlv 的 `source` 可以执行 dlv 命令脚本，也可以执行 starlark 脚本。

> ps: 为什么移除了source对starlark脚本的支持？
>
> 1) 自动化调试可以通过编写了调试命令的普通脚本来执行，这样也拥有了一定的自动化测试能力；godbgv2 用 `--init` 回放命令文件，面向测试，还不是通用的 `source` 命令；
> 2) 但是1）中方法没有starlark语言脚本灵活，starlark语言类似于python语言，starlark脚本中可以通过starlark binding代码直接调用debugger的内置调试操作。
> 3) 在2）基础上配合starlark的可编程能力对调试命令的输入、输出的处理，可以玩出更多花样，有更多的可探索的自动化调试空间；
>
> 我们会在 9.3.100 介绍Go语言程序中如何集成starlark。这个功能还不算是特别核心的调试能力，godbgv2 不实现 starlark，也不实现通用 `source` 命令。读者如果要实现成 dlv 那样，需要补上命令文件解析，以及 starlark 绑定与脚本执行。

#### 其他一些操作

| 命令 | 别名 | 描述 | 计划支持 | 已经支持 | dlv是否支持 |
| --- | --- | --- | --- | --- | --- |
| `godbg> config` | | 修改配置参数 | N | N | Y |
| `godbg> dump` | | 根据当前进程状态生成 core dump | N | N | Y |
| `godbg> edit` | ed | 用 `$DELVE_EDITOR` 或 `$EDITOR` 打开当前位置 | N | N | Y |
| `godbg> rebuild` | - | 重新编译目标可执行文件并再次启动 | N | N | Y |
| `godbg> exit` | quit / q | 退出调试会话，按启动方式执行清理（kill/detach） | Y | Y | Y |
| `godbg> help` | h | 按分组显示命令帮助 | Y | Y | Y |
| `godbg core <corefile> <executable>` | | 读取并调试 core 文件。尚未实现，见 [#254](https://github.com/hitzhangjie/golang-debugger-book/issues/254) | Y | 尚未实现 | Y |

这些调试命令涉及到自定义配置、生成核心转储、查看或者修改源码、修改后重新编译，以及查看帮助、退出操作。`exit`、`help` 已经可用。`godbg core` 尚未实现，见 [#254](https://github.com/hitzhangjie/golang-debugger-book/issues/254)。

> ps: 为什么不支持 `config`、`dump`、`edit`、`rebuild`？
>
> - `config` 依赖配置文件系统，用来保存别名、输出格式等用户偏好。这能提升体验，但不是核心调试逻辑，相关设计见 9.3.107；
> - `dump` 根据当前进程状态写出 core 文件，和 `godbg core` 分别对应生成与读取。写出 core 需要整理内存映射、线程寄存器等现场，篇幅较大；`godbg core` 目前也尚未实现；
> - `edit`、`rebuild` 解决的是调试中发现问题后切到编辑器修改、再重新编译启动的便利，属于工作流优化，不增加新的核心调试能力。
>
> dlv 支持这四条命令。读者如果要实现成 dlv 那样，需要分别补上配置读写、core 写出、编辑器拉起，以及重新编译并重启目标进程。

上述调试命令能力大致是一个现代go符号级调试器所要支持的功能全集，可以达到工程上的应用要求了。如果读者有使用过go-delve/delve，你会发现上面的功能基本上全是go-delve/delve的调试命令。这里就是罗列了go-delve/delve的调试命令，并对照 godbgv2 的计划支持与已经支持；额外增加了一个受gdb启发的ptype打印类型详情的命令。

> 写这本书的初衷是为了解释如何开发一款符号级调试器。考虑到调试功能完整度、相关知识的覆盖度、工程的复杂度、个人时间有限等诸多因素，godbgv2 保留 linux/amd64 下的核心功能，将 rr （record and play）、dap（debugger adapter protocol）放到扩展阅读中介绍。对照 dlv，读者可以看到 godbgv2 已经具备哪些命令、还计划补哪些命令，以及哪些能力本书明确留作扩展。

### 还需要注意什么

做一个产品需要注重用户体验，做一个调试器也一样。我们梳理了这么多调试命令，正是关注产品体验的体现。但命令并不是越多越好：基于命令行的调试器，命令太多反而会增加记忆和输入负担。除了功能本身，还要特别注意以下几点：

- 简化命令行输入，尤其是需要连续多次输入的情况；
- 方便查看命令帮助，相关命令合理分组，编写精简有用的帮助信息；
- 方便观测多个变量，如执行期间观察、命中断点时观察；
- 保证健壮性：调试器崩溃、tracee 崩溃、DWARF 数据不兼容等问题应尽早暴露，避免浪费开发者时间。

#### 调试器的易用性

##### 调试命令众多，需要降低记忆、使用成本

- 调试命令有学习成本，命令行调试器比 GUI 调试器曲线更陡；
- 命令行调试器需要考虑输入效率：GUI 里点一下就能加的断点，命令行需要显式给出位置，如 `break main.go:15`、`break main.main`；
- 需要命令/参数补全、别名、历史记录。godbgv2 用 cobra + liner 实现了命令名与别名补全、单会话历史、回车重复上一条命令；参数级补全（函数名、变量名）尚未实现；
- 每个命令、参数都应有 `help` 信息，用户可以通过 `help cmd` 查看用法。

##### 命令行调试器需要能同时显示多个观测值

- 命令行 UI 基于终端文本模式，不能像 GUI 那样同时铺开源码、断点、变量、寄存器、调用栈；
- 但调试器仍应提供类似能力，让用户执行 `next`/`step` 后能观测到多个变量、寄存器状态，且刷新耗时要短。

#### 调试器的扩展性

##### 命令、选项的扩展要有良好简洁的支持

- 调试器有多种启动方式，对应多个启动命令（`exec`、`debug`、`attach`、`core`、`connect`），各有不同参数；其中 `godbg core` 尚未实现。会话内又有 `break`、`condition`、`trace` 等命令。如何可扩展地管理这些命令及选项，需要仔细考虑；
- 选项尽量遵循 GNU/POSIX 风格，在消除歧义的前提下同时支持长选项、短选项。

##### 调试器应满足个性化定义

- 允许用户自定义命令别名、配置输出格式等，是提升体验的方向；godbgv2 目前只支持 liner 的内存历史与命令补全，没有配置文件系统（见 9.3.107）。

##### 跨平台、支持不同调试后端、支持与 IDE 集成

- 需要考虑将来扩展到 Darwin/Windows、arm64 等平台，设计时应做必要的抽象；
- 需要考虑与 GoLand、VSCode 等 IDE 集成，或远程调试场景；
- 某些能力可以借助其他调试器实现（如 Mozilla rr 的录制重放、反向调试），这要求前后端分离且后端接口可替换。godbgv2 目前只有 native backend，`--backend`/rr 都是扩展方向，见 9.3.110。

#### 调试器的健壮性

- 调试器依赖操作系统能力（如 Linux ptrace），ptrace attach 后的 tracee 后续 ptrace 请求必须来自同一个 tracer；`wait4` 等系统调用还有平台特殊性，调试器应做兼容处理；
- Go 调试器依赖 Go 工具链生成的调试信息，不同 Go 版本的 DWARF 表示、信号处理可能有差异，应限制支持的 Go 版本或在版本不匹配时明确报错。

非功能性需求很多，从易用性、命令管理的可维护性、选型规范性，到跨平台/多 backend 扩展、自身健壮性，都会影响一个调试器能否被接受。

### 本节小结

本节是对第 9 章符号级调试器 godbgv2 的功能型需求与非功能性需求的总体分析：哪些命令计划支持、哪些已经可用、哪些尚未实现、哪些是本书有意不做，以及 dlv 是否支持对应能力。后面的小节会按 tag 逐个展开实现，读者可以把本节当作「能力地图」，也可以把 `godbgv2/docs/FEATURE-MATRIX.md` 当作更细的对照表。接下来进入具体命令的设计实现，Let's Go！
