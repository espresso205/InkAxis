# 图纸数据约定

Python3.12。所有接口接收或返回可直接序列化的dict/list/str/int/float/bool/None。长度单位为零件毫米，视图局部右手坐标，x向右，y向上。图元坐标已除以纸面比例。每页自左下起的图纸坐标、偏置可另附。id为稳定字符串。字段没有证据可省，禁止猜测或将缺失当成通过。

```json
{"id":"plate","units":"mm","projection":"first","sheet":{"format":"A3","width":420,"height":297,"scale":1.0,"title_block":true},
 "views":[{"id":"front","role":"front","page":1,"box":[30,80,130,160],"scale":1.0,
 "curves":[{"id":"l1","layer":"visible","points":[[0,0],[80,0]]}],
 "circles":[{"id":"h1","layer":"visible","center":[40,12],"diameter":10}],
 "dimensions":[{"id":"d1","kind":"diameter","value":10,"quantity":1,"text":"⌀10","target":"h1","anchor":[40,12],"points":[[35,12],[45,12]],"measured":10,"axis":"x"}]}],
 "warnings":[]}
```

- projection为first/third或缺省。role为front/top/left/right/back/bottom/section/detail/unknown，box可选，页上真实外接矩形[x0,y0,x1,y1]mm。scale为图纸长度/实长。curves含折线、离散非整圆弧，不重复整圆，闭合必须重复首点。layer为visible/hidden/center/hatch/unknown。circles整圆可同心。dimensions属于某个视图，kind为linear/diameter/radius/depth/angle/chamfer/note或子模块扩展。anchor为被测特征位置（不是文字框位置），points是尺寸的两个实际测量起点，不确定就不填。quantity为合并引注的数量，target指向该视图circle或curve；可加targets数组。无归属文字可放顶级dimensions。若字段整体不可判（例如无文本层），warnings要注明且顶级设dimensions_readable=false。
- inkaxis.io2d.load_drawing(path, *, layout=None)读取JSON/DXF/PDF，输出上述结构，layout是可选的分区配置dict，由io2d定义说明。独立模块无NX依赖。
- inkaxis.geometry.compare_geometry(reference,candidate,*,tolerance=0.25,angle_step=90,allow_mirror=False)自动配对视图、刚体配准、分层曲线重合和孔匹配，已知比例的图禁止自由缩放。返回最低要求 {"score":0..100或null,"matches":[{"ref":"视图id","cand":"视图id","matrix":[[a,b,tx],[c,d,ty]],"score":0..100,"circles":[{"ref":"h1","cand":"h2","center_error":0.2,"diameter_error":0.1}]}],"issues":[...],"metrics":{...}}。矩阵候选→参考，未对应id可以为null。请补充分数和分层证据。
- inkaxis.dimensions.compare_dimensions(reference,candidate,geometry,*,tolerance=0.25)使用上述视图匹配和矩阵，核对标注、规范、工程表达，返回 {"score":0..100或null,"metrics":{...},"issues":[...]}。score只算有可比证据的内容。缺证据要明确review。
- 统一issues元素为{"code":"英文稳定代码","severity":"error|warning|review","message":"中文反馈","ref_view":null,"cand_view":null,"ref_id":null,"cand_id":null,"expected":null,"actual":null}，除前三项外可选，保留具体图元、误差及建议便于批改。不得用NaN/Inf。
