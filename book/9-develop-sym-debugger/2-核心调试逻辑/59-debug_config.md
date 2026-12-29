## godbg> config：会话配置

调试器的输出长度、显示风格应当可由用户调整。`config` 提供会话级配置读写，目前支持字符串展示长度。

### 实现目标与实现

新增 `pkg/config` 包，保存 `Current Config{MaxStringLen int}`，提供 `Get/Set/Keys/Truncate`。`config` 命令的语法：

```text
config
config max-string-len 8
config get max-string-len
config set max-string-len 8
```

`config` 无参打印全部键；单项读取可用 `config <key>` 或 `config get <key>`；修改可用 `config <key> <value>` 或 `config set <key> <value>`。未知键、非整数或负值都会返回明确错误，不会修改当前配置。

`Truncate` 按 rune 计数，超出 `MaxStringLen` 时保留前 `len-3` 个字符并追加 `...`；`0` 表示不截断。`print`、`display`、`args`/`locals`/`vars` 的变量值输出共用这个截断函数。它只影响终端展示，不影响 DWARF 求值、赋值或 RPC 返回的原始字符串。

### 示例

```text
godbg> config
max-string-len = 64
godbg> config max-string-len 8
max-string-len = 8
godbg> config get max-string-len
max-string-len = 8
```

`testdata/script/ch9.2.59.txt` 验证读取、修改、再读取。

### 能力边界

配置是当前 godbg 进程的会话状态，不写磁盘、不跨会话保留；这是为了把本章篇幅集中在调试机制上。后续如果扩展成用户偏好文件，可在 `pkg/config` 的 `Load/Save` 层实现，而不必改动命令调用方。
