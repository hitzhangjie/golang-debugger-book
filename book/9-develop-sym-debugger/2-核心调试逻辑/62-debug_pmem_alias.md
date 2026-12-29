## godbg> examinemem / x：内存查看的别名

6.13 已经实现了 `pmem`，最终能力矩阵要求提供 gdb 风格的 `examinemem`（x）。为了不复制实现，godbgv2 把 `pmem` 作为规范命令名，并注册 `examinemem`、`x` 作为别名。

### 实现与示例

`cmd/debug/pmem.go` 的 `Aliases` 包含 `examinemem`、`x`，参数与输出仍由 `prettyPrintMem` 提供：

- `--count` 项数（默认 16）；
- `--fmt` `b/o/x/d`（默认 hex）；
- `--size` 每项字节数（默认 4）。

```text
godbg> x 0x4b1b60 --count 2 --size 1 --fmt hex
read 2 bytes ok:
0x4b1b60:   0x4c   0x8d
```

`testdata/script/ch9.2.62.txt` 固定这一别名路径。对 core 会话同样可按地址读取内存，因为 `Debugger.ReadMemory` 已统一走 `Target.ReadMemory`（9.2.47）。

### 能力边界

`pmem`/`examinemem` 只做原始内存读取；按 DWARF 类型解释内存用 `print`，写内存用 `setmem`（6.16）。`x` 的地址必须写成数值，暂不接受 `x $pc` 这类寄存器表达式——需要先由 `regs` 得到地址。
