## godbg> rebuild：重新编译并重启调试

改完源码后，若还要手工退出、重新 `go build`、重新启动、重新下断点，调试节奏会被打断。`rebuild` 把这一串动作做在会话内部。

### 实现目标与实现

`cmd/debug/rebuild.go` 定义 `BuildContext`（构建目录、目标、程序参数、是否 disable-aslr、输出名 `__debug_bin__`）。`godbg debug` 在成功 Launch 之后把 `BuildState` 指向当前构建上下文；因此 `rebuild` 只对 debug 会话可用，exec/attach/core 会话会返回明确错误。

执行步骤：

1. 保存当前用户断点（`ListBreakpoints`，保留 Loc/Cond/Name 与 Enabled）；
2. 以相同参数执行 `go build -gcflags=all=-N -l -ldflags=-compressdwarf=false -o __debug_bin__ <targets>`；构建失败则保留旧进程，不破坏当前会话；
3. 构建成功后 `Client.Kill()` 结束旧进程；
4. `Client.Launch(api.KindDebug, "./__debug_bin__", args, opts)` 启动新进程；
5. 对每个保存的用户断点调用 `CreateBreakpoint(loc, cond, name)`，若原来 disabled 再 `ToggleBreakpoint`。

地址会在重新编译后变化，所以恢复的是**位置描述**（如 `main.main`），不是旧地址。跟踪点（Tracepoint）不恢复为普通断点。

### 两个被顺带修复的会话问题

- **旧进程的 wait 事件**：`waitAny` 原来用 `wait4(-1)` 等待任意子进程，会把上一次会话被 `SIGKILL` 的旧进程等待事件当成新目标的停止事件（表现为 rebuild 后 `continue` 立刻返回 `signaled: killed`）。现在只接受 `p.Threads` 中当前目标线程的事件，旧会话/无关子进程的事件被丢弃。
- **批量回放的 stdout 捕获**：`DebugSession.replay` 原来用 `os.Pipe` 捕获命令输出；`rebuild` 在命令执行期间启动新进程，子进程继承管道写端，父进程读取 EOF 会永久等待。现改用临时文件捕获，子进程即使继续持有 stdout 也不会阻塞回放器。

### 示例

```text
godbg> break main.main
godbg> continue
godbg> rebuild
process 12345 relaunched, 1 breakpoint(s) restored
godbg> continue
thread 12345 status: stopped: trace/breakpoint trap
> .../vars/main.go:22
```

`testdata/script/ch9.2.61.txt` 以 `@debug` 模式启动 fixture，连续验证 rebuild 的断点恢复与再次命中。

### 能力边界

- 仅支持 `godbg debug` 编译出的目标；`exec`/`attach` 不保存构建参数，不提供自动重新编译；
- 只恢复用户断点，不恢复临时步进断点、goroutine/thread/frame 选中态与 display 列表；
- 重新构建使用当前工作目录与固定教学构建参数，不解析用户的 `go.mod` 构建标签；若目标依赖额外的构建参数，应改用 `exec` 运行已经构建好的产物。
