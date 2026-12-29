## 核心调试命令

在第 5 章《调试器概貌》中，我们分析了调试器的功能性需求、非功能性需求，以及大致的实现方案；第 6 章介绍了指令级调试器的设计实现；第 7 章介绍了与调试器写作紧密相关的 ELF 文件格式、编译器、链接器、加载器的工作原理以及地址换算；第 8 章介绍了 DWARF 如何描述源程序的数据、指令和运行时视图；9.1 节又对现代调试器的整体架构做了介绍。从这一节开始，我们就进入各个调试命令的具体设计与实现。

在开始前，我们再次重申调试器的功能性需求、非功能性需求，以及大致的技术方案。对于列出的完整功能列表，由于篇幅和时间限制，我们没法做到全部实现、逐一介绍，因此会特别说明每项功能计划做到什么程度、目前已经做到什么程度。配套实现 godbgv2 是一个从零编写、以学习为目的的 Go 符号级调试器，目前仅支持 linux/amd64，提供 native backend。后文每个小节都会对应一个 godbgv2 tag（如 `ch9.2.22`），读者可以用 `git checkout` 复现该节完成时的代码。

为了把「本书打算做什么」「godbgv2 实际做到了哪一步」「dlv 是否支持」放在一起对照，下面的表格为每条命令列出了三列状态：

> 图例：计划支持表示本书是否打算做到；已经支持表示 godbgv2 当前是否可用；dlv是否支持表示 go-delve/delve 是否提供对应能力。Y 表示是，N 表示否，桩表示命令已注册但尚未真正实现，部分表示可用但有明确边界，尚未实现表示当前还不能用。能力判定以命令可用性为准。

### 支持多种调试对象

