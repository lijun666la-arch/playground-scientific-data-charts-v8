# 可编辑源文件与导出检查

按工作单确认必交格式、物理尺寸、DPI、背景和色彩要求。优先保存有结构和活文字的 SVG 作为可编辑源，并按任务导出 PDF 和 PNG。若任务要求 PPTX，保留可编辑的原生形状、图表或表格，并用实际软件另做渲染预览。检查字体授权与嵌入条件，保留必要字体的名称及版本。

运行 `python3 scripts/check_figure.py exports --plan PLAN --output OUT --report REPORT`。在 `PLAN.checks.exports` 声明 `required_formats` 和相对清单的 `manifest`。文件清单的 `path` 均相对输出目录：

- **SVG** 可要求 `editable_text` 与 `required_ids`。程序检查文件结构、内部引用及活文字。SVG 仍需目标环境具有对应字体或保留等效预览。
- **PNG** 可检查 `pixels`、`dpi`、`transparent`、`color_mode`、`icc_profile_required` 和 `icc_profile_name`。绘图规格填 `"png_profile":"sRGB"` 可嵌入 sRGB 配置。
- **PDF** 可检查 `pages`、`points`、`vector` 和 `embedded_fonts`。用 PyMuPDF 实际渲染并检查字体对象。矢量检查只证明页面确有矢量或文字对象，仍需回看关键面板。
- **PPTX** 的 `editable_objects` 检查每张幻灯片中存在原生对象。仍需确认关键图元可编辑，并核对实际渲染。指定 CMYK 或专用印前配置时用具备色彩管理的工具单独生成和验证，再记录色彩配置与报告。

通过五项检查后，按案例合同补齐结果与路径，再执行 [案例和交付校验](delivery.md)。文件打不开、缺字体、核验项缺证据时，记录具体失败和已保留的产物。
