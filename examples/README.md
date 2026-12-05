# 最小调用示例

本例使用人造传感器读数、流程和编辑工作单。正式案例在运行时另行读取。

Synthetic procedure: The sensor sends the measurement signal to the reader. The reader records measurements in a data table.

Synthetic edit request: Recolor the existing series and replace the first run of its title. The title must still read “Instrument response over time” with its first run bold.

从 Skill 根目录执行：

```sh
out="$(mktemp -d)"
cp examples/spec.json examples/samples.csv "$out/"
cp examples/example-result.json "$out/result.json"
python3 scripts/draw.py "$out/spec.json" "$out"
python3 scripts/edit_svg.py examples/original.svg examples/changes.json \
  "$out/edited.svg" "$out/edit-record.json"
python3 scripts/verify_case.py --case examples/case.json --output "$out" \
  --manifest examples/manifest.json --report "$out/verification.json"
```

预期可打开的组合图为 `demo.svg`、`demo.png`、`demo.pdf`。图元 `panel-1-s2-r5` 回到 `samples.csv` 的 C5（6.4 mV）和 D5（SD 0.5 mV），误差区间 5.9–6.9 mV。`demo-map.json` 保存三节点与两条有来源的连接。受控编辑改变指定路径颜色与标题的第一个文字段。交付核验重新读取源表和 SVG，检查 4 个映射行、5 个示意图对象与导出文件。

## 从原始任务开始的完整样例入口

把 [task-input/task.md](task-input/task.md)、同目录的 `case.json`、两份 CSV 和制图规范一起交给 Agent。从文件中提取要求后，先构建验收清单，再生成双面板绘图规格和样式配置。按 Skill 入口逐项执行五个检查并完成案例结果。这一组输入从任务与材料开始。上方命令可单独测试已经构建好的绘图规格。
