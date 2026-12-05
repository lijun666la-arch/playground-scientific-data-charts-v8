# 数据图表生成检查

适用于从表格、统计结果和实验记录生成定量图。先读任务指定图型和源材料。为每个面板记录图型、顺序、分组、数据口径、字段、单位、排序及是否允许裁切。预先从原材料选取端点、极值、异常行或关键数值作为核验点，写入检查清单。先有预期，再有图。

`scripts/draw.py` 支持 `bar`、`line`、`scatter`、`boxplot`、`heatmap`、`diagram` 和多面板组合。表格读取、过滤和尺度选择见 [定量图表方法](quantitative.md)。箱线图用 `x` 指定分类列，`y` 指定原始观测列。箱体记录 Q1、中位数、Q3、Tukey 1.5 IQR 须端、样本量与 SVG 组件 ID。每个源行可回查到对应箱体。任务要求其他统计方法时按指定方法单独计算和绘制，保留统计口径与证据。

运行 `python3 scripts/check_figure.py charts --plan PLAN --output OUT --report REPORT`。在 `PLAN.checks.charts.panels` 依次指定 `type`、`panel_label`、`rows_per_series`。箱线图另给 `box_sample_counts`。可用 `probes` 指定抽查项目，例如：

```json
{"series":1,"row":1,"plotted":{"y":6.4},"error_extent":[5.9,6.9]}
```

索引从 0 开始。程序检查图面板、实际 SVG 图元、数据行数、数值抽查、箱体 ID 和裁切报告。任务明确要求局部视图时配合 `permit_clipping` 和绘图规格的 `clipping_reason`。缺列、空值或统计口径有歧义时定位源行并保留已知成果。无定量面板时可为本项填写 `not_applicable_reason`，同时沿 [示意图与编辑](diagram-edit.md) 核对科学关系。

## 判断统计图是否容易正确解读

先保留任务要求的图型和比较对象。对小样本连续数据，若有原始观测且任务允许，优先展示个体值，或在指定汇总图上叠加观测。箱线面板可设 `show_observations: true`，并在检查清单声明 `observation_marks`；重复值仅横向错开，保留原纵坐标。未给原始观测时说明限制。合并处理组、系列或批次前核对是否得到授权，汇总图明确写出合并口径；保留独立比较所需的分组。见 [小样本原始观测的展示研究](https://doi.org/10.1371/journal.pbio.1002128)。
