## 9.2 核心调试逻辑：能力收口

9.2 从会话骨架写到调试期函数调用，再补齐源码级单步、只读 core 会话、变量批量查看、类型查询、栈帧与 defer 上下文、配置、core dump 和 rebuild。本节把 9.2.00 的“计划支持”逐项对回实现，给出最终状态。

### 实现口径

- 状态以**当前 master 可执行命令的实际行为**为准，不以“文件里出现了代码”或“书里提到了”作为完成。
- 每个命令在测试上有对应 smoke（`testdata/script/ch9.2.*.txt`）；同一小节的 smoke 编号与该节 tag 一致。
- 多个小节可以解释同一条命令的不同方面（B/P 两篇），但一个 `Section:` 只对应一个代码 commit。9.2.00 之后新增的命令小节从 `9.2.43` 开始；原先仅作占位的 9.2.27–31 不再单独保留，基础实现继续由第 6 章覆盖。`sources` 作为能力矩阵的漏项在 9.2.64 补齐。

### 命令状态表

| 类别 | 命令 / 小节 | 状态 | 最终实现与边界 |
|---|---|---|---|
| 启动 | `attach`（9.2.11）、`attach --waitfor`（9.2.12）、`exec`（9.2.13）、`debug`（9.2.14）、`connect`（9.2.16） | ✅ | 本地与 headless 都走 JSON-RPC；参数透传、ASLR 关闭、attach 等待均可用 |
| 启动 | `core <corefile> <executable>`（解析见 9.2.15，命令接入见 9.2.47） | ✅ | 复用 `bt/regs/print/list/vars/frame`；读内存可跨 PT_LOAD；写操作明确拒绝 |
| 执行 | `continue`（第 6 章） | ✅ | all-stop；条件断点、跟踪点命中后自动续跑；不带重复的 9.2 小节 |
| 执行 | `next`（9.2.43）、`step`（9.2.44） | ✅ | 源码级；`next` 用行号临时断点跳过调用，`step` 单步直到行号变化并进入调用 |
| 执行 | `step-instruction`（9.2.45）、`next-instruction`（9.2.46） | ✅ | 指令级 `si`/`ni`；单步/跳过 CALL，断点处先恢复原指令 |
| 执行 | `stepout`（9.2.39）、`call`（9.2.42） | ✅ | CFA-8 返回地址 + 临时断点；`call` 支持整型实参 ≤9，合成栈帧 |
| 断点 | `break`/`breakpoints`/`clear`/`clearall`/`condition`/`toggle`（9.2.21–24）、`trace`（9.2.25）、`watch`（9.2.26） | ✅ | names、条件、重叠、自动续跑、硬件 watch 均有实现与 smoke |
| 数据 | `args`（9.2.48）、`locals`（9.2.49）、`vars`（9.2.50） | ✅ | 支持寄存器位置与 CFI 相对位置；跳过当前 PC 不可用项；当前帧/选中帧 |
| 数据 | `print`（9.2.33/36）、`set`（9.2.37）、`examinemem`/`pmem`（9.2.62）、`regs`/`pregs`（9.2.63） | ✅ | `set` 限基本类型；`print` 支持解引用/字段/下标/len/cap；`regs` 跟随当前调试上下文 |
| 数据 | `whatis`（9.2.51）、`ptype`（9.2.52）、`types`（9.2.53） | ✅ | 类型模型限教学子集；`ptype` 显示字段偏移并按函数符号发现方法 |
| 显示/配置 | `display`（9.2.58）、`config`（9.2.59） | ✅ | 每次停止自动求值；`max-string-len` 会话内生效 |
| 栈 | `bt`/`stack`（9.2.34）、`frame`（9.2.54）、`up`（9.2.55）、`down`（9.2.56）、`deferred`（9.2.57） | ✅ | 帧选择后变量求值使用合成 PC/RSP；deferred 覆盖运行时 `_defer` 链，开放编码 defer 不可见 |
| 符号/源码 | `disass`（9.2.20）、`types`（9.2.53）、`funcs`（9.2.32）、`sources`（9.2.64）、`list`（9.2.35） | ✅ | `list` 固定 ±5 行；`funcs`/`sources` 支持正则过滤；`disassemble` 复用 x86asm |
| 并发 | `goroutines`（9.2.38）、`goroutine`（9.2.40）、`threads`/`thread`（9.2.41） | ✅ | 逻辑切换只改读取上下文；`thread -r` 复位线程视角 |
| 会话 | `dump`（9.2.60）、`rebuild`（9.2.61）、`exit` | ✅ | dump→core 闭环；rebuild 仅 `godbg debug`，恢复用户断点位置描述 |
| 其他 | `help` | ✅ | cobra 分组帮助与别名 |

### 有意不做 / 不在 9.2 范围

- `test`（调试测试包）、`DAP`、`starlark`/`on`、`source` 命令、`libraries`、`--accept-multiclient`、`--backend=gdb/lldb/rr`、反向调试 `rewind/rev/checkpoints`：范围决策见 9.2.00 的 ps 说明与 9.3。
- `restart` 与 `rebuild` 不是同一个东西：`restart` 仅重跑同一可执行文件，本书只实现了针对 `debug` 重新编译的 `rebuild`；测试包调试可用 `go test -c` 后交给 `exec`。
- `watch` 的 x86 调试寄存器窗口固定为 4 字节；有些内核（例如 WSL2）拒绝写 `DR0–DR7`，smoke 通过 `@skip-if` 标记为环境跳过。
- 变量/类型模型是教学子集：map、channel、interface、函数调用、复合字面量、完整 DWARF5 类型与分离 DWARF 不在实现范围内。

### 最终验证入口

```bash
cd godbgv2
make test
make smoke S=ch9.2.47
make smoke
```

`make test` 覆盖 dwarf/proc/service/rpc；`make smoke` 由固定工具链构建的 `_fixtures` 驱动，覆盖第 6、9、12 章的所有可运行脚本。`scripts/make-smoke-core.sh` 是 core 脚本专用的辅助：它先让调试器在 `main.main` 停止并 `dump` 一份 core，再由 `@core` 脚本模式重新打开。

### 与 9.3 的衔接

9.3 讨论的 DAP、Starlark、多客户端、分离 DWARF、确定性调试等，是在这套 9.2 基线上的扩展方向。它们仍是“扩展阅读/不实现”的定位，但 9.2 的能力矩阵、tag 与 smoke 已经可以作为后续扩展的稳定基线。
