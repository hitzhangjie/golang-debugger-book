## Service层设计

调试器采用前后端分离式架构，前端和后端通过 Service 层进行通信。调试有本地调试、远程调试两种类型。从架构设计上，我们希望用一种统一的方式来处理调试请求和调试响应，因此这两种类型最终都可以以 API 调用的形式来请求调试服务。区别只在于本地调试、远程调试时，调试请求和响应是否要走网络。

- 远程调试：JSON-RPC over network；
- 本地调试：JSON-RPC over pipe，基于 `net.Pipe` 实现的 `preConnectedListener`，然后走统一的API调用形式。

### Service层要解决的问题

Service 层要解决的问题，可以归纳为以下几个方面：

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

RPC 是 client/server 架构设计中常见的一种通讯模式，它的理念是让 client 端能够像调用本地方法一样来完成对服务端同名接口处理函数的请求，底层的服务发现、频控、熔断、序列化、编解码、网络通讯等细节全部在桩代码以及更底层的框架中予以解决。后续如果需要，也可以在这一层自然地加上 telemetry 遥测、interceptors 拦截器等框架层能力。

对调试器前后端来说，通过 RPC 方式来通讯，通信模式更简单，客户端编码也更简单，整体的可理解性和可维护性也更好。实现上直接使用 Go 标准库提供的 JSON-RPC 支持即可；当然，如果 client、server 运行在相同 host 上时，也可以考虑基于 UnixConn 进行通信。

JSON-RPC 与语言无关。`net/rpc` 默认使用的 Gob 是 Go 专用编码，其他语言客户端通常不能直接解码；如果以后可能有 IDE 或其他语言客户端连接调试服务，JSON-RPC 更合适。

> 在本书配套的调试器实现 demo 中，网络通讯、RPC 是实现前后端分离式架构的基础。作者假定读者朋友已经掌握了 RPC 相关的知识，因此不会在本书正文部分对相关内容进行大篇幅的介绍。如您对相关内容感兴趣，可以自行从网络上检索相关资料。

### 本地调试：JSON-RPC over pipe

本地调试时调试器前后端该如何通讯呢？我们熟知的进程间通信手段有很多，比如 Linux 提供的 pipe、fifo、shm 等。其中管道（pipe）允许两个进程以类似读写文件的方式来交换数据，是一种简单直接的通信方式。

Go 标准库的 `net.Pipe()` 同样提供了一条全双工的管道，并返回两个 `net.Conn`。通过 `net.Conn` 的 Read、Write，就可以像进行网络操作一样，实现同一进程内的全双工通信。

<p align="center">
<img alt="service-pipelistener" src="assets/service-pipelistener.png" />
</p>

从图中可以看到，JSON-RPC over pipe 沿用了与前面 JSON-RPC over network 相同的 RPC 通信架构：client 与 server 的 RPC stub、JSON 编解码、`net.Conn` 接口等都没有变化，区别只在于最底层承载通信的 `net.Conn` 由 `net.TCPConn` 换成了 `net.Pipe()` 返回的管道，也就是通信媒介从网络变成了管道。

因此我们希望在这样的架构下，将基于网络和基于管道的 RPC 通信在编码层面尽可能地统一，让差异只存在于网络通信这一部分（即媒介是走网络还是走管道），其他部分完全一致，不需要写两套不同的代码。

要达到这一点，先看正常的网络通信：服务端和客户端遵循一套固定的模式，服务端先调用 `net.Listen` 得到 `net.Listener`，再调用 `Accept` 等待并接受连接，从而得到 `net.Conn`；客户端则通过 `net.Dial` 主动发起连接，同样得到 `net.Conn`。此后双方都只面对 `net.Conn` 进行读写。

而 `net.Pipe()` 虽然直接返回了可供读写的 `net.Conn`，但它本身只是两个已经连好的端点，并没有经过“监听—接受”和“拨号—连接”的过程。为了让本地调试的连接也能以同样的方式提供，就需要在 `net.Pipe()` 之上做一点包装：定义一个新的类型来适配服务端的 `net.Listener` 接口，即 `preConnectedListener`，其内部保存 `net.Pipe()` 返回的一端 `net.Conn`，每次调用 `Accept` 时直接返回这个已经建立好的连接；另一端则直接作为客户端的 `net.Conn`，客户端也就无需再调用 `net.Dial`。需要说明的是，这里只支持这一条预建连接，并不像网络通信那样能通过多次 `Accept`、`net.Dial` 建立多条连接：管道是面向流的， 如果是有多方读写统一端会导致数据读写错乱。

这样，本地调试虽然不走 `net.Listen(network, address)`，但服务端仍然通过 `Listener.Accept` 拿到连接，客户端也仍然持有一个 `net.Conn`，后续的 JSON-RPC 编解码与请求处理完全一致。远程调试和本地调试的差异收敛到连接的建立方式上，两边由此共用同一套连接与 RPC 通信架构。

