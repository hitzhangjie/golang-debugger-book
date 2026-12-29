## godbg> up：移向调用者帧

`up` 是 `frame` 的便捷形式：读取 `CurrentFrame().Index`，选择 `Index+1` 帧并打印。调用者在栈上更靠外层，因此下标增加。

### 实现与示例

`cmd/debug/up.go` 只做两步：

1. `Client.CurrentFrame()` 拿到当前帧下标；
2. `Client.SelectFrame(cur.Index + 1)`。

如果当前已经是最外层（例如 `runtime.goexit` 的帧），服务端返回 `frame N out of range`，命令不会把调试状态改坏。

```text
godbg> break main.add
godbg> continue
godbg> up
frame #1: main.main() at .../vars/main.go:33
```

`testdata/script/ch9.2.55.txt` 验证 up 后 `frame` 下标为 1。选帧后可以继续 `list`、`locals`/`args` 查看调用者；下一条执行命令会重置选帧。

### 能力边界

`up` 不改变线程/goroutine 选择，只改变栈帧上下文；帧数量取决于 CFI 回溯在该处能否继续。缺少 FDE 的帧会让 `up` 返回上越界或回溯错误，而不是猜测帧指针。
