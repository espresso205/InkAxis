# 二维图纸读取

调用`from inkaxis.io2d import load_drawing`，再执行`load_drawing(path, layout=layout)`。路径可指向JSON、DXF或PDF文件，返回值遵循 [数据约定](contract.md)。下面用NX 7.5的part_16示范如何从已核对的纸幅和比例划分视图。

```json
{
  "projection": "first",
  "sheet": {"format": "A1", "width": 841, "height": 594, "scale": 2},
  "views": [
    {"id": "IX75_FRONT", "role": "front", "page": 1, "box": [210.15, 484.4, 402.85, 521.1]},
    {"id": "IX75_TOP", "role": "top", "page": 1, "box": [210.15, 259.15, 402.85, 391.85]},
    {"id": "IX75_LEFT", "role": "left", "page": 1, "box": [518.15, 484.4, 650.85, 521.1]},
    {"id": "IX75_A", "role": "section", "page": 1, "box": [210.15, 141.9, 402.85, 178.6]}
  ]
}
```

- `layout`为可选字典。纸面毫米从左下角起，横轴向右、纵轴向上。页码从1起。DXF使用模型空间原点，可用`dxf_layout`指定一个图纸空间，其页码为1。DXF单位默认读取文件，可用`units`指定mm、cm、m、in或ft。PDF使用已旋转页面的可见边界。
- 每个视图框`box=[x0,y0,x1,y1]`也可写作`bounds_mm`。允许整页单视图省略框。比例优先采用视图`scale`，其次为`layout.scale`、`layout.sheet.scale`，值为纸面长度除以实际长度。局部坐标按`(纸面坐标 - 视图框左下角) / 比例`换算。未提供比例或未分区时保留待核对提示，不从标准答案或标注值反推比例。标准化JSON已含零件毫米坐标，直接读入，无需提供layout。
- `layout.layer_map`可按DXF图层名或PDF可选内容层名映射至`visible`、`hidden`、`center`、`hatch`、`unknown`，或用`ignore`明确排除图框等。可选`layout.min_width_mm`仅保留达到指定纸面线宽的几何，适用于单独复核粗实线。启用后会提示细线未参与。NX展平导出的细线可能混入文字轮廓、标注及剖面，不可据此声称已完成虚线和中心线校验。
- 顶级`warnings`是中文字符串列表，`dimensions_readable=false`表示无法可靠建立工程尺寸关联。完整的文字及候选标注仍可供人工核查。`source`记录来源类型与导入统计。

## 分区与校准

把上面的JSON存为`layout.json`后，可在样本目录中运行下面的示例。每个加载结果都可以保存为标准化JSON，再次载入时省略`layout`。

```python
import json
from pathlib import Path
from inkaxis.io2d import load_drawing

layout = json.loads(Path("layout.json").read_text(encoding="utf-8-sig"))
drawing = load_drawing("drawing.dxf", layout=layout)
print(drawing["source"]["counts"])
for warning in drawing["warnings"]:
    print(warning)
Path("normalized.json").write_text(
    json.dumps(drawing, ensure_ascii=False, allow_nan=False, indent=2),
    encoding="utf-8",
)
```

视图框应覆盖零件轮廓和测量端点，尽量避开图框、文字和标题栏。框内没有足够图元时保留空视图与提示。只导入完整落入一个视图的图元，跨框和重叠归属的笔画会排除。图元落在所有框外时计入`outside`。配置中没有列出的页面不参与。各图可以单独配置视图区或局部放大比例。已知位置可用`局部坐标 × scale + 视图框左下角`还原到纸面，辅助在原图定位。

DXF模型空间可能按实长1∶1绘制，标题栏显示的是打印比例。若DXF中55mm的线段表示长55mm的零件，模型空间应填`scale=1`。PDF打印后该线段若只有27.5mm，PDF应填`scale=0.5`。NX的内部相机倍率也不能直接用作图纸比例。建议从可信出图设置、标定尺或已确认的视图元数据确定比例。宽度阈值是纸面值，不参与比例换算。

## 证据与限制

| 项目 | 导入行为 |
| --- | --- |
| 标准化JSON | UTF-8，可带BOM。检查单位、视图ID、同一视图内的图元ID、坐标、正直径、有限数值、比例和页码。缺少尺寸字段会标为不可核对。标准化坐标不会二次缩放。 |
| DXF几何 | 使用ezdxf读取直线、圆、圆弧、椭圆、样条、折线、非实心剖面填充及嵌套或阵列块。保留实例路径、原图层、线型和可读线宽。继承BYLAYER、BYBLOCK和0层，排除关闭、冻结和不打印图层。图纸空间仅处理其中实际存在的图元，暂不重建视口中的模型内容。 |
| DXF尺寸 | 将原生DIMENSION的显示文字、实测值、测量端点及位置分别保存。线性尺寸按指定方向测量，角度使用度数。依据圆心和实测直径各0.03mm容差关联唯一整圆。两线角度、显示内容冲突、非毫米标注等会提示复核。渲染尺寸的匿名块不会重复进入轮廓。 |
| PDF矢量 | 采用PyMuPDF读取显示方向下的直线、矩形、四边形和三次Bézier曲线。按每英寸72点换算。按图层、虚线节距及线宽初分线型。没有可靠图层和虚线信息时，将线宽至少0.35mm的实线标为可见，其余标为未知。该阈值是识别启发式。纯填充、透明路径和栅格图像不作轮廓，扫描件需要另行识别。 |
| 拟合整圆 | 按同层同线宽的端点连接闭合曲线。拟合要求至少16段、最大角间隔24°、单圈单向、最大径向偏差不超过半径的0.35%。结果保留`inferred`、原片段`source_ids`和最大径向偏差`fit_error_mm`。开放圆弧仍为折线。闭合笔画可能来自文字或圆形符号，重复同心圆也可能来自同一沉孔。 |
| 文字 | 顶级`texts`保留TEXT、MTEXT、ATTRIB或PDF文字及纸面位置。可读的简单数字或引注另列在`annotation_candidates`，标为`uncertain`，不会用文字框中心冒充特征位置。无原生关联的PDF无法单独证明尺寸真实性。 |

DXF和PDF的`source.counts`汇总实际导入、排除和未识别的数量。零次的可选计数可能省略。`geometry_readable`仅表示至少有一条几何或一个圆可读取。请结合`warnings`、`source.needs_review`和`dimensions_readable`判断证据是否足够。涉及比例、分区、未知线型及未关联尺寸的项目应转人工复核。纯位图不应据此给出几何分。

## 复现检查

独立测试运行`python -m unittest tests.test_io2d`。设置环境变量`INKAXIS_R10`指向本机R10压缩包后，运行`python -m unittest tests.test_io2d_nx`，读取包内15对经核验的DXF和PDF。测试只在临时目录中处理副本。

在R10的`verified/part_16`上，采用上文四个视图框及2∶1比例，DXF与PDF各读出2,221条曲线和14个拟合整圆，其中主视图3个、俯视图11个。两种格式的14个圆均能在0.01mm圆心及直径容差内唯一配对。2,163条曲线的原始线型缺乏可靠证据，另有57条跨框图元未纳入。DXF已打散尺寸，PDF的文字层含透明文字，两个文件均须另查原生尺寸关联。该检查验证了同源图纸的读取一致性，无法据此推断零件有14个孔或学生评分准确率。
