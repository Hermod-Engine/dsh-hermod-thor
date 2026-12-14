<p align="center"><img src="https://raw.githubusercontent.com/Hermod-Engine/.github/main/docs/portal/assets/hermod.jpeg" alt="Hermod logo" width="96" height="96"></p>

# dsh-hermod-thor

[English](README.md) · [中文](README.zh.md) · [Français](README.fr.md) · [Docs portal](https://hermod-engine.github.io/.github/)

> 预发布：Hermod 0.1.0 已发布到 npm（`dsh-hermod@0.1.0` 及七个插件包）；内测仍可通过本地 tarball 安装。

Hermod 电子执行器。Node.js 只负责 DSH 插件生命周期、参数校验与子进程 I/O；所有电子计算都在 `scripts/*.py` 中完成，通过 stdin 接收 JSON、stdout 返回唯一 JSON 证据对象。

## 架构

[![Thor 电子证据流水线](https://raw.githubusercontent.com/Hermod-Engine/dsh-hermod-thor/main/docs/diagrams/electrical-pipeline.zh.svg)](https://raw.githubusercontent.com/Hermod-Engine/dsh-hermod-thor/main/docs/diagrams/electrical-pipeline.zh.svg)

*每个 KiCad 导出与检查都向唯一的 JSON 证据信封贡献结构化证据；缺失 KiCad 返回结构化错误。*

## 当前状态（Milestone 25-E：包络感知 PCB 合成）

| 工具 | 作用 | 依赖 |
|---|---|---|
| `thor_check_environment` | 探测 Python / `kicad-cli` / `pcbnew`，返回工具链能力与版本 | 无 |
| `thor_lint_bom` | 校验 BOM：位号缺失/重复、MPN 缺失、数量非法；返回归一化 BOM | 仅 Python 标准库 |
| `thor_export_step` | 调用 `kicad-cli pcb export step` 导出 STEP；KiCad 缺失时返回结构化 `KICAD_MISSING`，并返回绝对 `resolvedOutputPath` 与 `bytes` | KiCad（可选） |
| `thor_run_erc` | 运行 `kicad-cli sch erc --format json`，返回错误/警告计数与逐条违规证据 | KiCad（可选） |
| `thor_run_drc` | 运行 `kicad-cli pcb drc --format json`，包含未连接项与原理图一致性 | KiCad（可选） |
| `thor_export_bom` | 调用 `kicad-cli sch export bom` 导出 CSV 并解析为逐行 BOM | KiCad（可选） |
| `thor_export_netlist` | 调用 `kicad-cli sch export netlist` 导出网表（sexpr/xml/spice 等 8 种格式） | KiCad（可选） |
| `thor_export_schematic` | 调用 `kicad-cli sch export svg` 导出原理图，并解析 kicadsexpr 网表为元件/网络数据 | KiCad（可选） |
| `thor_generate_schematic` | 把 Heimdall 设计规格编译为确定性的内嵌符号 KiCad 原理图，并用真实 ERC 校验 | KiCad（校验时需要） |
| `thor_generate_board` | 把同一规格编译为确定性的双层 KiCad PCB（按连接关系的布局、去耦就近与按长度排序的总线通道），并用真实 DRC 校验 | KiCad（校验时需要） |
| `thor_export_pcb` | 调用 `kicad-cli pcb export svg --mode-single` 导出 PCB 图层图纸；默认 `F.Cu,B.Cu,F.Silkscreen,Edge.Cuts` | KiCad（可选） |
| `thor_export_manufacturing` | 调用 `kicad-cli pcb export gerbers/drill/pos` 导出 Gerber、Excellon 钻孔与 CSV 贴片坐标，返回文件清单与尺寸 | KiCad（可选） |
| `thor_dc_analysis` | 电源轨集总直流分析：串阻压降、负载电压窗口与电流预算 | 仅 Python 标准库 |
| `thor_check_dfm` | 本地 DFM 预检：Edge.Cuts 闭合与尺寸、拼板排布/工艺边、微带阻抗规则 | 仅 Python 标准库 |

本机已安装 KiCad 10.0.8（`/Applications/KiCad/KiCad.app`），`thor_check_environment` 报告真实版本，`thor_export_step` 已用最小 `.kicad_pcb` 实机导出 STEP（板体 612 mm³）。KiCad 缺失时仍会返回结构化 `KICAD_MISSING`，不会崩溃。

`kicad-cli` 解析顺序：`kicadCliPath` 参数 → `KICAD_CLI_PATH` 环境变量 → `PATH` → macOS App bundle（`/Applications/KiCad/KiCad.app/Contents/MacOS/kicad-cli`）。Homebrew cask 安装需要 sudo 创建 `/Library/Application Support/kicad`；无 sudo 时可直接挂载官方 DMG，把 `KiCad` 目录复制到 `/Applications`。

## ERC / DRC 检查

两个工具都用 KiCad 的 JSON 报告（`--format json --severity-all`）：

```json
{
  "passed": false,
  "tool": "thor_run_drc",
  "library_version": "hermod-thor-kicad-check@0.1.0",
  "errors": [{ "code": "DRC_ERROR", "message": "shorting_items: ..." }],
  "details": {
    "counts": { "error": 2, "warning": 2, "exclusion": 0, "unknown": 0 },
    "unconnectedItems": 0,
    "schematicParity": 0,
    "violations": [{ "severity": "error", "type": "shorting_items", "description": "..." }],
    "kicadVersion": "10.0.8",
    "reportPath": "/tmp/board.drc.json"
  }
}
```

通过规则：`error` 级违规、未连接项（`DRC_UNCONNECTED`）、原理图一致性问题（`DRC_SCHEMATIC_PARITY`）任一存在即失败；`warning` / `exclusion` 只作为证据返回。ERC 报告从所有 `sheets[].violations` 汇总（DRC 从顶层 `violations`）；每条违规归一化 `refs` / `nets`（从 item 描述提取，如 `J1`、`[GND]`，ERC 的引脚类型括号不会误判为网络），错误条目带首个 `refDes`。DRC 还会解析 `.kicad_pcb` 的封装/焊盘（含 `uuid`），把每个 item 映射到 `ref` / `pin` / `net`：焊盘 UUID 精确匹配优先，文件未写 UUID 时按 0.05 mm 位置 + 网络回退；`details.pcbMapping` 返回 `pads` / `padsWithUuid` / `footprintsWithUuid`。ERC 的 item UUID 与 `.kicad_sch` 引脚 UUID 一致，画布据此收敛到具体引脚。报告路径默认与项目同目录，也可用 `outputPath` 指定。

## BOM / 网表导出

`thor_export_bom` 调用 `kicad-cli sch export bom`，默认字段为 `Reference,Value,Footprint,QUANTITY`（标签 `Refs,Value,Footprint,Qty`），支持 `excludeDnp`，并用 `csv.DictReader` 把 CSV 解析成 `rows`：

```json
{
  "passed": true,
  "tool": "thor_export_bom",
  "library_version": "hermod-thor-export-bom@0.1.0",
  "evidence": [{ "kind": "bom", "detail": "/tmp/bom.csv (81 bytes)" }],
  "errors": [],
  "details": {
    "rowCount": 1,
    "rows": [{ "Refs": "R1", "Value": "10k", "Footprint": "Resistor_SMD:R_0603_1608Metric", "Qty": "1" }],
    "columns": ["Refs", "Value", "Footprint", "Qty"],
    "resolvedOutputPath": "/tmp/bom.csv"
  }
}
```

`thor_export_netlist` 支持 `kicadsexpr` / `kicadxml` / `cadstar` / `orcadpcb2` / `spice` / `spicemodel` / `pads` / `allegro`，返回 `format`、`lineCount` 与 `bytes`。两个工具在 KiCad 缺失时都返回结构化 `KICAD_MISSING`，输入缺失返回 `INPUT_NOT_FOUND`，导出失败返回 `BOM_EXPORT_FAILED` / `NETLIST_EXPORT_FAILED`，不会崩溃。导出的 BOM 可直接交给 `thor_lint_bom` 做位号/MPN/数量校验。

`thor_export_schematic` 先调用 `kicad-cli sch export svg --exclude-drawing-sheet --no-background-color`（输出为目录，文件名为 `<stem>.svg`），再用 `kicad-cli sch export netlist --format kicadsexpr` 导出并解析网表，返回 `svgPath` / `svgBytes` / `pages`、`components`、`nets`（`code` / `name` / `class` / `nodes[{ref,pin,pintype}]`）以及 `componentCount` / `netCount` / `truncated`。默认输出到确定性的临时目录 `<tmp>/hermod-schematic/<stem>-<pathHash>`。

同时解析源 `.kicad_sch` 的几何连通性：读取 `lib_symbols` 引脚偏移、符号实例的 `at`/`mirror`、导线、结点与标签，按坐标连通性把线段/引脚/标签并查集分组，再与网表节点集合匹配，返回 `wires[{code,name,x1,y1,x2,y2}]`、`pins[{ref,pin,x,y,netCode,netName}]`、`wireCount` 与 `geometryTruncated`（导线/引脚各截断 2000 条）。坐标与 KiCad SVG 的导线路径一致（mm），画布据此把网络高亮扩展到导线；KiCad SVG 本身仍不携带网络 id，`<desc>` 参考位号匹配保留为元件级高亮。报告的网络名与引脚网络名会归一化根页本地标签前缀（`/GND` → `GND`），使原理图网络与标签、固件引脚契约一致。错误码：`KICAD_MISSING`、`INPUT_NOT_FOUND`、`INVALID_INPUT`、`SCHEMATIC_EXPORT_FAILED`、`NETLIST_EXPORT_FAILED`、`NETLIST_PARSE_FAILED`、`SCHEMATIC_PARSE_FAILED`。

## 原理图合成（M25-B）

`thor_generate_schematic` 接收 Heimdall 的设计规格，不依赖外部模板直接写出完整 `.kicad_sch`。它把测试版支持的电路词汇——电源输入、可选 3.3 V LDO、一个 MCU、I2C 传感器/显示、两个上拉电阻、去耦电容与地电源标志——映射为内嵌符号、导线与命名网络标签。UUID 由固定命名空间与需求名称派生，同一规格生成逐字节相同的文件。

生成文件内嵌符号，无需项目符号库即可打开。默认 `validate:true` 时，Thor 立即运行 `kicad-cli sch erc --format json --severity-all`；任何 error 级违规返回 `passed:false` 与 `ERC_ERROR`，warning 仅作为证据。要求校验但缺少 KiCad 时返回 `KICAD_MISSING`。`details` 包含 `schematicPath`、`bytes`、`components`、`connections`、`erc{passed,errors,warnings,reportPath}` 与 `notes`。这是确定性脚手架，不是数据手册级电路：具体 MPN、引脚映射与 PCB 布局仍来自选型和后续产物。安装态验证：DSH profile 为环境监测需求生成 20,490 B 原理图；真实 `kicad-cli sch erc` 返回 0 error / 8 library warning，`kicad-cli sch export netlist` 与 `canvas.schematic` 暴露 7 元件 / 5 网络 / 23 条导线。

## PCB 合成（M25-C）

`thor_generate_board` 把同一规格编译为确定性的双层 `.kicad_pcb`。元件排成一行；每个引脚都是通孔焊盘，经短 F.Cu 竖直走线接到按网络分配的 B.Cu 水平总线，过孔连接竖直走线与总线，Edge.Cuts 矩形包围整板。UUID 由同一固定命名空间派生，同一规格生成逐字节相同的板文件。默认 `validate:true` 时，Thor 运行 `kicad-cli pcb drc --format json --severity-all`；error 级违规或未连接项以 `DRC_ERROR` / `DRC_UNCONNECTED` 失败，warning 仅作为证据，缺少 KiCad 返回 `KICAD_MISSING`。`details` 包含 `boardPath`、`bytes`、`widthMm` / `heightMm`、`componentCount`、`netCount`、`trackCount`、`viaCount`、`components`、`nets` 与 `drc{passed,errors,warnings,unconnected,reportPath}`。布局与布线是确定性的脚手架，不是量产布局：面积、阻抗与热优化留待后续。安装态验证：7 元件 / 5 网络 / 27 条走线 / 22 个过孔，板框 230.54 × 72.16 mm；真实 `kicad-cli pcb drc` 返回 0 error / 0 未连接 / 7 条封装库 warning。 生成的板也已通过现有下游工具：`thor_export_step` 产出 42,672 B STEP，`thor_export_pcb` 产出 73,067 B PCB SVG。

## 包络感知布局（M25-E）

`thor_generate_board` 现在读取 `spec.mechanical.envelope`。无包络时保持原单行布局；有包络时按确定性网格放置元件，选择能容纳且面积最小的列数，保留 4 mm 外壳间隙与 8 mm 板边距，把成品板居中到原点，并为每个网络分配独立 B.Cu 总线。`details` 新增 `placement`（`row` / `grid`）、`columns`、`rows`、`fitsEnvelope` 与解析后的 `envelope`；无任何网格可容纳时返回 `BOARD_ENVELOPE_TOO_SMALL` 及 `requiredWidthMm` / `requiredDepthMm`，且不写板文件。安装态验证：120 × 80 × 30 mm 包络生成 4 × 2 网格、板框 70.32 × 58.16 mm，真实 DRC 0 error / 0 未连接，STEP 包围盒 70.32 × 58.16 × 1.52 mm，Magni 按需求包络容纳检查通过。板元数据同时报告连接器位置：`details.connectors` 列出每个脚手架连接器（`id`、`reference`、`kind`、`edge`、`positionMm`、`widthMm`、`depthMm`、`heightMm`、`centerMm`），`details.bounds` 给出板/STEP 坐标下的最终板框，`connectors` 证据行标明所在板边；Magni 外壳生成使用这些描述符切出侧壁开孔。

## 连接感知布局与布线（M32）

电路模型新增去耦电容：`C1`（100 nF，接逻辑电源轨）以及在存在稳压器时的 `C2`（1 uF，接输入电源轨），均使用内嵌 `hermod:C` 符号并接地。有包络时的网格布局不再按索引顺序：`place_parts` 依据网表计算器件对之间的连接权重并对高扇出网络降权（`1 / (fanout - 1)`），把连接器锚定在首格，再贪心地把下一个器件放入加权曼哈顿距离最小的空格；`C1` 固定紧邻 MCU，`C2` 紧邻稳压器/输入。B.Cu 总线通道按焊盘数量降序排列（数量相同保持网表顺序），让高扇出网络获得更短的 F.Cu 竖直走线。`details` 新增 `partPlacements`、`laneOrder` 以及 `routingMetrics{hpwlMm,riserLengthMm,busLengthMm,totalTrackLengthMm}`，并增加 `layout` 证据行。安装态验证：120 × 80 × 30 mm 需求生成 4 × 2 网格、板框 67.84 × 58.16 mm，8 元件 / 5 网络 / 27 条走线 / 22 个过孔，`J1` 位于前边 -24.65，`C1` 紧邻 `U2`、`C2` 紧邻 `U1`，HPWL 220.16 mm、总走线长度 597.06 mm（单行布局为 1333.28 mm）；真实 DRC 0 error / 0 未连接 / 8 条封装库 warning；STEP（42,367 B）、带 J1 开孔的 60,755 B 外壳与机械门禁（`Proposed`、revision 8）继续通过。

## PCB 图层图纸

`thor_export_pcb` 用已验证的 `kicad-cli pcb export svg --mode-single --layers <layers> --output <out.svg> <board.kicad_pcb>` 生成单页 PCB 图纸，`layers` 可覆盖默认四层。返回 `details.svgPath` / `bytes` / `layers` / `layerCount` / `resolvedOutputPath`；错误码 `KICAD_MISSING`、`PCB_NOT_FOUND`、`PCB_EXPORT_FAILED`、`INVALID_INPUT`，SVG 上限 16 MB。

## 制造包（M19-C）

`thor_export_manufacturing` 依次运行 `kicad-cli pcb export gerbers`（默认 `F.Cu,B.Cu,F.Silkscreen,F.Mask,Edge.Cuts`）、`pcb export drill`（Excellon）与 `pcb export pos --format csv --units mm`，输出目录默认为 `<board>-manufacturing/{gerber,drill}` 与 `position.csv`。返回：

```json
{
  "passed": true,
  "tool": "thor_export_manufacturing",
  "library_version": "hermod-thor-export-manufacturing@0.1.0",
  "details": {
    "gerber": { "directory": "…/gerber", "files": [{ "name": "…", "path": "…", "bytes": 582 }], "fileCount": 4, "bytes": 2991, "edgeCuts": true },
    "drill": { "directory": "…/drill", "files": [{ "name": "board.drl", "path": "…", "bytes": 262 }], "fileCount": 1, "bytes": 262 },
    "position": { "path": "…/position.csv", "bytes": 100, "rowCount": 1, "sideCounts": { "top": 1, "bottom": 0 } },
    "totalBytes": 3353
  }
}
```

错误码 `KICAD_MISSING`、`PCB_NOT_FOUND`、`GERBER_EXPORT_FAILED`、`DRILL_EXPORT_FAILED`、`POSITION_EXPORT_FAILED`、`INVALID_INPUT`；缺少 Edge.Cuts、无钻孔文件、无坐标行或包体积超过 64 MB 时返回 `MANUFACTURING_EMPTY`。所有路径来自子进程真实输出，不伪造文件；脚本只读取/写入指定输出目录，不执行板厂上传。

## DFM 预检（M19-D）

`thor_check_dfm` 解析 `.kicad_pcb` 的 Edge.Cuts（`gr_line`/`gr_arc`/`gr_rect`/`gr_circle`/`gr_poly`），按 0.02 mm 容差合并端点判断闭合，并计算包围盒尺寸。可选输入：

- `panel{widthMm,heightMm,gapMm,edgeRailMm,minEdgeRailMm,minPanels}`：按工艺边与间距计算列/行/片数与利用率；工艺边低于最小值报 `EDGE_RAIL_TOO_SMALL`，放不下报 `PANEL_FIT_FAILED`，片数不足报 `PANEL_TOO_FEW`，利用率低于 50% 只记 warning。
- `impedance{stackup{dielectricHeightMm,traceThicknessMm,dielectricConstant},rules[{name?,net?,traceWidthMm,targetOhm,toleranceOhm?}]}`：用 IPC-2141 微带公式计算 `87/√(εr+1.41)·ln(5.98h/(0.8w+t))`；缺少 stackup 报 `STACKUP_MISSING`，超差报 `IMPEDANCE_OUT_OF_TOLERANCE`。

所有检查只读本地文件、确定性计算，不联网、不上传板厂。未提供拼板/阻抗规格时对应检查标记为 `checked:false`，不猜测。

## 电源直流分析（M21-D）

`thor_dc_analysis` 对每条电源轨做集总直流分析：源电压经串联元件（负载开关 RdsOn、连接器接触电阻、线束/磁珠 DCR）降压后供给并联负载。

- 输入 `rails[{id,label?,sourceVoltage,maxCurrent?,elements[{id,kind?,resistanceOhm}],loads[{id,cardId?,currentA,voltageMin?,voltageMax?}]}]`，单位 V/A/Ω。
- 计算总电流、串联电阻、压降与负载电压，逐负载检查 `voltageMin`/`voltageMax` 并给出余量。
- 错误码：`RAIL_OVERCURRENT`、`LOAD_UNDERVOLTAGE`、`LOAD_OVERVOLTAGE`、`RAIL_COLLAPSE`、`INVALID_POWER_DC`。
- 置信度 `high`（静态阻性预算）；不覆盖负载瞬态、AC 环路与 SPICE 级仿真，输出中明确标注边界。
- Heimdall 在 `cross_domain` 阶段按契约 `powerDc` 调用；提供该字段时失败即阻断并生成 `Critical` 热点，未提供则跳过。

## 服务契约

插件通过 `ctx.provide('hermodElectrical', new ThorService(runner, onResult))` 暴露执行器能力，供 Heimdall 的 `stageEvidence` 调用：

```ts
interface ThorService {
  checkEnvironment(signal): Promise<ThorResult>
  lintBom({ components }, signal): Promise<ThorResult>
  exportStep({ projectPath, outputPath?, kicadCliPath? }, signal): Promise<ThorResult>
  runErc({ projectPath, outputPath?, kicadCliPath? }, signal): Promise<ThorResult>
  runDrc({ projectPath, outputPath?, kicadCliPath? }, signal): Promise<ThorResult>
  exportBom({ projectPath, outputPath?, fields?, labels?, excludeDnp?, kicadCliPath? }, signal): Promise<ThorResult>
  exportNetlist({ projectPath, outputPath?, format?, kicadCliPath? }, signal): Promise<ThorResult>
  exportSchematic({ projectPath, outputDir?, kicadCliPath? }, signal): Promise<ThorResult>
  exportPcb({ projectPath, outputPath?, layers?, kicadCliPath? }, signal): Promise<ThorResult>
}
```

模型工具与服务共用同一实现，因此门禁触发的检查同样发布 `hermod/executor-result`，Kvasir 留痕不会缺失。

## 统一证据契约

每个脚本必须输出一个 JSON 对象：

```json
{
  "schema_version": "thor.evidence.v1",
  "passed": false,
  "tool": "thor_lint_bom",
  "library_version": "hermod-thor-bom-lint@0.1.0",
  "evidence": [{ "kind": "ruleset", "detail": "..." }],
  "errors": [{ "code": "MISSING_MPN", "message": "R1 is missing mpn.", "refDes": "R1" }],
  "details": { "normalized": [], "total_quantity": 0 }
}
```

Node 侧的 `parseThorResult` 会校验 `passed` / `tool` / `library_version` / `evidence` / `errors` / `details` 的类型；脚本输出不合契约时工具直接失败，不把脏数据交给 Heimdall。

## 事件回流

每次工具执行后发布 `hermod/executor-result`：

```ts
{
  at, executor: 'thor', tool, passed,
  library_version, errors, evidence, details
}
```

Kvasir 监听该事件，把失败压缩成 B 级“症状 → 根因 → 对策”留痕。

## 子进程管理

`PythonRunner` 的硬约束：

- **生命周期**：`apply` 中 `ctx.effect(() => () => runner.dispose())`，插件卸载时杀死所有存活子进程。
- **取消**：监听 `exec.signal`，取消时 `SIGKILL` 子进程，工具以 `AbortError` 结束。
- **超时**：`timeoutMs` 到期强杀，返回 `TIMEOUT` 结构化证据。
- **输出上限**：`maxOutputBytes` 防止脚本刷爆内存，超限返回 `OUTPUT_TOO_LARGE`。
- **隔离**：以 `python`（Windows）或 `python3`（macOS/Linux）加 `-I` 启动，忽略用户 site 与环境路径；脚本名白名单 `^[a-z0-9_]+\.py$`，并校验解析后的路径不逃逸 `scriptsDir`。
- **I/O**：输入走 stdin，stdout 只允许一个 JSON 对象；诊断信息走 stderr。

传输层失败（spawn 失败、超时、非 JSON、空输出）也会被转换为统一证据（`library_version: "unknown"`、`errors[0].code` 为 `SPAWN_ERROR` / `TIMEOUT` / `NON_JSON_OUTPUT` 等），不会向 LLM 抛裸异常。

## 配置

| 字段 | 默认值 | 说明 |
|---|---|---|
| `pythonPath` | Windows `python`；macOS/Linux `python3` | Python 解释器；`HERMOD_PYTHON` 可覆盖默认值 |
| `scriptsDir` | 包内 `scripts/` | Python 脚本目录 |
| `timeoutMs` | `30000` | 单次脚本硬超时 |
| `maxOutputBytes` | `1048576` | stdout 捕获上限 |

## 跨平台工具链

`kicad-cli` 的查找顺序固定为：显式参数 → `KICAD_CLI_PATH` → `PATH` → 平台安装目录。平台目录由 `scripts/toolchain.py` 统一维护（所有脚本共享，不再各自硬编码）：

- **macOS**：`/Applications/KiCad/KiCad.app/Contents/{MacOS,Helpers}/kicad-cli`、`/opt/homebrew/bin`、`/usr/local/bin`。
- **Linux**：`/usr/bin`、`/usr/local/bin`、`/snap/bin`、`/opt/homebrew/bin`。
- **Windows**：`%ProgramFiles%\KiCad\{10.0,9.0,8.0,7.0}\bin\kicad-cli.exe`、`%ProgramFiles%\KiCad\bin`、`%ProgramFiles(x86)%` 与 `%LOCALAPPDATA%\Programs` 下的同类路径。

脚本仍以 `-I` 启动，因此 `toolchain.py` 通过 `sys.path.insert(0, <scripts dir>)` 显式导入；缺 KiCad 时返回结构化 `KICAD_MISSING`，不猜测命令。

## 开发

```sh
cd dsh-hermod-thor
pnpm install
pnpm typecheck
pnpm test
pnpm build
```

测试会真实启动 Python 子进程，覆盖：正常 JSON 往返、脚本缺失、路径逃逸、解释器缺失、非 JSON 输出、超时、取消、BOM 成功/失败、STEP 工具链缺失，以及 `hermod/executor-result` 事件；`toolchain.spec.ts` 还会在 Python 可用时断言平台候选列表（含去重）。检测到 `kicad-cli` 时，额外用夹具跑真实 STEP 导出、ERC（0 违规）、DRC（0 error / warning 证据）、DRC 错误夹具（短路 → `DRC_ERROR`、位置回退映射 `ref`/`pin`/`net`）、带焊盘 UUID 的 DRC 夹具（UUID 映射、`padsWithUuid=2`），以及 BOM（1 行、`R1`/`Qty=1`）、`kicadsexpr` 网表、制造包（4 Gerber / 1 钻孔 / 1 坐标行）导出与 DFM 预检（20×20 mm 闭合板框、4×4=16 片拼板、53.52 Ω 微带规则）；无 KiCad 环境自动跳过。直流分析（`thor_dc_analysis`）覆盖通过、过流与非法输入，无需 KiCad。新增生成原理图测试覆盖确定性输出、无 I2C 变体、非法规格与真实 KiCad ERC 零错误。生成 PCB 测试覆盖逐字节一致、元件/网络/走线/过孔计数、包络网格布局、过小包络拒绝，以及真实 KiCad DRC 零错误与零未连接。Linux（Ubuntu 24.04 + KiCad 10.0.8）已完整回归 42/42。

## 本地挂载到 DSH

```yaml
- insert:
    - id: hermod-thor
      name: '/absolute/path/to/dsh-hermod-thor/lib/index.js'
      config:
        pythonPath: python3
```

```sh
npx @deepseek-ai/dsh@0.2.2-rc.5 --patch /tmp/hermod.cordis.yml --profile web --no-open
```

## 后续

- 在 STEP 导出中加入 3D 模型目录探测，覆盖带器件模型的整板装配；
- 增加 BOM 与网表导出的真实 DSH 端到端回归（当前已在真实 DSH 中人工验证一次）；
- STEP 已可交给 Magni 的 `magni_geometry_check` 做 BRep 几何/干涉检查。