### 有哪些RPC要支持

前端 UI 层设计中我们列出了一些调试命令，包括启动调试的一些子命令 `attach`、`exec`、`debug`，还有一些调试会话中的交互式命令 `break`、`continue`、`step`、`print`。这些调试命令执行时，调试器前端会调用对应的调试器后端的 1 个 或者多个相关的 API 接口，来请求调试器后端完成处理、获得 响应。

Service 层把这些能力收敛成一组前后端约定。前端接收并执行某个调试命令时，调用其中 1 个或者多个方法，并结合一些前端的计算、转换、展示，最终实现该调试命令。

godbgv2 的 `api.Client` 定义了会话管理、线程与寄存器控制、内存读写控制、反汇编、断点控制、执行控制、符号层解析等相关的接口。篇幅原因，我们只会列出分组中的代表性方法，完整方法列表及实现会在后续章节结合配套代码进行介绍。

```go
type Client interface {
	//---------------------- 会话管理 ------------------------//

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

	//---------------------- 线程与寄存器 ------------------------//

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

	//---------------------- 内存读写 ---------------------------//

	// ReadMemory 读取目标进程内存
	ReadMemory(addr uint64, size int) ([]byte, error)
	// WriteMemory 写入目标进程内存
	WriteMemory(addr uint64, data []byte) error
  	...

	//----------------------- 反汇编 ---------------------------//

	// CurrentPC 返回当前 PC
	CurrentPC() (uint64, error)
	// Disassemble 反汇编指定地址附近的指令
	Disassemble(addr, max uint64, syntax string) ([]AsmInstruction, error)
	// DisassembleWithBreakpointCleared 反汇编时临时还原断点处的原始指令
	DisassembleWithBreakpointCleared(addr, max uint64, syntax string) ([]AsmInstruction, error)
  	...

	//------------------------ 断点控制 ------------------------//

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

	//------------------------ 执行控制 ------------------------//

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

    //------------------------ 符号层转换 ------------------------//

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

### 示例代码

`api.Client` 接口描述了调试器前后端都要实现的 RPC 方法，该接口的完整定义详见 godbgv2 tag `ch9.1.3`。下面结合源码介绍调试器前端发起一个调试动作时，调试请求是如何从前端发往后端的，也就是 JSON-RPC over network、JSON-RPC over pipe 的实现，相关代码见 `pkg/service/rpc`、`pkg/service/listenerpipe.go` 和 `pkg/service/wire.go`（远程服务端监听装配见 `main.go`）。本节先不关注后端对特定调试请求的处理逻辑。

#### JSON-RPC over network 与 JSON-RPC over pipe

远程调试和本地调试共用同一套基于 Go 标准库 `net/rpc/jsonrpc` 的 RPC 服务与编解码，这部分实现位于 `pkg/service/rpc`，差异只在底层连接如何建立。调试器前端通过 `api.Client` 发起调用，调试器后端在连接建立后接收请求并提供服务。两种传输方式最终都把前端包装成同一个 `api.Client`，后端也继续复用同一套 JSON-RPC 服务逻辑。

远程调试走 JSON-RPC over network，基于标准库的 TCP 监听与拨号。调试器后端在 `main.go` 的 `ServeHeadless` 中通过 `net.Listen("tcp", listenAddr)` 创建 `net.Listener`，再交给 `rpc.Accept(rpc.NewServer(dbg), ln)` 接收连接，随后由 `ServeConn` 使用 `jsonrpc.NewServerCodec` 提供服务。调试器前端则在 `WireRemote` 中通过 `rpc.DialJSONRPC("tcp", addr)` 连接服务端，这个函数封装的是标准库 `jsonrpc.Dial`，连接成功后再用 `rpc.NewClientFrom` 包装成 `api.Client`。

```go
// main.go

cmd.ServeHeadless = func(listenAddr string) error {
	ln, err := net.Listen("tcp", listenAddr)
	if err != nil {
		return err
	}
	fmt.Printf("godbg headless server listening on %s\n", ln.Addr())
	rpc.Accept(rpc.NewServer(dbg), ln)
	return nil
}
```

```go
// pkg/service/rpc/codec.go

func NewJSONClient(conn io.ReadWriteCloser) *rpc.Client {
	return jsonrpc.NewClient(conn)
}

func DialJSONRPC(network, address string) (*rpc.Client, error) {
	return jsonrpc.Dial(network, address)
}

func ServeConn(server *rpc.Server, conn io.ReadWriteCloser) {
	server.ServeCodec(jsonrpc.NewServerCodec(conn))
}

