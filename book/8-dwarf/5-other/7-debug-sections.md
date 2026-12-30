## ELF调试相关的节

### 节及引用关系

DWARF 在设计上与目标文件格式无关，但实际最常与 ELF 一起使用，本书的示例也基于 Linux/ELF。

DWARF 调试信息按描述对象分类，最终存储到不同的 section，名称统一以 `.debug_` 开头。为提升效率，DWARF 数据之间的引用大多用偏移量表示：指向同一编译单元内的 DIE 时用 CU 内偏移，指向字符串、位置、范围等其他 section 时用该 section 内的偏移，而不是重复存储或遍历查找。

DWARF v4 中常见的 section 及存放内容如下。它们大多已在前面小节展开过，这里汇总成一张索引表，便于查看程序时对照：

| section             | 存放内容                                 | 前文  |
| ------------------- | ---------------------------------------- | ----- |
| `.debug_info`     | 核心 DWARF 数据，DIE 的树形结构          | 8.4   |
| `.debug_abbrev`   | `.debug_info` 中各 DIE 使用的缩写      | 8.4.4 |
| `.debug_str`      | DIE 属性引用的字符串表，按偏移引用       | 8.4   |
| `.debug_types`    | 描述数据类型的 DIE（v4 专有，v5 已废弃） | 8.4   |
| `.debug_line`     | 行号表程序，执行后得到行号表             | 8.5.2 |
| `.debug_frame`    | 调用帧信息，由 CIE 和 FDE 组成           | 8.5.3 |
| `.debug_macinfo`  | 宏定义、参数、展开等信息（v4）           | 8.5.4 |
| `.debug_aranges`  | 按指令地址查询编译单元的加速表           | 8.5.1 |
| `.debug_pubnames` | 按名称查询全局对象和函数的加速表         | 8.5.1 |
| `.debug_pubtypes` | 按名称查询全局类型的加速表               | 8.5.1 |
| `.debug_loc`      | 位置列表，描述变量在不同地址区间的位置   | 8.4.2 |
| `.debug_ranges`   | DIE 引用的地址范围列表                   | 8.4.2 |

这些 section 之间的引用关系如下图所示（DWARF v4 附录 B）：

<img alt="dwarfv4-sections" src="assets/dwarfv4-sections.jpg" width="480px"/>

上面是 DWARF 标准层面的划分，具体产物不一定全都包含。7.2 查看 Go 程序节表时已经见过一个例子：go1.24 的产物里，调试相关的 section 只有 `.debug_abbrev`、`.debug_info`、`.debug_line`、`.debug_frame`、`.debug_loc`、`.debug_ranges`，外加不属于 DWARF 数据的 `.debug_gdb_scripts`。Go 的字符串多以 `DW_FORM_string` 内联在 DIE 里，所以没有 `.debug_str`；Go 没有 C 风格的宏，不生成 `.debug_macinfo`；`.debug_pubnames`、`.debug_pubtypes`、`.debug_aranges` 是可选的加速表，Go 工具链也没有生成；`.debug_types` 同样没有使用。因此查看之前，最好先用 `readelf -SW <prog> | grep debug` 确认 section 是否存在。

DWARF v5 对 section 的划分做了调整，比如废弃 `.debug_types`，用 `.debug_names` 取代 `.debug_pubnames` 和 `.debug_pubtypes`，用 `.debug_rnglists`、`.debug_loclists` 取代 `.debug_ranges`、`.debug_loc`。Go 从 go1.9 到 go1.24 使用的都是 v4，go1.25 起默认生成 v5（darwin/ios、aix 例外），详见 8.1 与附录 12.6；本书的读取层和示例仍以 go1.24 的 v4 产物为准。

### 查看工具

7.2 介绍 readelf 时，主要演示的是 `--string-dump`、`--hex-dump` 这类按原始字节查看 section 的选项，`--debug-dump` 只提了一句。DWARF section 里的数据有结构，需要工具按 DWARF 格式解码后再打印，这里把常用的子选项集中列一下。`readelf --debug-dump=<type>` 与 `objdump --dwarf=<type>` 接受的类型名基本相同：

