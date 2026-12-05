# 按原任务执行与验收

## 先从材料写工作单

在实际原始文件中找齐任务、案例合同、数据、文章或现有图。提取完整案例合同、必交文件名、源定位和可判定的验收条件。样本值和关系从已有证据取得，绘图规格由执行 Agent 编写。工作单示例：

```json
{
  "case_id": "示例案例",
  "branches": ["chart"],
  "source_files": ["/input/data.csv"],
  "required_files": ["figure.svg", "figure.pdf", "figure.png", "figure-map.json"],
  "acceptance": [
    {"requirement": "使用原表均值及 SD", "locator": "task.md §1；data.csv 表头"}
  ]
}
```

```sh
python3 scripts/case_delivery.py prepare --case /input/case.json --task /input/task.md \
  --work-order /app/work/work-order.json --output /app/output --record /app/work/prepared.json
```

如果原合同允许提交中间状态，编写真实的部分结果，可加 `--partial /app/work/partial.json`。脚本先校验合同再保存。合同无法容纳部分状态时，先在工作目录记录进度，保留已完成的实际产物。碰到非标准合同，可将原要求逐条转成 JSON Schema，用 `--schema` 核对。

## 先完成可交付图稿

- `chart`。使用实际表数据。按 [制图](chart-check.md) 核对图型与关键值，先产出 SVG 与目标导出件。同一输入的表格行、单位和误差端点列入独立检查。
- `diagram`。按 [示意图](diagram-edit.md) 建立实体和关系表，逐条回到原文和条件。最先画清核心关系，再检查可编辑性及证据覆盖。无定量图时，`charts` 可注明不适用。
- `edit`。复制原 SVG，按任务逐对象修改并渲染。检查清单顶层加 `edits`，每项写 `original`（原输入）、`edited`（输出目录中的相对路径）、`changes`（V3 编辑指令 JSON）。原文件和指令路径相对检查清单目录，也可用绝对路径。校验器重放允许的变更，并将预期 SVG 与实际 SVG 做结构比对。
- 混合任务可列多个分支，按合同的必交顺序保存。五个 V3 命令继续可独立调用。

## 回看实际预览并完成合同

用真实渲染结果逐个记录观察，包括图注单位、遮挡、样本数或机制箭头。工作目录中的目检 JSON 包含 `case_id` 和 `previews`。每项有 `path`（输出目录中的渲染件）、`sha256`、`status` 和 `observation`。通过用 `pass`。脚本验证观察对应当前文件，科学含义和版式由实际查看者判断。遇到失败或缺失证据，保留已完成图稿和真实部分结果。

```sh
python3 scripts/case_delivery.py finish --output /app/output \
  --prepared /app/work/prepared.json --plan /app/work/figure-checklist.json \
  --candidate /app/work/result-candidate.json --review /app/work/visual-review.json \
  --report /app/output/figure-checks.json
```

最后一步重读原始文件，验证结果合同、工作单要求的文件名、适用检查和预览哈希。检查失败会保留已有结果。成功后才写入候选 `result.json`。在案例要求的证据或来源字段中附上检查报告、渲染件和关键原始证据。

### 从结果入口检查文件链接

交付校验会检查常规 `artifacts` 字符串数组中的相对文件路径，并校验以 JSON 路径表示的 `checks` 是否指向本次报告。真实文件应出现在验收清单中，验收报告由最后一步写出。必交文件既要实际存在，也要能从结果入口找到。

合同使用嵌套或自定义路径时，在检查清单顶层添加 `result_paths` 明确字段，例如 `[{"pointer":"/main/figure","kind":"artifact"},{"pointer":"/review/file","kind":"report"}]`。同一字段可以指向单条路径或路径数组。只声明按合同确实代表本地交付文件的字段。文件路径或对应关系错误时保留已经产生的部分结果。
