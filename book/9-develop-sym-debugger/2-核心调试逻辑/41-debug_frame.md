## godbg> frame：选择栈帧

`bt` 只能看调用栈，不能进入某一帧查看变量。`frame [n]` 解决这个问题：把第 n 帧（0 为当前帧）设为当前调试上下文，之后的 `print`、`locals`、`args`、`list` 都以该帧为基准。

### 实现目标与实现

#### 1. Frame 带下标与选中态

`pkg/proc/backtrace.go` 的 `Frame` 增加 `Index` 与 `Selected`，`Backtrace` 遍历时为每帧填上下标。`api.Frame` 同步增加 `Index`、`Selected`，RPC 通过 `SelectFrame`/`CurrentFrame` 两个方法把选择结果传回前端。

#### 2. 合成调用者寄存器

只选一帧还不够，变量求值需要该帧自己的 PC 与 CFA 相关寄存器。`pkg/proc/frame.go` 的 `frameRegisters(n)` 从当前上下文（选中线程 > 选中 goroutine > 事件线程）开始，用 `Backtrace` 同样的 CFI 规则逐帧计算：

- 读取 `CFA` 与 `*(CFA-8)` 得到返回地址 RA；
- 计算 `cfa`；
- 令 `pc = RA`、`rsp = cfa`，重复 n 次。

最终构造 `syscall.PtraceRegs`，只改写 `Rip/Rsp`，其余寄存器继承当前上下文。Go 函数参数与局部变量基本通过 CFA 相对位置 (`DW_OP_fbreg`/`DW_OP_call_frame_cfa`) 描述，栈指针与 PC 足够计算它们的地址；这避免了为教学版补全一整套 DWARF 寄存器恢复规则。

`Target.Registers()` 会在 `selFrame > 0` 时返回这个合成上下文，`contextRegisters()` 则保持真实上下文供回溯本身使用，避免“选帧后 bt 又从所选帧重新开始”的递归。

#### 3. 选择生命周期

`SelectFrame(n)` 检查范围并设置 `selFrame`；`CurrentFrame()` 返回当前选中帧；执行类命令（`continue`、`step`、`next`、`stepout`、`call`）以及线程/goroutine 切换会调用 `resetContext()`，把帧选择归零并清除 defer 上下文。因为执行后旧栈帧已经失效，这是必须的语义。

`cmd/debug/frame.go` 完成解析与输出：

```text
godbg> frame 1
frame #1: main.main() at .../vars/main.go:33 (pc: 0x4b1d86)
godbg> frame
frame #1: main.main() at .../vars/main.go:33 (pc: 0x4b1d86)
```

### 示例

```text
godbg> break main.add
godbg> continue
godbg> frame 1
frame #1: main.main() at .../vars/main.go:33
godbg> list
Showing .../vars/main.go:33 (PC: 0x4b1d86)
```

`testdata/script/ch9.2.41.txt` 固定了 `frame 1` 后 `frame` 无参回显当前帧的行为。

### 能力边界

- 合成帧只保证 CFA 相对变量的可读性；需要恢复被调者保存寄存器的复杂表达式仍可能失败；
- 帧下标在每次新停止后归零，不会把旧停止点的帧选择偷偷带到新上下文；
- `bt` 始终从真实/选中上下文的最内层往外列；`frame` 的选中态不回写到每行文本（需要以 `frame` 回显为准）。
