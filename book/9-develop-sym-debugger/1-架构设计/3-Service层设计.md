## Service层设计

<img alt="arch" src="assets/debugger-arch.png" width="700px" />

调试器采用前后端分离式架构，前端和后端通过 Service 层进行通信。调试有本地调试、远程调试两种类型。从架构设计上，我们希望用一种统一的方式来处理调试请求和调试响应，因此这两种类型最终都可以以 API 调用的形式来请求调试服务。区别只在于本地调试、远程调试时，调试请求和响应是否要走网络。

- 远程调试：JSON-RPC over network；
- 本地调试：JSON-RPC over pipe，基于 `net.Pipe` 实现的 `preConnectedListener`，然后走统一的API调用形式。

### Service层要解决的问题

Service 层要回答的问题，可以归纳为以下几个方面：

1. 通信方式：本地调试和远程调试下，前后端分别如何通信，能否共用一套机制；
2. 接口形态：调试动作怎样收敛成统一的 API 调用，让本地调试与远程调试只在底层连接上有差别；
3. 协议选择：接口用什么协议和编码承载，是否需要考虑其他语言编写的客户端接入；
4. 能力边界：前端的一条调试命令对应后端的哪些 API，Service 层需要向上暴露哪些能力。

这些问题可以归结为前后端之间“怎么连”和“调用什么”两件事：前者对应远程调试和本地调试的通信方式，后者对应 Service 层要定义的一组 RPC 接口。下面先介绍远程调试和本地调试，再列出需要支持的 RPC 能力。

### 远程调试：JSON-RPC over network

概要设计中提到了远程调试情况下，调试器前后端需要通过网络进行通信，我们采用 JSON-RPC 的方式来实现前后端的通讯。远程调试情况下，调试器前后端 Service 层的设计如下。

<p align="center">
<img alt="service-jsonrpc" src="assets/service-jsonrpc.png" />
</p>

RPC 是 client/server 架构设计中常见的一种通讯模式，它的理念是让 client 端能够像本地方法调用一样来完成对服务端同名接口处理函数的请求，底层的服务发现、频控、熔断、序列化、编解码、网络通讯等细节全部在桩代码以及更底层的框架中予以解决。

我们希望让调试器前后端通过 RPC 方式来通讯。RPC 的通信模式更简单，客户端编码也更简单，可理解性和可维护性更好。后续如果需要，还可以在这一层自然地加上 telemetry 遥测，或者在 RPC 调用前后加上 interceptors 拦截器。实现上直接使用 Go 标准库提供的 JSON-RPC 支持即可。当然了，如果 client、server 运行在相同 host 上时，也可以考虑基于 UnixConn 进行通信。

JSON-RPC 与语言无关。`net/rpc` 默认使用的 Gob 是 Go 专用编码，其他语言客户端通常不能直接解码；如果以后可能有 IDE 或其他语言客户端连接调试服务，JSON-RPC 更合适。

> 在本书配套的调试器实现 demo 中，网络通讯、RPC 是实现前后端分离式架构的基础。作者假定读者朋友已经掌握了 RPC 相关的知识，因此不会在本书正文部分对相关内容进行大篇幅的介绍。如您对相关内容感兴趣，可以自行从网络上检索相关资料。

### 本地调试：JSON-RPC over net.Pipe

本地调试时调试器前后端该如何通讯呢？我们熟知的进程间通信手段有很多，比如 pipe、fifo、shm 等。而在 go 程序中，goroutines 之间通讯广泛采用通信串行处理的思想（Communicating Sequential Processes，简称 CSP），即通过 chan 通信。

Go 标准库的 `net.Pipe()` 会准备好一条全双工的管道，并返回两个 `net.Conn`。这样就可以通过 `net.Conn` 的 Read、Write，像进行网络操作一样，实现同一进程内的全双工通信。

所以从设计图上来看，通过 `net.Pipe` 进行通信，与通过 JSON-RPC 通讯时的差异并不是很明显。具体差异主要体现在，它不走网络。这样统一于 `net.Conn` 的通信操作，使得我们在编码实现调试器前后端通讯时会更清晰简洁。本地调试同样走 JSON-RPC，只是底层连接换成了 `net.Pipe`。

<p align="center">
<img alt="service-pipelistener" src="assets/service-pipelistener.png" />
</p>

然后，我们需要再考虑下面几个问题，`net.Pipe()` 虽然返回了 `net.Conn` 供我们进行全双工通信，但是：

- 服务端往往是先创建 `net.Listener` 然后 Accept 客户端连接请求才能创建 `net.Conn`；

  我们可以创建一个实现了 `net.Listener` 接口的新类型 `preConnectedListener`，其内部保存 `net.Pipe()` 返回的一个 `net.Conn`，每当调用 Accept 的时候直接返回该保存的 `net.Conn` 即可。
- 客户端往往是通过 `net.Dial` 然后才能创建 `net.Conn`；

  `net.Pipe()` 返回的另一个 Conn 作为 client 的 `net.Conn`，client 就不用 `net.Dial` 来创建连接了。

这样，当本地调试时，我们就不通过 `net.Listen(network, address)`，而是通过实现了 `net.Listener` 的 `preConnectedListener` 来完成连接建立。本地调试和远程调试由此共用同一套连接与 RPC 通信架构。

### 有哪些RPC要支持

