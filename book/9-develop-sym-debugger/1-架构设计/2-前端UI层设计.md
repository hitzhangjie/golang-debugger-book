## 前端UI层设计

联想下调试器的整体架构设计，前后端分离式架构中，前端部分主要包括两部分：

- UI层为用户提供调试相关的界面交互逻辑；
- Service层完成与调试器后端实现的通信，完成对被调试进程的各种控制；

Service层的设计统一在《Service层设计》一节描述，本节只讨论UI层。本节及后面各节的配套实现是 godbgv2。

### UI层要解决的问题

UI 层要回答的问题，可以归纳为以下几个方面：

1. 调试入口：用户怎样启动一次调试——附加到正在运行的进程、启动指定的可执行文件，还是连接远程调试服务；
2. 命令集合：进入调试会话后要支持哪些调试命令，这些命令如何分组，怎样提供帮助信息和别名；
3. 命令管理：启动调试的命令和会话中的调试命令如何组织，用户输入如何解析并分发到对应的处理逻辑；
4. 用户交互：怎样读取用户输入，怎样支持历史记录与自动补全，怎样把调试结果和日志呈现给用户；
5. 输入输出归属：被调试进程和调试器都要使用 stdin/stdout/stderr 时，怎样避免两者的输入输出互相干扰；
6. 界面形态：本书的配套实现采用哪种界面，图形化界面与命令行界面各自的价值与取舍是什么。

可以看出，UI 层只关心“用户怎样表达调试意图、调试结果怎样展示”，具体的执行控制、符号解析都交给后端完成，前后端之间通过 Service 层通信。下面按界面形态、命令能力和交互设计几块展开。

### 图形化调试界面

对于图形化的调试界面，包括：

- 将终端从文本模式调整为图形模式，以可视化的方式进行调试，这类支持库包括 ncurses 等；
- 使用图形库设计实现的图形化调试界面，如 gdlv 基于 nuklear 图形库实现；
- 在 IDE 中实现调试插件，如 VSCode 中自带的或者第三方的调试插件，使用 JS 或者 TS 实现调试界面；

图形化调试界面的内容不在我们的详细讨论范围内，我们只是罗列下，这是一个可以扩展的方向。

图形化界面调试，相比于终端中文本模式的命令行界面调试，有着非常大的优势，它可以一次性展示更多内容。命令行调试界面要支持的操作，图形化界面下肯定要都应该支持，但是图形化界面可以同时展示的东西更多，理论上UI层的设计上也会需要更细腻。

### 命令行调试界面

我们本章要实现的Go调试器，最终形态是一个在终端文本模式下的命令行调试器，以文本模式的形式与用户交互，获取用户输入的调试命令，转换成对应的调试动作执行，并将结果以文本模式的形式显示出来。

> 终端可以工作在文本模式，或者图形模式下，我们这里采用文本模式。其实主流的命令行调试器gdb、lldb、dlv等都是工作在终端文本模式下。

命令行调试相比图形化调试有其独特的优缺点：

**优势：**

1. 跨平台一致性：文本模式调试界面在不同操作系统上表现一致，不需要为不同平台开发特定的图形界面
2. 资源占用少：不需要加载图形库，对系统资源要求更低
3. 远程调试友好：在远程服务器或容器环境中，文本模式更容易通过SSH等远程连接使用
4. 可脚本化：命令行操作更容易被脚本化，便于自动化调试流程
5. 学习曲线统一：一旦掌握命令行调试，可以快速适应不同的命令行调试工具

**劣势：**

1. 信息展示受限：一次只能展示有限的信息，需要频繁切换视图
2. 命令记忆负担：需要开发者熟记各种调试命令及其参数
3. 操作效率：输入命令通常比点击图形界面按钮更耗时
4. 可视化效果差：难以直观地展示复杂的数据结构或调用关系
5. 新手友好度低：对初学者来说，命令行界面可能显得不够直观和友好

### 调试命令支持

go符号级调试器的功能性需求，大家联想下常见调试器的使用经历，这个是比较直观的。UI 层设计上，启动调试有多种操作，进入调试会话后还有各类调试命令。

#### 启动调试支持多种调试对象类型

