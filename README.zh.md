<p align="center"><img src="https://raw.githubusercontent.com/Hermod-Engine/.github/main/docs/portal/assets/hermod.jpeg" alt="Hermod logo" width="96" height="96"></p>

# dsh-hermod-thor —— Hermod 电子执行器

[English](README.md) · [中文](README.zh.md) · [Français](README.fr.md) · [文档门户](https://hermod-engine.github.io/.github/)

> 预发布：`dsh-hermod@0.1.0` 已作为 Hermod Bundle 的一部分发布到 npm。

Thor 把你的产品规格变成真实的电子设计文件，并用 KiCad 检查。每次结果都是带工具版本、文件路径、警告与错误码的结构化证据——只有 KiCad 真正通过才会报告通过。

## 它能为你做什么

- **从设计规格生成原理图。** 构建含电源输入（或当需求 USB 数据接口时使用 USB Type-C 连接器，并把 D-/D+ 接到 MCU）、可选 3.3 V 稳压与去耦电容、MCU、I²C 传感器/显示、上拉与地标志的 KiCad 原理图，并在报告成功前运行真实 ERC。
- **生成包络感知 PCB。** 在适配外壳包络的确定性网格上布局（连接器锚定首格、去耦电容紧邻目标、高扇出网络降权），完成双层走线与过孔布线，并运行真实 DRC。结果包含布局、总线通道顺序与布线指标（HPWL、引出线、总线与总走线长度）。
- **导出下游需要的一切**：带导线/引脚几何供实时高亮的原理图 SVG、PCB 顶视 SVG、BOM CSV、八种格式网表、供机械检查的 STEP，以及制造包（Gerber、Excellon 钻孔、贴片坐标 CSV）。
- **检查关键问题**：真实 ERC/DRC 并归一化违规引用与网络；BOM 检查（缺 MPN、重复、生命周期）；直流电源分析（电源轨压降、负载窗口、电流预算）；DFM 预检（板框闭合、拼板利用率、工艺边规则、IPC-2141 微带阻抗）；环境诊断。
- **绝不假装通过**：KiCad 缺失或文件/导出失败时返回结构化错误码，如 `KICAD_MISSING`、`ERC_ERROR`、`DRC_ERROR`、`BOARD_ENVELOPE_TOO_SMALL` 或 `IMPEDANCE_OUT_OF_TOLERANCE`。

## 架构一览

[![Thor 电子流水线](https://raw.githubusercontent.com/Hermod-Engine/dsh-hermod-thor/main/docs/diagrams/electrical-pipeline.zh.svg)](https://raw.githubusercontent.com/Hermod-Engine/dsh-hermod-thor/main/docs/diagrams/electrical-pipeline.zh.svg)

*从设计规格到原理图、板、STEP 与制造证据，经由 Python 脚本与 `kicad-cli`。*

## 通过画布使用

你不需要手动调用工具。在 Hermod 画布中：

- 产品「设计生成」标签用 Thor 生成原理图与 PCB，并显示元件/网络数、警告、布局指标与连接器位置。
- 电子检查点运行 ERC 与 DRC，并把违规关联到原理图引脚与 PCB 焊盘。
- 制造包标签用 Thor 生成 Gerber/钻孔/坐标文件并给出 DFM 结果。

## 工具

| 工具 | 返回内容 |
| --- | --- |
| `thor_check_environment` | KiCad 可用性与版本、Python 环境 |
| `thor_generate_schematic` | 生成的 `.kicad_sch`、元件/网络数、真实 ERC 结果 |
| `thor_generate_board` | 生成的 `.kicad_pcb`、布局、布线指标、连接器、真实 DRC 结果 |
| `thor_export_schematic` | 可内联 SVG 及解析出的元件、网络、引脚、导线 |
| `thor_export_pcb` | 用于预览的 PCB SVG 图纸 |
| `thor_run_erc` / `thor_run_drc` | 带引用位号与网络的归一化违规 |
| `thor_export_bom` | 从 KiCad CSV 导出的 BOM 行 |
| `thor_export_netlist` | 八种格式网表及行数与字节数 |
| `thor_export_step` | 板 STEP 模型及绝对输出路径与大小 |
| `thor_export_manufacturing` | Gerber、钻孔与坐标文件及逐文件大小 |
| `thor_check_dfm` | 板框闭合、拼板适配/利用率、阻抗检查 |
| `thor_dc_analysis` | 电源轨压降、负载电压窗口、电流预算 |
| `thor_lint_bom` | 缺 MPN、重复、生命周期与约束规则 |

## 配置

| 字段 | 默认值 | 说明 |
| --- | --- | --- |
| `pythonPath` | Windows `python`；macOS/Linux `python3` | Python 解释器；`HERMOD_PYTHON` 优先覆盖 |
| `scriptsDir` | 包内 `scripts/` | Python 脚本目录 |
| `timeoutMs` | `30000` | 每个脚本的硬超时 |
| `maxOutputBytes` | `1048576` | stdout 捕获上限 |

KiCad 查找顺序：显式工具参数 → `KICAD_CLI_PATH` → `PATH` → 平台安装目录（macOS app bundle、Linux `/usr/bin` / `/snap/bin`、Windows `Program Files\KiCad\<version>\bin`）。

## 边界

- 起步生成器覆盖聚焦能力（电源输入或 USB Type-C、可选 3.3 V 稳压、一个 MCU、I²C 传感器/显示、去耦、上拉、地）；不支持的需求会在生成前报告为缺口。
- 布局是带双层走线的确定性网格脚手架，不是完整自动布线器或高速布局引擎。
- 连接器外形采用标称脚手架包络来计算外壳开孔。
- 直流分析覆盖稳态串联压降与电流预算，不替代瞬态、AC 或 SPICE 仿真。

## 开发

```sh
cd dsh-hermod-thor
pnpm install
pnpm typecheck
pnpm test
pnpm build
```

另见[状态与边界](https://github.com/Hermod-Engine/.github/blob/main/docs/status.zh.md)与[文档门户](https://hermod-engine.github.io/.github/)。