| godbg 命令 | dlv 命令 | 对象类型 | 描述 | 计划支持 | 已经支持 | dlv是否支持 |
| --- | --- | --- | --- | --- | --- | --- |
| `godbg attach <pid>` | `dlv attach <pid>` | process | 调试一个正在运行的进程；godbgv2 支持 `--waitfor`（等待指定 pid 出现） | Y | Y | Y |
| `godbg exec <prog> [args...]` | `dlv exec <path/to/binary>` | executable | 启动并调试指定的可执行文件；支持 `--` 之后的参数透传和 `--disable-aslr` | Y | Y | Y |
| `godbg debug [dir\|file] [-- args...]` | `dlv debug [package]` | go main package | 编译并调试 main 包；固定 `-gcflags=all=-N -l`、`-ldflags=-compressdwarf=false`，产物为 `__debug_bin__` | Y | Y | Y |
| `godbg test` | `dlv test [package]` | test package | 调试测试函数 | N | N | Y |
| `godbg core <corefile> <executable>` | `dlv core <executable> <core>` | core dump | 读取并调试 core 文件；参数顺序与 dlv 相反。尚未实现，见 [#254](https://github.com/hitzhangjie/golang-debugger-book/issues/254) | Y | 尚未实现 | Y |
| `godbg connect <addr>` | `dlv connect <addr>` | remote | 连接 headless 调试服务端；只支持 TCP | Y | Y | Y |

> ps：为什么不支持 `godbg test` ？
>
> Go 语言有原生的单元测试框架，`go test` 大家对此应该不陌生。对于测试包的调试，我们可以先执行 `go test -c -gcflags 'all=-N -l'`，然后再 `godbg exec ./xxxx.test`；如果把上述构建、运行测试的操作合并成一条 `godbg test`，用起来会便利一点。
>
> 尽管如此，但这并不涉及增量的核心调试逻辑，只是一个编译构建、启动测试上的优化。为了让 godbgv2 更加精简、节省介绍篇幅，我们不实现 `godbg test`。dlv 提供 `dlv test`。

### 支持多种调试模式

| godbg 命令/选项 | dlv 命令/选项 | 模式 | 计划支持 | 已经支持 | dlv是否支持 |
| --- | --- | --- | --- | --- | --- |
| `godbg debug/exec/attach` | `dlv debug/exec/attach` | 本地调试；本地也走进程内 RPC（`net.Pipe`），见 9.2.16 | Y | Y | Y |
| `godbg debug/exec/attach --headless --listen <addr>` | `dlv ... --headless --listen <addr>` | 启动调试服务器，允许调试客户端远程连接（JSON-RPC，基于标准库 `net/rpc/jsonrpc`）；只支持 TCP | Y | Y | Y |
| `godbg connect <addr>` | `dlv connect <addr>` | 启动调试客户端，连接远程调试服务器；只支持 TCP | Y | Y | Y |
| `godbg exec/debug --disable-aslr` | `dlv ... --disable-aslr` | 禁用 ASLR 地址随机化；通过 `setarch -R` 实现 | Y | Y | Y |
| `godbg dap` | `dlv dap` | 启动 DAP 服务端，允许 VSCode 等通过 DAP 集成 | N | N | Y |
| `godbg trace [package] regexp` | `dlv trace [package] regexp` | 顶层“编译并跟踪程序执行”的命令，和调试会话内的 `godbg> trace` 不是同一条命令 | N | N | Y |
| `godbg --backend=gdb/lldb/rr` | `dlv --backend=gdb/lldb/rr` | 使用其他调试器后端代替 native backend | N | N | Y |
| `godbg --accept-multiclient` | `dlv --accept-multiclient` | 同一调试服务端接受多个客户端 | N | N | Y |

> **关于两条 `trace` 命令**：`godbg trace <package> <regexp>` 是顶层命令，定位与 `dlv trace` 相同，都是“编译并运行程序、跟踪匹配正则的函数”；`dlv trace` 还提供 `--follow-calls`（按调用深度跟踪子调用）、`--stack`（输出指定深度的栈）、`--ebpf` 等选项。调试会话内的 `godbg> trace <regexp>` 则是断点族命令，在正则匹配的函数位置设置跟踪点，命中时打印一条位置信息后自动继续，见 9.2.17 和 9.2.25。godbgv2 目前只实现了后者，没有顶层 `godbg trace`，不要把两者当成同一条命令。

> ps：为什么这里有不少能力标成了“不计划支持”？
>
> dlv 的 DAP 服务和 headless 服务端类似，只是把协议编解码换成了 DAP，主要方便 VSCode 等 IDE 集成，并不是符号级调试器的核心逻辑。godbgv2 不实现它，读者知道它的用途即可；要做到 dlv 那样，还需要补上 DAP 消息编解码与会话状态映射。
>
> dlv 的顶层 `trace` 还提供 eBPF 版的实现，而 eBPF 子系统细节很多，介绍 eBPF 的原理和程序编写会花不少篇幅。断点方式的跟踪在内容上更紧凑，也可以把跟踪的基本原理讲清楚，godbgv2 只实现调试会话内的断点型 `trace`；若要补齐顶层 `trace`，还需要另做非交互式跟踪会话以及 `--follow-calls`、`--stack` 等选项。关于 eBPF 跟踪，读者可以在扩展阅读部分了解 [go-ftrace](https://github.com/hitzhangjie/go-ftrace) 的设计实现。
>
> 支持不同后端的工作量也不小：接入 gdb、Mozilla rr 需要支持 GDB remote serial protocol（gdbserial），接入 lldb 又要适配它自己的接口和模型，之后还需要抹平不同后端在寄存器、内存、断点、继续执行等方面的差异。godbgv2 目前仅支持 linux/amd64 的 native backend，先把这一条路径的实现讲清楚，其他后端在扩展阅读里讨论。
>
> 多客户端则要求每个连接拥有独立的调试会话。godbgv2 目前所有连接共享同一个 `debugger.Debugger` 单例，要做 `--accept-multiclient` 必须补上会话隔离，相关设计见 9.3.108。

### 支持常见调试操作

#### 执行相关操作

| godbg 命令 | 别名 | dlv 命令 | 描述 | 计划支持 | 已经支持 | dlv是否支持 |
| --- | --- | --- | --- | --- | --- | --- |
| `godbg> call <func>(<args>)` | — | `call` | 在调试过程中注入一次函数调用；godbgv2 仅支持整型实参、最多 9 个 | Y | 部分 | Y |
| `godbg> continue` | c | `continue` | 运行到下一个断点或进程结束 | Y | Y | Y |
| `godbg> next` | n | `next` | 执行到下一源码行，不进入函数调用；当前是桩，打印 `TODO(ch9.2.28)` 后返回 | Y | 桩 | Y |
| `godbg> restart` | — | `restart`（r） | 重新启动被调试进程；godbgv2 尚未实现，启动信息已经记录 | N | N | Y |
| `godbg> step` | s | `step` | 源码级单步进入下一行（进入函数调用）；godbgv2 当前同名命令仍是指令级单步，需要调整 | Y | 部分 | Y |
| `godbg> step-instruction` | si | `step-instruction`（si、stepi） | 单步执行一条 CPU 指令 | Y | N | Y |
| `godbg> next-instruction` | ni | `next-instruction`（ni、nexti） | 单步执行一条 CPU 指令，遇到函数调用时跳过 | Y | N | Y |
| `godbg> stepout` | so、finish（被同名桩遮蔽） | `stepout`（so） | 执行到当前函数返回 | Y | Y | Y |
| `godbg> finish` | — | — | 原本要作为 `stepout` 的别名，但被同名桩遮蔽，当前输入 `finish` 会命中桩；dlv 无此命令 | N | 桩 | N |
| `godbg> rewind` | — | `rewind` | 反向运行到断点或记录历史的起点（依赖 rr backend） | N | N | Y |
| `godbg> checkpoints` | — | `checkpoints` | 打印已有 checkpoint 信息（依赖 rr backend） | N | N | Y |
| `godbg> rev` | — | `rev` 前缀（如 `rev next`） | 类似 gdb 的 rnext、rstep，改变 next、step、continue 的执行方向（依赖 rr backend） | N | N | Y |

这些执行控制相关的操作中，`continue` 和 `stepout` 已经可用，`call` 有明确的能力边界；`next` 目前只是一个桩，`step` 虽然已经在用，但做的仍是指令级单步。这里需要特别区分单步命令的语义：`next` 是源码级的“执行到下一行，跳过函数调用”，`step` 是源码级的“进入被调用函数”，而 `step-instruction`（si）和 `next-instruction`（ni）才是指令级单步，后者在单步时还会跳过函数调用。godbgv2 目前尚未提供 `si`/`ni`，`step` 的语义也需要调整过来，相关实现计划见 [#257](https://github.com/hitzhangjie/golang-debugger-book/issues/257)。

另外，godbgv2 中的 `stepout` 注册了 `finish` 别名，但目录里还有一个同名的 `finish` 桩，输入 `finish` 时会先命中这个桩；dlv 本身并没有 `finish` 命令。这个桩属于待清理的冗余代码，清理之后 `finish` 才会重新成为 `stepout` 的别名。至于 `restart`，godbgv2 在启动时已经记录了启动命令和参数，但 restart 命令本身尚未实现，本书核心章节暂不展开，dlv 提供这条命令。若以后要补齐，主要是用已经记录的启动信息重新拉起目标并重建调试会话。

> ps：为什么不支持 rewind、checkpoints、rev 操作？
>
> Mozilla rr 使得一次录制后就可以稳定重放调试过程、确定性地进行调试，方便我们定位到故障源头。不支持这些能力的原因主要有：
>
> 1) 尽管在此基础上构建确定性调试很美好，但是设计实现也会让调试器本身变得很复杂：需要通过 gdbserial 与 rr 通信，必要时还要与 rr 交互改变程序执行方向，代码上要补充大量正向执行、反向执行的控制逻辑；
> 2) rev 改变程序执行方向（影响 next、step、continue 的方向），以及 continue 的反向版本 rewind，这些功能都依赖 rr backend；
> 3) checkpoints 的功能实现也依赖 rr。
>
> 我们会在扩展阅读部分介绍 Mozilla rr 的录制、重放原理，以及如何集成它，但是不会在 godbgv2 中实现这部分逻辑。