| 命令          | 描述                          |
| ------------- | ----------------------------- |
| godbg attach  | 调试一个正在运行中的process   |
| godbg exec    | 启动并调试指定的go executable |
| godbg debug   | 调试当前go main module        |
| godbg core    | 启动并调试指定的coredump      |
| godbg connect | 连接远程调试服务端            |
| godbg version | 打印版本信息                  |

`exec`、`attach`、`debug` 支持 `--headless` 选项，以调试服务端的方式运行，再由 `godbg connect` 连接后进入调试会话。

#### 调试会话支持多种调试命令

进入调试会话后，准备支持下面几类调试命令。每个分类下只列出几个代表性命令，完整命令清单见《核心调试命令》（9.2.00）。

**1 运行程序**

| 命令     | 别名 | 描述                   |
| -------- | ---- | ---------------------- |
| continue | c    | 运行到下一个断点处     |
| next     | n    | 单步执行，跳过函数调用 |
| step     | s    | 执行一条指令           |
| stepout  | so   | 执行到当前函数返回     |
| ...      |      |                        |

**2 操作断点**

| 命令        | 别名 | 描述                   |
| ----------- | ---- | ---------------------- |
| break       | b    | 添加断点               |
| breakpoints | bp   | 列出全部断点           |
| clear       |      | 移除指定编号的断点     |
| condition   | cond | 设置或清除断点激活条件 |
| ...         |      |                        |

**3 查看程序变量和内存**

| 命令  | 别名 | 描述           |
| ----- | ---- | -------------- |
| print | p    | 求值并打印变量 |
| pmem  |      | 查看内存数据   |
| pregs |      | 查看寄存器数据 |
| set   |      | 修改变量值     |
| ...   |      |                |

**4 列出并切换线程和 goroutine**

| 命令       | 别名 | 描述                     |
| ---------- | ---- | ------------------------ |
| goroutine  | gr   | 显示或切换 goroutine     |
| goroutines | grs  | 列出全部 goroutine       |
| thread     | tr   | 切换调试上下文到指定线程 |
| threads    |      | 列出全部线程             |
| ...        |      |                          |

**5 查看调用栈并选择栈帧**

| 命令      | 别名 | 描述                 |
| --------- | ---- | -------------------- |
| backtrace | bt   | 打印当前线程的调用栈 |
| frame     |      | 切换当前栈帧         |
| ...       |      |                      |

**6 其他命令**

| 命令   | 别名   | 描述               |
| ------ | ------ | ------------------ |
| list   | ls / l | 显示位置附近的源码 |
| disass | dis    | 反汇编机器指令     |
| help   | h      | 打印帮助信息       |
| exit   |        | 结束调试会话       |
| ...    |        |                    |

### 调试命令管理

需要支持的调试功能众多，我们前面做需求分析时对需要支持的调试命令进行了整理，并将它们按照调试动作的类型进行了分组。

这些要支持的调试命令，根据使用的阶段可以分成两类。一类属于如何发起调试，一类属于在调试会话中如何读写、控制被调试进程状态。这样的话，我们在进行命令管理的时候就要注意区分为两组不同的命令。

在进行指令级调试器设计实现时，我们采用 cobra 命令行框架来组织命令。启动调试的命令、调试会话中的调试命令，这些命令我们都是用 cobra 来管理的，只不过分了两级来管理，这种设计方式更优雅简单。

```go
rootCmd.AddCommand(execCmd)
rootCmd.AddCommand(attachCmd)
```

当调试器正常attach到被调试进程后，我们会紧接着启动一个调试会话DebugSession，其实这个DebugSession内部能运行的所有调试命令，也是由cobra命令行框架管理的，每个调试会话内部都有一个 `root *cobra.Command`，我们在这个root上注册了一系列调试命令。

```go
debugRootCmd.AddCommand(breakCmd)
debugRootCmd.AddCommand(clearCmd)
...
debugRootCmd.AddCommand(nextCmd)
```

#### 命令分组

调试会话中的命令数量较多，为了方便查看帮助信息，这些命令按功能进行了分组。用户输入 `help` 时，命令会按照所属分组汇总显示：

- **[breaks]**：断点相关，如 `break`、`breakpoints`、`clear`、`...`
- **[source]**：源码相关，如 `list`、`disass`、`...`
- **[execute]**：执行控制相关，如 `continue`、`step`、`next`、`...`
- **[info]**：信息查看相关，如 `backtrace`、`print`、`pmem`、`...`
- **[other]**：其余命令，如 `exit`、`help`、`...`

