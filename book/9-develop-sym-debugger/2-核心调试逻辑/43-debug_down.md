## godbg> down：移向被调用者帧

`down` 与 `up` 相反：从当前选中的外层帧回到更内层的帧，下标减一。最内层（下标 0）再执行 `down` 会报 `already at the innermost frame`。

### 实现与示例

`cmd/debug/down.go` 先调用 `Client.CurrentFrame()`；若 `Index == 0` 直接返回错误，否则 `SelectFrame(Index - 1)` 并打印帧信息。

```text
godbg> break main.add
godbg> continue
godbg> up
frame #1: main.main() at .../vars/main.go:33
godbg> down
frame #0: main.add() at .../vars/main.go:55
```

`testdata/script/ch9.2.43.txt` 先 `up` 再 `down`，验证回到 `main.add` 的 frame 0。对于多线程/多 goroutine 会话，`up`/`down` 只遍历当前选中上下文（线程/goroutine）的栈，不会跨线程切栈。

### 能力边界

同 `frame`/`up`：依赖 `.debug_frame` 的 CFA 回溯，合成的只是 PC/RSP，不是完整寄存器现场；不能把外层帧当成新的执行线程来 `continue`。