#### 断点相关操作

| godbg 命令 | 别名 | dlv 命令 | 描述 | 计划支持 | 已经支持 | dlv是否支持 |
| --- | --- | --- | --- | --- | --- | --- |
| `godbg> break [--name\|-n name] <locspec> [if <condition>]` | b、breakpoint | `break`（b） | 设置断点；支持 locspec 全形式、命名断点和条件断点 | Y | Y | Y |
| `godbg> breakpoints` | bp、bs | `breakpoints`（bp） | 列出逻辑断点、地址、命中计数、启用状态 | Y | Y | Y |
| `godbg> clear -n <id>` | — | `clear` | 按编号移除断点 | Y | Y | Y |
| `godbg> clearall` | — | `clearall` | 删除全部断点 | Y | Y | Y |
| `godbg> condition <breakpoint> [<boolexpr>]` | cond | `condition`（cond） | 设置或清除条件断点的条件 | Y | Y | Y |
| `godbg> on` | — | `on` | 断点命中时执行一条命令 | N | N | Y |
| `godbg> toggle` | — | `toggle` | 启用或禁用断点；禁用时还原物理指令并回退 PC | Y | Y | Y |
| `godbg> trace <regexp>` | t | `trace`（t） | 会话内的跟踪点：按正则批量设置，命中时打印位置后自动继续 | Y | Y | Y |
| `godbg> watch [-r\|-w\|-rw] <addr>` | wa | `watch` | 设置硬件监视点；使用 DR0-DR3/DR6/DR7，固定 4 字节窗口，只接受地址 | Y | Y | Y |

