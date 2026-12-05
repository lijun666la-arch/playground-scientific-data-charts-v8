# 样式调整检查

从目标期刊规范、给定模板或团队文件摘录可检验的数字和来源版本。将字号、线宽、配色、图例、面板尺寸、列数和留白保存为可复用 JSON。参考 [示例样式](../examples/style.json)。绘图规格中的 `style_profile` 指向该 JSON，路径相对于规格本身。共有样式在配置中统一设置，作品的特殊覆盖要记录依据。

样式配置支持 `font_family`、`font_size_pt`、`line_width_pt`、`axis_width_pt`、`error_width_pt`、`marker_size_pt`、`palette`、`legend_loc`、`columns`、`size_inches`、`w_pad_inches`、`h_pad_inches`、`wspace` 和 `hspace`。面板级图例位置及系列颜色优先。记录配置文件哈希和实际应用值。

运行 `python3 scripts/check_figure.py style --plan PLAN --output OUT --report REPORT`。在 `PLAN.checks.style` 指定相对清单的 `profile` 和独立摘录的 `properties`，按任务加入 `font_family`、`series_colors`、`legend_locations`。颜色用小写六位十六进制。如要求从导出件抽查字体和线宽，用 `text_sizes` 的 `panel,text,size_pt` 和 `strokes` 的 `svg_id,width_pt`。热图规范用色标和范围检查，勿填离散系列颜色。

保留式编辑若用原生 SVG 而无绘图映射，可提交 `svg_attributes` 数组，每项指定 `svg_id` 和实际属性字典 `attributes`。继承的 CSS、模板几何、图例是否遮挡内容及渲染后的留白还要打开目标文件检查。只勾选实际验证过的样式。

## 多面板与最终图尺寸

并排面板承载同一物理量、用来直接做横向比较时，默认共享单位、尺度、范围和刻度。需要不同范围时写明理由，并让读者能看清尺度差异。柱图保持零基线。图注和统计说明放在面板之外，轴名保留变量和单位。`notes_position: figure_caption` 可把绘图规格的说明放进独立图注。组色在各面板保持同一含义；合并组用不同的中性色或形状。按目标物理尺寸打开 PDF，检查留白、辨识度、图例和标注位置。

## 目标期刊配置

`gridlines` 控制定量轴背景网格，`panel_lettercase` 控制自动面板编号的大小写。任务要求的显式面板字母优先。字体、字号、图宽和留白沿用其余样式字段。默认使用带刻度的直线坐标轴。坐标正方向或关系箭头有明确语义时按任务使用，期刊对专门示意图的要求优先。

[期刊样式对照示例](../examples/style-journal-example.json) 用于检验改版后图面是否改变以及源值是否一致。示例选取关闭背景网格、缩小宽度和调整面板大小写作为可配置项。实际投稿另按 [Nature 制图指南](https://research-figure-guide.nature.com/figures/preparing-figures-our-specifications/) 或目标期刊的当前要求逐项核对。