func Accept(server *rpc.Server, ln net.Listener) {
	for {
		conn, err := ln.Accept()
		if err != nil {
			log.Print("rpc.Serve: accept:", err.Error())
			return
		}
		go ServeConn(server, conn)
	}
}
```

本地调试走 JSON-RPC over pipe。`WireLocal` 基于封装了 `net.Pipe()` 的 `listenerPipe`，也就是前文所说的 `preConnectedListener`。`NewListenerPipe()` 创建进程内管道，返回实现 `net.Listener` 的 `ln` 和客户端一端连接 `cli`。调试器后端同样通过 `rpc.Accept(rpc.NewServer(dbg), ln)` 在后台 goroutine 中接收这条预建连接，从而复用远程模式的整套服务端逻辑。调试器前端直接拿另一端 `cli`，经 `rpc.NewJSONClient(cli)` 和 `rpc.NewClientFrom` 包装成 `api.Client`。

```go
// pkg/service/wire.go

func WireLocal(dbg *debugger.Debugger) (api.Client, error) {
	ln, cli, err := NewListenerPipe()
	if err != nil {
		return nil, err
	}

	server := rpc.NewServer(dbg)
	go rpc.Accept(server, ln)

	return rpc.NewClientFrom(rpc.NewJSONClient(cli)), nil
}

func WireRemote(addr string) (api.Client, error) {
	cli, err := rpc.DialJSONRPC("tcp", addr)
	if err != nil {
		return nil, err
	}
	return rpc.NewClientFrom(cli), nil
}
```

#### listenerPipe 的设计

`net.Pipe()` 会直接返回两条已经连好的 `net.Conn`，中间没有 `Accept` 过程。`listenerPipe` 把服务端一端连接预置进 channel，再由 `Accept` 取出并返回，从而适配 `net.Listener` 接口，让本地调试也能无缝接入 `rpc.Accept`。

```go
// pkg/service/listenerpipe.go

type listenerPipe struct {
	ch   chan net.Conn
	once chan struct{}
}

func (l *listenerPipe) Accept() (net.Conn, error) {
	select {
	case c := <-l.ch:
		return c, nil
	case <-l.once:
		return nil, net.ErrClosed
	}
}

func (l *listenerPipe) Close() error {
	select {
	case <-l.once:
	default:
		close(l.once)
	}
	return nil
}

func (l *listenerPipe) Addr() net.Addr { return pipeAddr{} }

type pipeAddr struct{}

func (pipeAddr) Network() string { return "pipe" }
func (pipeAddr) String() string  { return "pipe" }

func NewListenerPipe() (net.Listener, net.Conn, error) {
	srv, cli := net.Pipe()
	l := &listenerPipe{
		ch:   make(chan net.Conn, 1),
		once: make(chan struct{}),
	}
	l.ch <- srv
	return l, cli, nil
}
```

#### 前端与后端的 RPC 桩代码

连接就绪之后，调试请求由两端的 RPC 桩代码来传递。以 `Continue` 为例，先看调试器前端的客户端桩代码。`pkg/service/rpc/client.go` 中的 `Client.Continue` 会通过 `c.c.Call("Debugger.Continue", ...)` 向后端发起请求。

```go
// pkg/service/rpc/client.go

func (c *Client) Continue() (*api.StopInfo, error) {
	var reply ContinueReply
	err := c.c.Call("Debugger.Continue", &ContinueArgs{}, &reply)
	return reply.Stop, err
}
```

再看调试器后端的服务端注册与桩代码。`pkg/service/rpc/server.go` 中的 `NewServer` 通过 `RegisterName("Debugger", ...)` 注册服务；收到 `Continue` 请求后，`serverImpl.Continue` 会把它转发给 `debugger.Debugger` 处理。后端具体的调试逻辑本节不展开。前端桩代码负责把调试动作以 RPC 请求发给后端，后端桩代码负责把请求转交给 `debugger.Debugger`，前后端由此通过 Service 层解耦。

```go
// pkg/service/rpc/server.go

type ContinueArgs struct{}

type ContinueReply struct{ Stop *api.StopInfo }

type serverImpl struct {
	dbg *debugger.Debugger
}

func NewServer(dbg *debugger.Debugger) *rpc.Server {
	s := rpc.NewServer()
	if err := s.RegisterName("Debugger", &serverImpl{dbg: dbg}); err != nil {
		panic(err)
	}
	return s
}

func (s *serverImpl) Continue(args *ContinueArgs, reply *ContinueReply) error {
	stop, err := s.dbg.Continue()
	reply.Stop = stop
	return err
}
```

### 本节小结

本节介绍了调试器前后端分离式架构下 Service 层的设计，包括了远程调试、本地调试时的设计说明，最后也给出了我们要支持的代表性的 RPC 接口，换言之我们接下来的任务就是在前后端去实现这些 RPC 接口。

下一节我们介绍后端符号层设计， 介绍调试器后端如何利用 DWARF 调试信息，建立起指令地址与源码层面视图之间的转换关系。第 8 章已经系统介绍过 DWARF 调试信息标准，以及 Go 中如何读取、解析和应用这些信息。接下来我们就来看看，在符号级调试器的整体架构中如何设计符号层——有了它，机器视图与源码视图之间就有了桥梁。