这些断点相关的操作，是比较常用的核心调试命令，这些操作的实现我们也会在后面的小节中详细介绍。

> ps：为什么不支持 `godbg> on`？
>
> dlv 的 `on` 会在断点命中时自动执行命令，实现上依赖 starlark。starlark 能让调试会话按脚本自动推进，但它不是符号级调试的核心逻辑。本书会在 9.3.100 介绍如何集成 starlark，godbgv2 本身不实现 `on`；若要做得和 dlv 一样，还需要引入 starlark 运行时并提供调试操作的绑定。

#### 数据读写操作

| godbg 命令 | 别名 | dlv 命令 | 描述 | 计划支持 | 已经支持 | dlv是否支持 |
| --- | --- | --- | --- | --- | --- | --- |
| `godbg> args` | — | `args` | 打印函数实参 | Y | N | Y |
| `godbg> display` | — | `display` | 每次停止时打印表达式的值；当前是桩，打印 `TODO(ch9.3)` | Y | 桩 | Y |
| `godbg> pmem` | — | `examinemem`（x） | 查看内存；支持 `--count`、`--fmt`、`--size` | Y | Y | Y |
| `godbg> setmem` | — | `set`（表达式路径） | 写内存 | Y | Y | Y |
| `godbg> locals` | — | `locals` | 打印局部变量 | Y | N | Y |
| `godbg> print` | p | `print`（p） | 求值表达式；支持标识符、字段、下标、解引用、取址、算术、比较、逻辑、`len`、`cap` | Y | 部分 | Y |
| `godbg> pregs` | — | `regs` | 查看 CPU 寄存器 | Y | Y | Y |
| `godbg> setreg` | — | `set`（表达式路径） | 修改寄存器 | Y | Y | Y |
| `godbg> set` | — | `set` | 修改变量；教学版仅支持基本类型，支持 `pt.X`、`arr[1]` 等 lvalue | Y | 部分 | Y |
| `godbg> vars` | — | `vars` | 打印包级变量 | Y | N | Y |
| `godbg> whatis` | — | `whatis` | 打印表达式的类型 | Y | N | Y |
| `godbg> ptypes` | — | — | 打印类型细节，包括字段和方法；dlv 的 `whatis` 能查看类型信息，但没有等价的 `ptypes` 命令 | Y | 桩 | N |

这些读写寄存器、读写内存、查看实参、查看局部变量、打印变量、查看表达式类型、查看类型细节相关的操作，是调试过程中比较常用的核心调试命令，这些操作的实现我们也会在后面一一介绍。目前 `print`、`set`、`pmem`、`setmem`、`pregs`、`setreg` 已经可以使用，`args`、`locals`、`vars`、`whatis`、`display` 还处在未实现或桩的状态，`ptypes` 同样是桩；其中 `args`、`locals`、`vars`、`whatis` 已经列在计划里，后续会补齐，眼下可以先用 `print` 逐个查看。值得一提的是，gdb 中的 ptype 可以打印一个变量的类型细节信息，dlv 中类似的命令是 whatis，但是 whatis 只能打印类型的字段信息，不能打印出类型上定义的方法集，所以不是很方便。

所以我们希望支持一个新的调试命令 `ptypes`，这个过程也可以让读者朋友们活学活用 DWARF 来进行调试器的功能扩展。godbgv2 中对应的命令就是 `ptypes`，目前仍然只是桩。

> 目前 `print` 支持标识符、字段、下标、解引用、取址、算术、比较、逻辑、`len` 和 `cap`，还不支持函数调用、复合字面量、map/channel 操作、方法调用、接口断言、切片表达式和类型转换。如果执行 `print int(i)`，当前会返回明确错误 `function calls not supported (教学版能力边界)`。更细的边界可以看 9.2.18 以及后续介绍 print 表达式求值的小节。

#### 线程协程切换

