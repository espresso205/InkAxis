# 尺寸标注与孔组引注评测

输入采用[图纸数据约定](contract.md)。参考图负责指定本题应标的项目。程序比较已配准的二维图元和标注，无法从参考图中根本没有的标注推断制造要求。没有可比证据时返回`score=null`。只要有`severity="review"`的问题，即使其余字段全对，仍须教师复核。

```python
from inkaxis.geometry import compare_geometry
from inkaxis.dimensions import compare_dimensions

def inspect(reference, candidate):
    geometry = compare_geometry(reference, candidate, tolerance=0.25)
    return compare_dimensions(reference, candidate, geometry, tolerance=0.25)
```

几何容差与标注容差可分开取值。后者用于尺寸配对、显示值与参考值、显示值与实测值的绝对差。长度按零件毫米，角度按度，数量与类别须完全相同。示例参数供调试，生产或教学使用前应由题目制定者校准。

## 记录一组反面沉孔

下面是一条视图内引注。四个`targets`是同一视图中的沉孔大圆，`target`是引线实际指向的圆。引线可改指组内另一孔。图元编号只在各自图内有意义。若候选图只保留一个明确的引线目标，请在文字或`quantity`中保留数量。

```json
{
  "id": "DIA_3",
  "kind": "diameter",
  "target": "h1",
  "targets": ["h1", "h2", "h3", "h4"],
  "quantity": 4,
  "value": 14,
  "measured": 14,
  "text": "4X ⌀14 REV DP7 <O>8.2 THRU"
}
```

本例也可用`4-Φ14反面 深7 ⌀8.2通`表达。程序分别核对主径、数量、开口面、深度、导孔径及贯通。也可直接提供结构化字段`side="back"`、`depth=7`、`through_diameter=8.2`、`through=true`。支持`bore_depth`、`pilot_diameter`、`included_angle`、`drill_angle`等别名，以及`FLAT`、钻尖角`118 DEG`和`⌵ ⌀16×90°`等常见片段。请以实际可见文字填写`text`。若同一数值与缓存的`value`冲突，优先使用可解析的显示值。

- 实测值由`measured`、关联圆径或明确的测量端点提供。组内多个已关联圆的差异只报告最严重的一处。发现文字与实测冲突时，保留参考值、显示值、实测值和差值，合并该字段的错误。仅凭差异无法判断修改意图。
- `anchor`是被测特征点，`points`是两个尺寸界线起点。两者都在本视图的局部坐标系内。尺寸线位置、文字位置和本地图元编号均不作为跨图相等的条件。按`axis="x"`或`"y"`测量时比较投影长度。允许端点顺序互换。对角线可用`axis="aligned"`。
- 参考图未给出分组成员时，仅当指定圆与同层、同直径、同心各级结构一致的圆恰好满足数量，才补全孔组。候选图的数字不能决定参考孔组。共用引注与逐孔标注可互换，条件是成员齐全且字段和实测一致。同一孔的独立深度与直径引注可以合并。不同视图或不明引线需要人工核对。
- 同一视图内按X、Y方向分别建图。尺寸起止位置是节点，正确的线性标注是边。边若连接了已经连通的两个位置，则记录闭链涉及的标注编号。重复控制单列，圆括号包围的参考尺寸或`reference=true`退出控制链。默认保留基准要求，教师可在参考图顶层明确设`allow_equivalent_chains=true`，接受端点可通过有效尺寸互相推得的替代表达。程序按行进方向加减分段注值，再核对总长。例如30.2与40.2分别只偏0.2，但合计70.4已超出70 ± 0.25的范围。该选项适用于允许改换基准的练习，尚未计算制造公差累积。
- 将`uncertain=true`用于整条不确定的标注，`uncertain=["depth"]`可仅暂缓一个字段。无法可靠读回时设置`dimensions_readable=false`。缺省`dimensions`代表缺证据，显式空数组表示该视图经核对确实没有控制尺寸。在不可读、配准不可靠、孔未匹配、目标含糊或文字未归属时，相关项目转复核。

## 读懂结果

`matches`给出参考与候选的视图、标注编号和各字段判定。可用`ref_targets`、`cand_targets`反查原图，合并时还保留来源编号。输出的锚点与测量端点已统一到参考视图坐标。问题列表`issues`提供稳定代码、严重度、建议和对应证据。

| 代码 | 含义 |
| --- | --- |
| `missing_obligation` | 缺少控制尺寸或引注中的必填字段 |
| `dimension_target_mismatch`、`dimension_kind_mismatch` | 指向另一对象，或混用半径与直径 |
| `dimension_measurement_mismatch`、`dimension_value_mismatch` | 显示值与实测或标答不符 |
| `dimension_quantity_mismatch`、`dimension_callout_mismatch` | 数量、方向或终止形式不符 |
| `duplicate_dimension`、`closed_dimension_chain` | 重复控制或闭合尺寸链 |
| `dimension_symbol`、`decimal_comma` | 符号或题设小数格式待改 |
| `dimension_review` | 需要复核的原始记录或解释 |

`metrics.reference_count`、`candidate_count`按已配准视图的原始控制标注计数。合并后`comparable`是可判定的项目数，`correct`是其中正确的项目数。整条缺失或错指的引注合并记录一处，单项深度错误按一个字段计，与孔数无关。`pending`记录待查项目，仍应读取全部`review`证据。

| 指标 | 计算方式 |
| --- | --- |
| `obligation_coverage` | 正确项目数除以可判定项目数 |
| `numeric_accuracy` | 同时通过参考数值与已有实测核对的数值字段数除以可比较数值字段数 |
| `syntax_rate` | 通过本模块符号和小数点检查的引注数除以实际检查的引注数 |
| `duplicates`、`closed_chains`、`equivalent_chains` | 重复、闭链和被接受的替代链计数 |

比率取0至1，分母为零返回`null`。尺寸项建议分按`100 × correct / (comparable + duplicates + closed_chains + 0.25 × syntax_errors)`计算，保留两位小数。多项格式提醒在一条引注中只计一次。这是可解释的教学试算权重，尚未经过教师盲评校准。分数仅代表可比项目，不能据此直接发布整图成绩。

## 复现和边界

```powershell
python -X utf8 -m unittest tests.test_dimensions tests.test_dimensions_integration
```

可选设置`INKAXIS_R10`指向本机R10图包的ZIP文件，再运行同一命令。集成测试从`verified/part_16`回读孔与`DIA_3`，由俯视投影中的15个圆参与配准。模拟改指同组另一孔时六项均通过。仅将沉孔深度由7改为9后报告一项错误，尺寸项得分为83.33。这是对真实参考数据的人工改错测试，不能代表手绘识别率。

检查项目参考GB/T4458.4、GB/T16675.2涉及的尺寸符号、重复控制和简化标注主题。小数点格式、闭链筛查、默认容差及评分权重属于本项目约定。此模块不提供国标合规认证。装配图、复杂公差与配合代号、跨视图等效引注、非标准自由文本、字形遮挡和加工工艺要求仍需人工判断。