输入 `help <cmd>` 时，会显示该命令的详细帮助信息。

### 用户交互设计

这里与用户的交互，主要涉及到用户的输入、调试器的输出两部分。

#### 用户输入

当执行attach或exec启动调试之后，会启动一个调试会话，其实就是一个可以输入调试命令、展示调试结果的命令行窗口：

- 用户可以在stdin输入调试命令及其参数，然后等待调试器执行对应的调试动作（如读写内存），然后等待调试器结果，结果会输出到stdout；
- 用户可以输入 `help`命令查看当前调试器支持哪些调试命令，这些命令将按照所属的分组进行汇总显示，如断点相关、运行暂停相关、数据读写相关、goroutine相关、stack等分组；
- 用户也可以输入 `help subcmd`来显示某个特定命令的详细帮助信息，此时会显示subcmd的各个参数的帮助信息；
- 用户可以输入调试命令的别名，而非完整的命令名，以简化命令输入；
- 用户可以直接键入回车键Enter，来重复执行上一次输入的调试命令，这在执行next、step时将非常有用；
- 为了方便用户输入过去输入过的调试命令，我们还可以记录用户输入过的命令，并允许用户通过方向键up/down来选择过去输入过的命令，并且还可以允许自动补全，以简化命令输入；
- 当用户向结束调试时，可以通过ctrl+c或者exit、quit等命令结束调试；

用户的输入动作都是非常简单的在stdin上的行输入，在调试会话启动后，我们就可以启动一个for-loop来不停地读取stdin上的行输入，当读取到一个完整的行之后，我们就将输入信息进行解析，解析成命令、及参数，这里的命令也可能是别名。然后查找所有的命令中哪个命令的别名与用户输入相同，一旦找到该命令，则执行命令关联的处理函数，完成调试动作。