| 想看的数据           | readelf                                   | objdump                                           |
| -------------------- | ----------------------------------------- | ------------------------------------------------- |
| DIE 树及属性         | `--debug-dump=info`（`-wi`）          | `--dwarf=info`                                  |
| 缩写表               | `--debug-dump=abbrev`（`-wa`）        | `--dwarf=abbrev`                                |
| 字符串表             | `--debug-dump=str`（`-ws`）           | `--dwarf=str`                                   |
| 行号表程序（原始）   | `--debug-dump=rawline`（`-wl`）       | `--dwarf=rawline`                               |
| 行号表（执行后）     | `--debug-dump=decodedline`              | `--dwarf=decodedline`                           |
| 调用帧 CIE/FDE       | `--debug-dump=frames`（`-wf`）        | `--dwarf=frames`                                |
| 调用帧规则（解释后） | `--debug-dump=frames-interp`（`-wF`） | `--dwarf=frames-interp`                         |
| 宏信息               | `--debug-dump=macro`（`-wm`）         | `--dwarf=macro`                                 |
| 位置列表             | `--debug-dump=loc`（`-wo`）           | `--dwarf=loc`                                   |
| 地址范围列表         | `--debug-dump=Ranges`（`-wr`）        | `--dwarf=Ranges`                                |
| 加速访问表           | `-wp` / `-wt` / `-wA`               | `--dwarf=pubnames` / `pubtypes` / `aranges` |

使用时有几点容易混淆：

- `readelf -w <prog>` 不带类型时会把所有 DWARF section 全部打印出来，输出往往很长，建议重定向到文件或接 `less`。
- `-wl` 与 `--debug-dump=rawline` 等价，打印的是尚未执行的行号表程序；要看状态机执行后得到的“地址—文件:行号”表，用 `--debug-dump=decodedline`。
- `-wf` 只列出 CIE/FDE 的原始字段，`-wF` 才把 CFI 规则解释成按地址变化的 CFA、寄存器恢复规则表，阅读栈展开逻辑时更方便。
- 查看 DIE 时，`readelf` 还支持 `--dwarf-depth=N` 限制显示深度、`--dwarf-start=N` 从指定偏移的 DIE 开始打印，适合在巨大的 `.debug_info` 中定位问题。

除 readelf 和 objdump 外，还有几个常用的 DWARF 查看工具：

- `dwarfdump`（libdwarf）：历史较久的参考转储工具，`dwarfdump -a hello` 输出全部调试信息，`-i`、`-l`、`-f` 可以只看 `.debug_info`、`.debug_line`、`.debug_frame`；不同发行版打包的版本选项可能略有差异。
- `llvm-dwarfdump`：LLVM 工具链自带的实现，`llvm-dwarfdump --debug-info hello`，行号表、调用帧分别用 `--debug-line`、`--debug-frame`；`--lookup=<addr>` 可以按地址查所在函数、文件和行号，`--verify` 用来检查 DWARF 数据是否合法。
- `addr2line`：`addr2line -e hello -f -i <addr>`，通过行号表把地址翻译成函数名和源码位置，适合与调试器输出交叉验证。
- [hitzhangjie/dwarfviewer](https://github.com/hitzhangjie/dwarfviewer)：我在 Go 标准库基础上写的可视化工具，支持导航式浏览 DIE 树，也可以查看编译单元的行号表，适合对照文本转储理解结构。

> ps：可视化浏览 DWARF 的工具也有不少，但维护状态和安装体验参差不齐，这也是我自己写 dwarfviewer 的原因。

### godbgv2 现状

godbgv2 当前没有独立的 ELF debug section 解析实现，`ch8.5.7` 同样是一个空占位 tag。实际链路中，ELF 节的读取和压缩节处理由标准库 `debug/elf.Section.Data` 完成，`.debug_info` 的 DIE 流交给 `debug/dwarf.Data`，行号表/CFI 等再交给 `pkg/dwarf` 解析，分工见 8.7、8.8。

### 本节小结

本节把前面介绍的各类调试数据收拢到 ELF 的 `.debug_*` section 视图里：不同数据按描述对象分节存放，彼此通过偏移引用，具体产物包含哪些 section 则取决于工具链。遇到调试器读不到某类数据时，可以先用本节介绍的工具转储对应 section，确认数据是否存在、内容是否符合预期，再回头检查调试器的读取逻辑。下一节看这些数据是如何被编译器和链接器生成出来的。