| godbg 命令 | 别名 | dlv 命令 | 描述 | 计划支持 | 已经支持 | dlv是否支持 |
| --- | --- | --- | --- | --- | --- | --- |
| `godbg> goroutine [<id>]` | gr | `goroutine`（gr） | 显示或切换当前 goroutine；跨 M 运行中的 goroutine 有限制 | Y | 部分 | Y |
| `godbg> goroutines` | grs | `goroutines`（grs） | 列出全部 goroutine（goid、状态、入口） | Y | Y | Y |
| `godbg> thread <id>` | tr | `thread`（tr） | 切换到指定线程；`thread -r` 复位 | Y | Y | Y |
| `godbg> threads` | — | `threads` | 列出全部被跟踪线程（tid、PC、位置，`*` 标记当前事件线程） | Y | Y | Y |

不同编程语言提供的并发编程接口也不同，如 C、C++、Java、Rust 等提供了面向线程的并发编程接口，而 Go 不同，它提供的是面向协程 goroutine 的并发编程接口。但是软件调试在支持保护模式的操作系统上，调试的实现本质上是利用了内核提供的能力，比如 Linux 下基于 ptrace 操作实现对进程指令、数据的读写控制，实现对进程调度的控制、状态获取等等。Go 比较特殊的是它实现了一个面向 goroutine 的调度系统，俗称 GMP 调度。P 这个虚拟处理器资源上的任务队列（待调度执行的 G），最终是由 M 执行的。G 的调度由 Go 运行时 GMP 调度器调度，线程 M 的调度则由内核调度器控制，而调试器就是通过 ptrace 系统调用来影响内核对目标调试线程的调度，从而实现调试。

所以，对于 Go 调试器，为了更灵活地控制，需要知道当前有哪些线程 `threads`、有哪些协程 `goroutines`，以及在此基础上实现线程切换 `thread n`、协程切换 `goroutine m`。

#### 调用栈相关操作

| godbg 命令 | 别名 | dlv 命令 | 描述 | 计划支持 | 已经支持 | dlv是否支持 |
| --- | --- | --- | --- | --- | --- | --- |
| `godbg> backtrace` | bt（`stack` 待清理） | `stack`（bt） | 按 `.debug_frame` CFI 逐帧回溯 | Y | Y | Y |
| `godbg> frame [n]` | — | `frame` | 选择当前栈帧，或在指定栈帧上执行命令；当前是桩 | Y | 桩 | Y |
| `godbg> up` | — | `up` | 将当前栈帧上移一层 | Y | N | Y |
| `godbg> down` | — | `down` | 将当前栈帧下移一层 | Y | N | Y |
| `godbg> deferred` | — | `deferred` | 在某个 defer 调用的上下文中执行命令 | Y | N | Y |

这部分是跟调用栈相关的操作，bt 查看调用栈、frame 选择栈帧查看栈帧内的参数和变量状态，up、down 方便我们在调用栈中移动，本质上和 frame 操作一样。deferred 比较特殊，是面向 Go 语言 defer 函数的特别支持，一个函数可以有多个 defer 函数调用，`defer <n>` 可以方便地对第 n 个 defer 函数添加断点，并且能够在执行到该处时执行特定的命令，如打印 locals。

这些对于 Go 语言来说是比较常用的核心调试命令。`backtrace` 和它的别名 `bt` 已经可用；`stack` 按语义也应该是同一条命令的别名（dlv 中 `stack` 与 `bt` 就是同一条命令），但 godbgv2 目前还有一个同名的 `bt`/`stack` 桩，输入 `stack` 会命中这个桩，清理之后它们才会真正统一。`frame`、`up`、`down`、`deferred` 计划在后续实现，dlv 已经支持这些命令。

#### 源码相关操作

| godbg 命令 | 别名 | dlv 命令 | 描述 | 计划支持 | 已经支持 | dlv是否支持 |
| --- | --- | --- | --- | --- | --- | --- |
| `godbg> list [loc]` | ls、l | `list`（ls、l） | 按当前上下文或 locspec 展示源码，前后各 5 行，`=>` 标记当前行 | Y | Y | Y |
| `godbg> disass [address]` | dis、disassemble | `disassemble`（disass） | 反汇编；支持 `--max`、`--syntax`、`--clearall` | Y | Y | Y |
| `godbg> types` | — | `types` | 打印类型列表 | Y | N | Y |
| `godbg> funcs <regexp>` | fn | `funcs` | 按正则列出函数 | Y | Y | Y |
| `godbg> libraries` | — | `libraries` | 列出已加载的动态库 | N | N | Y |