关于这里的输入逻辑，接下来将使用[peterh/liner](https://github.com/peterh/liner)这个第三方库来方便地管理用户输入、执行输入处理、记录历史输入、输入自动补全等功能。

#### 调试器输出

调试器的输出信息，包括执行日志，以及调试命令的结果。为了把调试器自身的诊断信息和正常的调试输出区分开，日志默认输出到stderr，调试命令的结果则输出到stdout。

- 本地调试时，调试器前端、后端的日志都输出到stderr，调试结果首先是由backend发送给frontend，frontend做些数据转换之后就输出到stdout显示出来；
- 远程调试时（或者是同一个机器也是起了前端、后端两个进程时），调试器前端、后端的日志各自输出到对应终端的stderr，如果是在两个不同的终端中运行，那么日志输出到对应的终端中。对于调试结果则由backend发送给frontend，最终由frontend显示在其对应的终端中。
- 对于frontend、backend对应的日志如果不关心，默认只输出错误级别的日志，Debug、Info级别的诊断信息不会输出；需要排查问题时可以通过 `--log` 打开调试日志，并通过 `--log-output` 将日志输出到指定文件。
- 个别输出信息可能需要颜色高亮，如执行 `l main.go:10`这样来查看源代码时，我们希望能根据源代码中不同的关键字、语句、注释、字符串、当前执行到的源码行等能像IDE中那样有个不同颜色的高亮显示，这样对于用户而言无意是更加友好的。这就意味着我们需要对源代码进行必要的AST分析统计出有哪些词素需要高亮显示。

#### 输入输出重定向

对于被调试进程而言，它可能需要从stdin读取输入，向stdout、stderr输出信息，但是调试器进程本身也存在类似的需要。

这样就产生了读写冲突，问题来了：

- 当用户在stdin输入时，究竟是将输入内容给调试器呢，还是给被调试进程呢？
- 当在stdout、stderr有输出时，输出信息是来自调试器呢，还是来自被调试进程呢？

godbg通过exec或debug启动tracee时，两者的0、1、2号fd默认都指向同一个终端：`launchCommand`把子进程的Stdin、Stdout、Stderr设为`os.Stdin`、`os.Stdout`、`os.Stderr`，tracee因此继承了这些fd（若godbg自身的fd已被重定向，继承到的自然也是对应文件或管道）。不同的是它们所属的进程组：典型交互式shell下godbg位于前台进程组，而godbgv2以`Setpgid: true`、`Foreground: false`启动的tracee位于新建的后台进程组。attach不会改变tracee已有的fd。

终端按作业控制规则决定谁能读：只有前台进程组可以从控制终端读取；后台进程组读stdin时会收到SIGTTIN信号并停止（默认行为）。所以调试提示符下键入的内容会被godbg的stdin读走；tracee若去读自己的stdin，默认会被停下，而不是拿到这些输入（除非把它调到前台进程组，或通过另一个终端交给它）。输出侧则默认不受这一限制：终端有一个名为TOSTOP的termios标志（可以理解成一个开关），它决定后台进程组写终端时是否收到SIGTTOU信号；该标志默认关闭，所以后台进程组也能向终端写，两边的输出都会出现在同一个终端上并按写入顺序交错。普通文件和管道没有终端的前后台进程组概念，读不会被SIGTTIN停止，写也不受TOSTOP约束。

这里只点出终端作业控制的关键结论，背后涉及的伪终端、控制终端、会话与进程组、SIGTTIN/SIGTTOU等信号，以及termios中的TOSTOP等概念，这里不再展开，感兴趣的读者可以进一步了解。

为了解决这个问题，我们需要为被调试进程提供输入、输出重定向的能力，比如 `godbg exec ./main -r stdin:/path-to/fin -r stdout:/path-to/fout -r stderr:/path-to/ferr` 。

调试期间，当希望观察被调试进程要读取什么数据、是否在等待数据输入、是否读取成功时，就可以通过 `tail -f /path-to/fout /path-to/ferr` 来观察，通过 `echo data >> /path-to/fin` 来输入。

#### 脚本化交互与会话复用

调试会话启动之后，用户最直接的交互方式，是在前端界面中显式输入调试命令，再等待调试器执行对应动作并展示结果。除此之外，实际排查问题时往往还需要一些更友好的交互方式。比如，希望把当前调试会话保存下来，之后再从这里还原并继续调试；或者把一次完整的调试过程沉淀下来，分享给其他人一起协助定位问题。这些都属于交互层面的能力，用来补足单纯靠手工逐条输入命令的不足。

前面介绍命令行调试界面时提到过，命令行操作更容易被脚本化，便于自动化调试流程。delve 允许用户编写 Starlark 脚本来完成这类操作：在调试会话内执行 `source /path-to/your.star`，即可自动跑完脚本中编排好的调试步骤。Starlark 脚本里可以调用 delve 预先支持好的一些函数，例如 `dlv_command("会话中的调试命令")` 用来执行调试命令；这些调用最终仍会转换成前后端之间的 API 调用，落到调试器后端去执行。

把调试会话保存、还原，以及用脚本把完整调试过程复现出来，是对显式命令输入的有益补充，也是命令行调试器在交互层可以继续扩展的方向。本章配套实现 godbgv2 以核心调试能力为主，这类脚本化交互适合作为扩展方向来理解。

### 示例代码

这部分实现与 5.7 节类似，稍有不同，比如第 9 章多了 headless 分支，并把 `api.Client` 注入命令层。为了保持本节内容完整、方便读者连贯阅读，这里再完整梳理一遍，即便与 5.7 节有些许重复。

UI 层的命令树和交互循环在实现指令级调试器时就已经搭好，本节不再重复实现某个具体调试命令。下面从 godbgv2 的 `cmd/` 和 `cmd/debug/` 中摘出三段代码，分别对应会话入口、命令组织和输入分发。

#### 启动命令如何进入会话

进程级命令（`exec`、`attach`、`debug`、`core`）启动目标后，统一进入 `startDebugSession`。这里先判断是否以 headless 模式运行；本地调试则把已经装配好的 `api.Client` 交给命令层，创建调试会话，并在退出时注册清理函数。命令层只依赖 `api.Client`，不需要知道后面的服务端装配方式。

```go
func startDebugSession(cmd *cobra.Command) {
	if headless, _ := cmd.Flags().GetBool("headless"); headless {
		listen, _ := cmd.Flags().GetString("listen")
		if err := ServeHeadless(listen); err != nil {
			fmt.Fprintf(os.Stderr, "headless serve error: %v\n", err)
		}
		return
	}

	initFile, _ := cmd.Flags().GetString("init")

	debug.Client = Client
	debug.CurrentSession = debug.NewDebugSession().AtExit(debug.Cleanup)
	if initFile != "" {
		debug.CurrentSession.SetInitFile(initFile)
	}
	debug.CurrentSession.Start()
}
```

`Client` 是上层进程入口装配好的接口值。本地调试时它背后是进程内 RPC 客户端，远程调试时是连接 headless 服务端的 RPC 客户端；对 `startDebugSession` 和下面的调试命令来说，两者的类型都是 `api.Client`。`AtExit(debug.Cleanup)` 把会话善后挂到统一出口，避免每个启动命令各写一遍。

#### 会话命令树与分组

启动调试的命令注册在 `rootCmd` 上，进入会话后执行的命令注册在另一棵 `debugRootCmd` 上。`DebugSession.root` 指向后者，输入循环每次拿到的就是这棵树。

```go
var debugRootCmd = &cobra.Command{
	Use:   "help [command]",
	Short: descShort,
}

var clearCmd = &cobra.Command{
	Use:   "clear -n <id>",
	Short: "移除指定编号的断点",
	Long:  `移除指定编号的断点，并还原断点处的原始指令`,
	Annotations: map[string]string{
		cmdGroupAnnotation: cmdGroupBreakpoints,
	},
	RunE: func(cmd *cobra.Command, args []string) error {
		id, err := cmd.Flags().GetUint64("n")
		if err != nil {
			return err
		}

		bp, err := Client.ClearBreakpoint(id)
		if err != nil {
			return fmt.Errorf("移除断点失败: %v", err)
		}

		fmt.Printf("breakpoint %d at %#x cleared\n", bp.ID, bp.Addr)
		return nil
	},
}

func init() {
	debugRootCmd.AddCommand(clearCmd)

	clearCmd.Flags().Uint64P("n", "n", 1, "断点编号")
}
```

每条会话命令在声明时带一个 `Annotations` 项，标注自己属于 `breaks`、`source`、`execute`、`info` 还是 `other`。`help` 的实现按这些标注把命令归到不同分组；`Short`、`Long`、`Aliases` 和 flag 的用法说明则由 cobra 统一生成。命令自身只负责参数校验、调用 `Client` 和展示结果，不直接接触目标进程。

#### 输入循环

会话启动后，`DebugSession.Start` 用 `liner` 读取输入。`liner` 负责提示符、历史记录和补全；会话自己维护 `last`，用户直接回车时重复执行上一条命令。读到一行后，交给 `execute` 复用同一棵 cobra 命令树解析和分发。

```go
func (s *DebugSession) Start() {
	defer func() {
		for idx := len(s.defers) - 1; idx >= 0; idx-- {
			s.defers[idx]()
		}
	}()

	if s.initFile != "" {
		if err := s.replay(s.initFile); err != nil {
			fmt.Fprintf(os.Stderr, "replay init file %s error: %v\n", s.initFile, err)
		}
		return
	}

	s.liner = liner.NewLiner()
	s.liner.SetCompleter(completer)
	s.liner.SetTabCompletionStyle(liner.TabPrints)
	defer s.liner.Close()

	for {
		select {
		case <-s.done:
			return
		default:
		}

		txt, err := s.liner.Prompt(s.prefix)
		if err != nil {
			panic(err)
		}

		txt = strings.TrimSpace(txt)
		if len(txt) != 0 {
			s.last = txt
			s.liner.AppendHistory(txt)
		} else {
			txt = s.last
		}

		_ = s.execute(txt)
	}
}

func (s *DebugSession) execute(line string) error {
	s.root.SetArgs(strings.Split(line, " "))
	cmd, err := s.root.ExecuteC()
	if cmd != nil {
		resetFlags(cmd)
	}
	return err
}
```

`execute` 每次把一行输入拆成参数交给 cobra，再复用同一个命令树。pflag 不会在两次 `Parse` 之间自动复位，所以执行后要调用 `resetFlags`，否则上一条命令写过的 flag 会留给下一条命令。这个细节保证了交互输入和批量回放都从同一份默认 flag 状态开始。

### 本节小结

本节简要介绍了调试器前端UI层的一些设计，包括命令行调试界面、调试命令管理、用户交互管理，以及脚本化交互与会话复用这一扩展方向，在后面的实现部分我们将进一步结合源码来展开。
