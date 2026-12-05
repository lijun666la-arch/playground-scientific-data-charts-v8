# 交付与复核

按原 `output_contract` 交付。若合同词义宽泛，正文或附表包含原始文件、表/列/行、版本/哈希、图元或面板 ID、衍生步骤、修改记录与复跑命令。SVG 文本可编辑，关键数据与图形按组保留；采用其他源格式时留可改的原生对象。归档绘图所读的中间数据或交代如何从题供原文件再生成它。示例依赖 Matplotlib 3.10.8，上游为 matplotlib.org，Python 依赖按平台预装资源说明优先。字体使用环境已安装的字体，避免未经授权打包字体。
 
- 检查 SVG 的 viewBox、尺寸、可编辑文字、分组、重名 ID、引用可解析及源图元 ID 是否存在。PDF 检查页尺寸和矢量/字体，能用时运行 `pdfinfo`、`pdffonts`，随后以 `pdftoppm` 实际渲染。PNG 检查像素宽高、DPI 元数据、透明度和实际色彩空间。常规绘图脚本默认 RGB，合同需要指定 ICC 或 CMYK 时按要求使用相应工具并核查转换结果。除非案例另有要求，保留真实 SVG、PNG 和 PDF。
- 当从 SVG 导出时优先使用 Inkscape CLI，可用 `inkscape edited.svg --export-filename=edited.pdf` 及 `inkscape edited.svg --export-filename=edited.png --export-dpi=300`。简单 SVG 可用 `cairosvg edited.svg -o edited.pdf` 和 `cairosvg edited.svg -o edited.png --dpi 300`（用 `--output-width`/ `--output-height` 明确目标像素，额外检查/补写 PNG DPI）。CairoSVG 需要系统 Cairo，渲染前查字体与 SVG 特性支持。含浏览器特有 SVG/CSS 时比较原渲染并选保真渲染器。外链资源依赖和缺字均需定位，避免编辑后默默丢失。
- 打开实渲染检查字号、长标签、箭头指向、区室、图例、对齐、裁切、色条与低对比度问题。脚本可报告导出字节、SVG ID 对应、图布像素等能自动观察的指标。数值设定、单位、科学逻辑、遮挡、实际字体和拼写由执行 Agent 回看复核，记录使用过的工具和检查结果。绘图器会按实际字形查找本机字库，保留主要字体并为缺字启用回退，可通过 `fallback_fonts` 优先指定字体。字体回退失败或后端仍报告缺字时停止交付。用 `fc-list :lang=zh family` 等工具确认预装字体，回看实际栅格和 PDF 文字。SVG 继续编辑所需字体和环境要求写入交接说明。
- 区分出图成功和合同达成。未完成检查写实际状态。若预算不足，先确保至少一张真实、可打开且可追溯的图及有效 `result.json`，按案例重要性补齐；缺失/冲突与已完成文件均留证据。

## 运行前的交付清单与运行后的核验

每个案例从 PDF、原图、表格和任务说明列出必须交付的面板、文件名、格式、尺寸、精确数据及版式限制。先记录这些核验条件和证据位置，再绘图。执行过程中保留源文件版本、已用的输入、脚本、导出和实际失败状态。按同输入、相同版本与导出参数记录已检查项、运行耗时、返工次数，在可获得基础 Agent 对照结果时再计算实际增益。

整理完成后调用：

```sh
python3 scripts/verify_case.py --case /input/case.json --output /app/output \
  --manifest /app/work/artifacts.json --report /app/output/verification.json
```

`artifacts.json` 是数组。每项至少有输出目录下实际文件的相对 `path`。常用可选要求包括 PNG 的 `pixels`、`dpi`、`transparent`，PDF 的 `pages`、`points`、`vector`，以及 SVG 的 `editable_text`、`required_ids`。用绘图器生成的 SVG 可同时指定相对 `source_map` 和 `drawing_spec`，校验器重新读取原数据，逐行核对坐标、值、误差跨度、源哈希、图元 ID 和导出哈希。

校验器可直接读取标准 JSON Schema、简单字段列表或字段映射。合同包含其他复杂结构或用文本描述时，从原合同逐项转录约束为本地 JSON Schema，额外传入 `--schema /app/work/output-schema.json`；回看层级、类型和允许值。核验器输出文件检查报告。科学关系、复杂版面和渲染需要人工式复核，判断依据记入案例结果。若需验证 PDF 可编辑向量或文字，优先通过 PyMuPDF，否则用 Poppler 确认实际渲染并另行核对矢量结构。