这部分是跟源代码相关的操作，如查看源码、反汇编源码、查看类型列表、函数列表，以及源码依赖的共享库列表。这部分中 list、disassemble 是比较常用的操作，是我们重点介绍的对象。types、funcs 在我们介绍通过 DWARF 可以获取什么的用例演示时已经介绍过了。godbgv2 中 `funcs` 已经可用，`types` 计划在后续补齐；`libraries` 涉及动态库的加载与解析，不在本书的范围内；要实现它，需要遍历动态链接器的加载映射并定位已加载共享库的路径和地址范围，涉及动态加载器的细节，因此不纳入本书主线。

#### 脚本自动化调试

| godbg 命令 | 别名 | dlv 命令 | 描述 | 计划支持 | 已经支持 | dlv是否支持 |
| --- | --- | --- | --- | --- | --- | --- |
| `godbg> source` | — | `source` | 执行包含调试命令的脚本文件；godbgv2 没有会话内的 `source`，启动参数 `--init` 可以批量回放普通命令文件（面向测试），不支持 starlark 脚本 | N | N | Y |
| `godbg> sources` | — | `sources` | 打印源文件列表 | Y | N | Y |

自动化调试过程中，我们会写好一些调试命令，然后在调试会话中 source 后执行，这个用的可能不多，但是在特定场景下还是有点用处的。dlv 的 source 既可以执行 dlv 命令脚本，也可以执行 starlark 脚本。godbgv2 目前没有实现会话内的 `source`，不过启动参数 `--init` 已经能批量回放普通的命令文件，测试里用的就是它。对普通的命令脚本来说，这一功能实现起来并不复杂，照着 `--init` 的回放逻辑包装成 `source` 命令即可；真正麻烦的是 starlark 集成。

> ps：为什么 godbgv2 不实现 starlark 脚本？
>
> 1) 自动化调试可以通过编写普通的调试命令脚本来完成，这样已经具备了一定的自动化测试能力；godbgv2 的 `--init` 就是面向测试的命令文件回放，还不是通用的 `source`。
> 2) 但是这种方法没有 starlark 语言灵活。starlark 类似 Python，脚本中可以通过 binding 直接调用调试器的内置调试操作。
> 3) 在此基础上，配合 starlark 的可编程能力来处理调试命令的输入和输出，还能实现更多样的自动化。
>
> 本书会在 9.3.100 介绍在 Go 程序中如何集成 starlark。这个功能不算特别核心的调试能力，godbgv2 不实现 starlark，也不实现通用的 `source` 命令。读者如果要做到 dlv 那样，除了命令文件的回放，还需要补上 starlark 绑定和脚本执行，主要的工作量也在后者。

#### 其他一些操作

