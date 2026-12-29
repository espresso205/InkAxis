# STEP独立三视图

在项目环境安装`.[projection]`后，可用Open CASCADE直接投影STEP或STP。此入口不需要NX。若课程要求NX 7.5原生文件及特征核验记录，请使用 [NX工作站流程](nx75.md)。

```python
from pathlib import Path
from inkaxis.io2d import load_drawing
from inkaxis.orthographic import convert_step

folder = Path("runs/plate-ortho")
m = convert_step("plate.step", folder, title="六孔板")
print(m["status"], m["verified_dxf_dimensions"], m["warnings"])

drawing = load_drawing(folder / "drawing.json")
dxf = load_drawing(folder / "drawing.dxf", layout=m["layout"])
pdf = load_drawing(folder / "drawing.pdf", layout=m["pdf_layout"])
```

每个模型应使用单独的输出目录。重新转换会更新四个同名文件。程序在临时目录完成转换和回读，再发布文件，最后更新清单。如果目录中已有`nx-check.json`，会提示改用其他目录以免覆盖原生流程的结果。

| 文件 | 可核对内容 |
| --- | --- |
| `drawing.json` | 按[图纸约定](contract.md)保存零件毫米坐标、图元、尺寸、视图框、比例、图元编号与DXF句柄。建议用它对照作业。 |
| `drawing.dxf` | A3横向图框和标题栏。实线、虚线、中心线、标注、图框分层。线性与直径标注采用DXF的DIMENSION实体，保留定义点、显示内容和尺寸图块。 |
| `drawing.pdf` | 单页矢量图纸，嵌入中文字体，图形和尺寸图层可区分。回读配置可排除辅助笔画，PDF文字只供查看。 |
| `manifest.json` | 与函数返回值一致。含源文件摘要、输出文件摘要、模型包络、面和实体数量、投影方式、视图统计、两套回读分区以及复核提示。 |

## 如何核对一项尺寸

六孔板的俯视图包含四个直径8mm的圆，共用`4×Ø8`引注。打开`drawing.json`，在`role=top`的视图中查找`kind=diameter`且`value=8`的尺寸。其`target`为引线指向的圆，`targets`列出四个图元，`points`是直径两端。用`dxf_handle`找到DXF实体后，`INKAXIS`扩展数据的前两项为视图编号和尺寸编号。导出会重新打开DXF，检查编号、文字及实测值。清单中的`verified_dxf_dimensions`仅统计通过回读的已生成尺寸。

DXF模型空间使用成图纸面毫米，标注实测长度除以`sheet.scale`后为零件毫米。JSON视图中的`box`为投影包络。清单的回读分区向外扩3mm，以容纳越出轮廓的中心线。按各自分区还原纸面坐标时，使用对应的框左下角和比例。

## 默认投影与复核范围

- 按STEP的世界坐标采用第一角投影。主视图从 −Y看向模型，俯视图从 +Z看向模型，左视图从 −X看向模型。视图固定为等比例，左视图位于主视图右侧，俯视图位于下方。长轴方向与课程指定方向不一致时，应先调整模型方向。
- 优先对模型边界表示做精确消隐。合并共线、同圆的可见片段，隐藏线中与实线重合的部分会扣除。投影失败时尝试三角网格消隐并提示复核。非圆曲线离散为折线。近圆闭合曲线可能被拟合成圆，保留来源片段和拟合误差，跳过自动直径标注。
- 自动标注范围包括三个方向的外形尺寸、可见整圆的直径和可布置的圆心位置。同视图等直径投影共用引注。装配体中的重叠、不同孔深、通盲、沉孔层次及不同零件上同径圆的语义仍需教师确认。程序不推断材料、公差、加工要求或剖视方案。
- `generated`表示流程完成且未触发当前提示，`review`表示图中仍有待核实的拟合或待补的尺寸。无可用投影、输入无效或导出回读失败会抛出异常。状态和分数都不能替代工程审签。

## 复现

```powershell
.\.venv\Scripts\python.exe -X utf8 -m unittest tests.test_orthographic
$env:INKAXIS_STEP_DIR = "E:/InkAxisRuns"
.\.venv\Scripts\python.exe -X utf8 -m unittest tests.test_orthographic.StepCorpusTest
```

第二项遍历给定目录第一层的STEP和STP文件，临时生成图纸，再将结构化结果与独立导入的DXF对照。开发时用01至21号样件、六孔板、改错板及装配体共24件运行，生成了72个视图和285项可回读尺寸。24份DXF的已有尺寸和图形与各自JSON一致。9份包含标注空间不足或拟合整圆的提示。该实验检验投影导出和回读的一致性，未测量工程标注的完整率或教学评分准确率。