前端 UI 层设计中我们列出了一些调试命令，包括启动调试的一些子命令 `attach`、`exec`、`debug`，还有一些调试会话中的交互式命令 `break`、`continue`、`step`、`print`。这些调试命令执行时，调试器前端会调用对应的调试器后端的 1 个 API 接口或者多个相关的 API 接口，来请求调试器后端完成响应处理。

Service 层把这些能力收敛成一组前后端约定。前端接收并执行某个调试命令时，调用其中 1 个或者多个方法，并结合一些前端的计算、转换、展示，最终实现该调试命令。

godbgv2 的 `api.Client` 定义了会话管理、线程与寄存器控制、内存读写控制、反汇编、断点控制、执行控制、符号层解析等相关的接口。篇幅原因，我们只会列出分组中的代表性方法，完整方法列表及实现会在后续章节结合配套代码进行介绍。

```go
type Client interface {
	// 会话管理
	// Launch 启动并跟踪进程
	Launch(kind Kind, cmd string, args []string, opts *LaunchOptions) (int, error)
	// Attach 附加到已运行进程
	Attach(pid int) ([]int, error)
	// Detach 分离被调试进程
	Detach() error
	// State 查询当前会话状态
	State() (*State, error)
	// Kill 结束被调试进程
	Kill() error
  	...

	// 线程与寄存器
	// CurrentThread 返回当前线程
	CurrentThread() (int, error)
	// Threads 返回全部线程
	Threads() ([]Thread, error)
	// SwitchThread 切换当前线程
	SwitchThread(tid int) (*Thread, error)
	// ReadRegs 读取线程寄存器
	ReadRegs(tid int) (*Registers, error)
	// WriteRegs 写回线程寄存器
	WriteRegs(tid int, regs *Registers) error
  	...

	// 内存
	// ReadMemory 读取目标进程内存
	ReadMemory(addr uint64, size int) ([]byte, error)
	// WriteMemory 写入目标进程内存
	WriteMemory(addr uint64, data []byte) error
  	...

	// 反汇编
	// CurrentPC 返回当前 PC
	CurrentPC() (uint64, error)
	// Disassemble 反汇编指定地址附近的指令
	Disassemble(addr, max uint64, syntax string) ([]AsmInstruction, error)
	// DisassembleWithBreakpointCleared 反汇编时临时还原断点处的原始指令
	DisassembleWithBreakpointCleared(addr, max uint64, syntax string) ([]AsmInstruction, error)
  	...

	// 断点
	// AddBreakpoint 在指定地址添加断点
	AddBreakpoint(addr uint64) (*Breakpoint, error)
	// CreateBreakpoint 按位置描述创建断点
	CreateBreakpoint(loc, cond, name string) ([]Breakpoint, error)
	// ListBreakpoints 列出全部断点
	ListBreakpoints() ([]Breakpoint, error)
	// ClearBreakpoint 清除指定断点
	ClearBreakpoint(id uint64) (*Breakpoint, error)
	// ToggleBreakpoint 翻转断点的启用状态
	ToggleBreakpoint(id uint64) error
	// Trace 按函数名模式设置跟踪点
	Trace(pattern string) ([]Tracepoint, error)
	// Watch 在指定地址设置监视点
	Watch(addr uint64, mode string) (*Watchpoint, error)
	...

	// 执行控制
	// Step 单步执行
	Step(tid int) error
	// Continue 继续执行
	Continue() (*StopInfo, error)
	// StepOut 执行到当前函数返回
	StepOut() (*StopInfo, error)
	// Goroutines 列出全部 goroutine
	Goroutines() ([]Goroutine, error)
	// SwitchGoroutine 切换当前 goroutine
	SwitchGoroutine(sel string) (*Goroutine, error)
	// Call 在调试会话中调用函数
	Call(name string, args []int64) (*CallResult, error)
	...

	// 符号层
	// ListFunctions 列出全部函数
	ListFunctions() ([]Function, error)
	// FindFunction 按名称查找函数
	FindFunction(name string) (*Function, error)
	// PCToLine 把 PC 对应到源码位置
	PCToLine(pc uint64) (string, int, error)
	// PrintVariable 打印变量
	PrintVariable(name string) (*Variable, error)
	// Backtrace 回溯当前调用栈
	Backtrace() ([]Frame, error)
	// ListSource 列出指定位置附近的源码
	ListSource(loc string) (*ListSourceResult, error)
	// SetVariable 修改变量的值
	SetVariable(expr string, value uint64) error
  	...
}
```

您可能会略感惊讶，怎么需要这么多接口？如果我们是做个玩具，那它会相对来说比较简单，要实现的接口也会比较少。但如果我们是做个达到可用水准的工具，肯定就没那么简单了。上述接口还只是我们示例工程 godbgv2 为了演示最核心的调试能力所必须支持的接口。如果要实现 delve 那样更加完备的调试能力，需要扩展支持的能力就更多了。

### 本节小结

本节介绍了调试器前后端分离式架构下 Service 层的设计，包括了远程调试、本地调试时的设计说明，最后也给出了我们要支持的 RPC 能力分组，换言之我们接下来的任务就是在前后端去实现这些 RPC 接口。

下一节我们介绍后端符号层设计，讲调试器后端如何利用 DWARF 调试信息，建立起指令地址与源码层面视图之间的转换关系。第 8 章已经系统介绍过 DWARF 调试信息标准，以及 Go 中如何读取、解析和应用这些信息。接下来我们就来看看，在符号级调试器的整体架构中如何设计符号层——有了它，机器视图与源码视图之间就有了桥梁。
