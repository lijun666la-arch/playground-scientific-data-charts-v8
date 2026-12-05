---
name: source-bound-scientific-figures
description: 从科研任务及原始材料生成或编辑可溯源的科研图稿，检查图表、样式、标注、数据溯源及可编辑源文件和导出件。
---

# 可追溯科研制图

1. 读实际的 `case.json`、`task.md` 和原始材料。按[案例工作单与验收](references/case-workflow.md)确定原合同、必交文件和证据位置。在 `/app/work` 工作，成果写入 `/app/output`，合同允许时先保存真实的部分结果。
2. 选择适用分支，先把任务要求的可编辑源稿和导出件做出来。
   - [源值图表](references/chart-check.md)。从实际表格取值，保留源字段、行号和图元 ID。按 [样式要求](references/style-check.md) 应用目标配置。
   - [示意图或机制图](references/diagram-edit.md)。从原材料提取实体、方向和实验条件。在图中标出会改变结论适用范围的条件，区分观察与假说。
   - [保留式编辑](references/diagram-edit.md#原-svg-的指定改动)。复制原图，只改任务指定对象。重放允许的操作，复核成品和其他对象。
3. 打开最终 PDF 或 PNG，核对实际标签、方向、数据映射与遮挡。按工作单用 `case_delivery.py finish` 校验适用检查及文件路径，再写合同要求的 `result.json`。失败时保留图稿和真实部分结果。

## 五项检查接口

| 方向 | 子命令 | 专门参考 |
| --- | --- | --- |
| 数据图表生成 | `charts` | [图表检查](references/chart-check.md) |
| 样式调整 | `style` | [样式检查](references/style-check.md) |
| 标注校验 | `annotations` | [标注检查](references/annotation-check.md) |
| 源数据关联 | `provenance` | [溯源检查](references/provenance-check.md) |
| 可编辑源和导出 | `exports` | [导出检查](references/export-check.md) |

```sh
python3 scripts/check_figure.py all --plan /app/work/figure-checklist.json \
  --output /app/output --report /app/output/figure-checks.json
```

将 `all` 换成单个子命令可独立执行。清单含 `case_id`、输出目录内的 `svg`、可用时的 `map`、`spec`、以及 `checks` 下各方向的期望项。任务合同和实际图型决定哪些检查适用，`not_applicable_reason` 仅用于说明有依据的业务不适用。输出件检查必须执行。脚本退出码非零时读取相应方向的具体失败原因。

可从 [原始任务样例](examples/task-input/task.md) 开始，按上述流程自行提取并生成中间文件。底层绘图和校验调用见 [最小例子](examples/README.md)。依赖见 `requirements.txt`。局部 SVG 修改仅使用 Python 标准库。
