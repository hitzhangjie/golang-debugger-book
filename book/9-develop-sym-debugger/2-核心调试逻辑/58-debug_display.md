## godbg> display：每次停止时打印表达式

调试循环里经常反复查看同一批变量。`display` 把这些表达式登记下来，在每次执行控制命令导致停止时自动求值并打印。

### 实现目标与实现

`cmd/debug/display.go` 维护会话级 `displayExprs []string`：

- `display <expr>` 追加表达式；
- `display` 无参列出当前登记项；
- `display -d <index>` 删除指定项；
- `display -c` 清空。

`showDisplays()` 遍历表达式，调用 `Client.PrintVariable(expr)`；求值失败只在该项后面打印 `<error: ...>`，不终止其它表达式，也不把当前停止命令变成失败。`reportStop`（`continue`/`next`/`step`/`next-instruction`/`stepout`/`call` 的公共停止输出）、`continueRun` 和 `step-instruction` 在停止后调用 `showDisplays()`。

### 示例

```text
godbg> break main.main
godbg> continue
godbg> display arr
godbg> display
1: arr
godbg> next
...
display 1: arr = [10 20 30]
```

`testdata/script/ch9.2.58.txt` 验证显示列表在 `next` 后自动刷新。

### 能力边界

- 表达式只在当前停止点求值；如果变量已离开作用域，显示的是错误信息而不是缓存的旧值；
- display 是前端会话状态，不写入后端进程，也不跨 godbg 进程重启持久化；
- 字符串截断遵循 9.2.59 的 `config max-string-len`；它影响展示，不改变后端求值结果。