| godbg 命令 | 别名 | dlv 命令 | 描述 | 计划支持 | 已经支持 | dlv是否支持 |
| --- | --- | --- | --- | --- | --- | --- |
| `godbg> config` | — | `config` | 修改配置参数，如控制字符串等输出的显示长度；尚未实现，见 [#255](https://github.com/hitzhangjie/golang-debugger-book/issues/255) | Y | N | Y |
| `godbg> dump` | — | `dump` | 根据当前进程状态生成 core dump；尚未实现，见 [#258](https://github.com/hitzhangjie/golang-debugger-book/issues/258) | Y | N | Y |
| `godbg> edit` | — | `edit`（ed） | 用 `$DELVE_EDITOR` 或 `$EDITOR` 打开当前位置；暂不计划支持 | N | N | Y |
| `godbg> rebuild` | — | `rebuild` | 重新编译目标可执行文件并再次启动；尚未实现，见 [#256](https://github.com/hitzhangjie/golang-debugger-book/issues/256) | Y | N | Y |
| `godbg> exit` | — | `exit`（quit、q） | 退出调试会话，按启动方式执行清理（kill/detach） | Y | Y | Y |
| `godbg> help` | — | `help`（h） | 按分组显示命令帮助 | Y | Y | Y |

这些调试命令涉及到自定义配置、生成核心转储、查看或者修改源码、修改后重新编译，以及查看帮助、退出等操作。`exit` 和 `help` 已经可用。`config`、`dump`、`rebuild` 都已经列入后续计划，目前还没有实现，分别见 [#255](https://github.com/hitzhangjie/golang-debugger-book/issues/255)、[#258](https://github.com/hitzhangjie/golang-debugger-book/issues/258) 和 [#256](https://github.com/hitzhangjie/golang-debugger-book/issues/256)。其中 `config` 用于控制字符串长度等显示参数；`dump` 与前面启动调试时的 `godbg core` 一个负责写出 core 文件、一个负责读取并调试，正好组成一对；`rebuild` 则让调试器在修改源码后重新编译并启动目标，这在日常调试中很重要。`edit` 暂时不计划支持，因为它只是按当前文件位置拉起 `$DELVE_EDITOR` 或 `$EDITOR`，属于工作流上的便利，本身不增加新的核心调试能力；dlv 支持这条命令。若要实现，只需按当前停止位置取出文件与行号再启动外部编辑器，本身并不复杂。

要把这几条命令做到 dlv 的程度，工作量主要在于：`config` 需要一套配置文件系统和各命令对配置项的接入，`dump` 需要整理内存映射和各线程寄存器并写出 ELF core，`rebuild` 需要在重新构建后同步符号、断点并重启调试会话。相应 issue 中列出了具体的待办。

上述调试命令能力大致是一个现代 Go 符号级调试器所要支持的功能全集，可以达到工程上的应用要求了。如果读者有使用过 go-delve/delve，会发现上面的功能基本上全是 go-delve/delve 的调试命令；这里额外增加了一个受 gdb 启发的 ptype（在 godbgv2 中叫 `ptypes`）来打印类型详情。区别在于，表格把“本书计划支持什么”“godbgv2 现在支持到什么程度”和“dlv 是否支持”分成了三列，读者可以据此判断还差哪些能力。

> 写这本书的初衷是为了解释如何开发一款符号级调试器，而非为了写一个新的调试器。考虑到调试功能完整度、相关知识的覆盖度、工程的复杂度、个人时间有限等诸多因素，godbgv2 从零实现时仅支持 linux/amd64 下的核心功能，并提供 native backend；record & replay（rr）和 DAP 等内容放在扩展阅读里介绍。对照 dlv 的三列状态，读者可以清楚看到 godbgv2 已经具备哪些能力、还计划补哪些能力，以及哪些能力本书明确留作扩展。

### 还需要注意什么

做一个产品需要注重用户体验，做一个调试器也一样，需要站在开发者角度考虑如何让开发者用得方便、调试得顺利。我们梳理了这么多需要支持的调试命令，正是关注产品体验的体现。

我们提供了很多的调试命令，功能上是够用的。但是一个基于命令行实现的调试器，调试命令越丰富反而可能更像是负担，因为实现命令输入并不是一件轻松的事情。

我们要特别注意以下几点：

- 简化命令行输入，尤其是需要连续多次输入的情况；
- 方便查看命令帮助，相关的命令合理分组，编写精简有用的帮助信息；
- 方便观测多个变量，如执行期间观察、命中断点时观察、或者执行到某个 defer 函数时观察；
- 保证健壮性，调试期间调试器崩溃、导致进程崩溃、发现 DWARF 数据、Go AST 不兼容等等，导致无法顺利完成调试，应尽早发现并抛出问题，避免浪费开发者宝贵的时间。

#### 调试器的易用性

##### 调试命令众多，需要降低记忆、使用成本

- 首先调试器有很多调试命令，如何记忆这些命令是有一定的学习成本的，而基于命令行的调试器会比基于 GUI 的调试器学习曲线更陡；
- 基于命令行的调试器需考虑调试命令输入效率的问题，比如输入命令以及对应的参数。GUI 调试器在源码某行处添加一个断点通常是很简单的事情，鼠标点一下即可，但基于命令行的调试器则需要用户显式提供一个源码位置，如 `break main.go:15`，或者 `break main.main`；
- 调试器有诸多调试命令，需要考虑自动补全命令、自动补全参数，如果支持别名，将会是一个不错的选项。调试器还需要记忆上次刚使用过的调试命令，以方便重复使用，例如频繁地逐语句执行命令序列 `<next, next, next>`，可以通过 `<next, enter, enter>` 代替，回车键默认使用上次的命令，这样对用户来说更方便；
- 每一个命令、命令参数都应该有明确的 help 信息，用户可以通过 `help cmd` 来方便地查看命令 cmd 是做什么的，包含哪些选项、各个选项是做什么的。

目前 godbgv2 使用 cobra 管理命令、liner 提供交互，已经实现了命令名与别名补全、单会话历史以及回车重复上一条命令；参数级补全（如函数名、变量名）还没有实现。

##### 命令行调试器，需要能同时显示多个观测值

- 基于命令行的调试器，其 UI 基于终端的文本模式进行显示，而非图形模式，这意味着它不能像 GUI 界面一样非常灵活方便地展示多种信息，如同时显示源码、断点、变量、寄存器、调用栈信息等；
- 但是调试器也需要提供类似的能力，这样用户执行一条调试命令（如 next、step）后能观测到多个变量、寄存器的状态。且在这个过程中，用户应该是不需要手动操作的。且多个观测变量、寄存器值的刷新动作耗时要短，要和执行 next、step 的耗时趋近。

#### 调试器的扩展性

##### 命令、选项的扩展要有良好简洁的支持

- 调试器有多种启动方式，对应多个启动命令，如 `godbg exec <prog>`、`godbg debug <module>`、`godbg attach <pid>`、`godbg core <coredump>`，各自有不同的参数。此外调试器也有多种交互式的调试命令，如 `break <locspec>`、`break <locspec> if <expression>` 等，各自也有不同的参数。如何可扩展地管理这些命令及其选项是需要仔细考虑的；
- 命令的选项，尽量遵循 GNU/POSIX 选项风格，这更符合大家的使用习惯，且选项在可以消除歧义的情况下尽量同时支持长选项、短选项，给开发输入时提供更多的便利。

##### 调试器应满足个性化定义以满足不同调试习惯

- 好的产品塑造用户习惯，但是更好的习惯应该只有用户自己知道，一个可配置化的调试器是比较合适的，如允许用户自定义命令的别名信息，等等。

godbgv2 目前还没有实现配置文件系统，`config` 命令也还在计划中（见 [#255](https://github.com/hitzhangjie/golang-debugger-book/issues/255)），后续会补上。

##### 跨平台、支持不同调试后端、支持与IDE集成

- 调试器本身，可能需要考虑未来的应用情况，其是否具备足够的适应性以在各种应用场景中使用，如能否在 GoLand、VSCode 等 IDE 中使用，或者可能的远程调试场景等。这些也对调试器本身的软件架构设计提出了要求；
- 应该考虑将来扩展到 darwin、windows 以及 powerpc、i386 等不同的系统和平台，在软件设计时应提供必要的抽象设计，将抽象、实现分离；
- 调试器实现不是万能的，存在这样的场景我们需要借助其他调试器实现，来完成某种功能，原因可能是我们的实现不支持被调试程序所在的系统、平台，或者其他调试器实现方法更优，举个例子，Mozilla rr（record and replay），记录重放的实现比较复杂，gdb、lldb、dlv 的逆向调试基本上都是在 rr 基础上构建的。这就要求调试器要实现前后端分离式架构，而且后端部分接口与实现要分离，满足可替换，如能轻松地从 dlv 切换成 Mozilla rr。

#### 调试器的健壮性

- 调试器本身是依赖于一些操作系统能力的支持的，如 Linux ptrace 系统调用的支持，该系统调用的使用是有些约束条件的，比如 ptrace_attach 之后的 tracee 后续接收到的 ptrace requests 必须来自同一个 tracer。还有 syscall.Wait 系统调用时 Linux 平台的一些特殊情况……这类情况有不少，调试器应该考虑到这些情况做兼容处理；
- Go 调试器也依赖 Go 编译工具链生成的一些调试信息，不同的 Go 版本编译出的产物数据类型表示上、信号处理方面会有差异，调试器实现时应该考虑到这些情况做必要的处理，尽可能做到健壮。比如可以限制当前支持的 Go 工具链版本，如果编译产物对应的 Go 版本不匹配就放弃调试。

非功能性需求很多，我们从易用性，到命令管理的可维护性，到选型的规范性，到如何扩展到不同的操作系统、硬件平台、调试器后端实现，自身的健壮性等方面进行了描述。除了调试功能本身，这也是影响一个调试器能否被大家接受的很重要的因素。

### 本节小结

本节实际上是对接下来的 Go 符号级调试器 godbgv2 的功能型需求、非功能性需求进行了一个详细的分析，这些就是后续要逐个实现的目标。OK，接下来我们进入这些调试命令的设计实现部分，Let's Go！
