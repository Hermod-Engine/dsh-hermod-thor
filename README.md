# dsh-hermod-thor

Hermod 电子执行器。Node.js 只负责 DSH 插件生命周期、参数校验与子进程 I/O；所有电子计算都在 `scripts/*.py` 中完成，通过 stdin 接收 JSON、stdout 返回唯一 JSON 证据对象。

## 当前状态（Milestone 3）

| 工具 | 作用 | 依赖 |
|---|---|---|
| `thor_check_environment` | 探测 Python / `kicad-cli` / `pcbnew`，返回工具链能力与版本 | 无 |
| `thor_lint_bom` | 校验 BOM：位号缺失/重复、MPN 缺失、数量非法；返回归一化 BOM | 仅 Python 标准库 |
| `thor_export_step` | 调用 `kicad-cli pcb export step` 导出 STEP；KiCad 缺失时返回结构化 `KICAD_MISSING` | KiCad（可选） |

本机（2026-12-03）未安装 KiCad，`thor_check_environment` 与 `thor_export_step` 会如实返回 `KICAD_MISSING`，而不是崩溃或编造版本。`thor_lint_bom` 不依赖 KiCad，用于验证完整的 JSON → Python → JSON 闭环。

> `thor_export_step` 的 KiCad 分支按 `kicad-cli pcb export step --output <out> <board>` 实现，但本机无 KiCad，尚未实机验证；安装 KiCad 后应先跑一次真实验证。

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
- **隔离**：以 `python3 -I` 启动，忽略用户 site 与环境路径；脚本名白名单 `^[a-z0-9_]+\.py$`，并校验解析后的路径不逃逸 `scriptsDir`。
- **I/O**：输入走 stdin，stdout 只允许一个 JSON 对象；诊断信息走 stderr。

传输层失败（spawn 失败、超时、非 JSON、空输出）也会被转换为统一证据（`library_version: "unknown"`、`errors[0].code` 为 `SPAWN_ERROR` / `TIMEOUT` / `NON_JSON_OUTPUT` 等），不会向 LLM 抛裸异常。

## 配置

| 字段 | 默认值 | 说明 |
|---|---|---|
| `pythonPath` | `python3` | Python 解释器 |
| `scriptsDir` | 包内 `scripts/` | Python 脚本目录 |
| `timeoutMs` | `30000` | 单次脚本硬超时 |
| `maxOutputBytes` | `1048576` | stdout 捕获上限 |

## 开发

```sh
cd dsh-hermod-thor
pnpm install
pnpm typecheck
pnpm test
pnpm build
```

测试会真实启动 Python 子进程，覆盖：正常 JSON 往返、脚本缺失、路径逃逸、解释器缺失、非 JSON 输出、超时、取消、BOM 成功/失败、STEP 工具链缺失，以及 `hermod/executor-result` 事件。

## 本地挂载到 DSH

```yaml
- insert:
    - id: hermod-thor
      name: '/absolute/path/to/dsh-hermod-thor/lib/index.js'
      config:
        pythonPath: python3
```

```sh
npx @deepseek-ai/dsh@0.2.2-rc.5 --profile web --patch /tmp/hermod.cordis.yml --no-open
```

## 后续

- 安装 KiCad 后实机验证 `thor_export_step`，并补齐 ERC/DRC/BOM 导出；
- 将 STEP 输出交给 Magni 做真实几何干涉检查。
