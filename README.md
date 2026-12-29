# InkAxis｜墨衡工坊

“拆开学”的工程图生成和作业复核模块。给定STEP可在有授权的工作站上生成NX7.5原生图纸。教师可用独立二维答案对照DXF、矢量PDF、结构化作业或单页NX图包。报告离线运行，支持逐孔叠图、错线定位、尺寸核对和导出评语。

## 0.2工作台与自动批改

用Python3.12在仓库根目录安装。新环境首次需要下载依赖。已有本地模型的工作站可以直接运行最后一行。

```powershell
uv venv --python 3.12 .venv
uv pip install --python .venv/Scripts/python.exe -e ".[studio,model,projection,nx]"
.\.venv\Scripts\python.exe -X utf8 tools/prepare_edocr.py
.\.venv\Scripts\python.exe -X utf8 -m inkaxis serve --port 8732
```

打开[本机工作台](http://127.0.0.1:8732)，选择examples/hand-fault.jpg和examples/hand-answer.dxf，可复验三孔板的87.78分。点开原图标记T003查看Ø22与实测Ø20的差别。选择examples/hand-correct.jpg得到100分。两张图是含真实手写数字的合成照片。评分按可观测项目重分配权重，核对原稿后可重新计算。

- [部署、接口与双入口核验](docs/studio.md)列出如何连接原仓库和运行批改。
- [OCR方案与实测](docs/ocr.md)说明模型准备、适用范围、训练数据和复测方法。[第三方许可](inkaxis/THIRD_PARTY_NOTICES.md)随安装包保留。
- [通用出图](docs/orthographic.md)、[手绘矢量化](docs/sketch.md)和[评分细则](docs/grading.md)说明对应算法。

## 先验收一个错孔

用Python3.12进入仓库，以下命令适用于Windows与PowerShell。只评图无需安装NX。

```powershell
uv venv --python 3.12 .venv
uv pip install --python .venv/Scripts/python.exe -e .
.\.venv\Scripts\python.exe -X utf8 -m inkaxis batch examples/class.json -o runs/class
Start-Process -FilePath (Resolve-Path 'runs/class/index.html').Path
```

第7题来自改错板的真实NX7.5矢量结果和原生尺寸摘录。打开叠图，右上角Ø8孔移位约2mm并改为Ø9，板中另有一个Ø6孔缺失。第6题是同一独立答案对应的正确模型。两次NX均通过各自出图的机械检查。

|案例|检验内容|预期结果|
|---|---|---|
|01|三视图沉孔作业|查出错线、漏线、投影错位、错深、漏标、重复和闭链7处差异|
|02|带DIMENSION的DXF|几何一致，发现总长100写成98、4孔写成3孔及漏标24|
|03|视图换序、平移与90°旋转|配准后几何、标注均一致|
|04|镜像件|提示镜像，关联不可靠时留待教师复核|
|05|只有几何的作业|尺寸分为空|
|06|正确六孔板|6个圆、13项标注匹配。圆面平均交并比约99.94%|
|07|错误六孔板|4个圆满足位置和直径阈值，圆匹配F1为72.73%，圆面平均交并比约75.50%|

## 对照自己的图纸

```powershell
python -m inkaxis evaluate examples/answer.dxf examples/labels.dxf --ref-layout examples/drawing.json --cand-layout examples/drawing.json -o runs/labels
python -m inkaxis evaluate examples/bracket.json examples/homework.json --tolerance 0.25 --dim-tolerance 0.05 --angle-step 90 -o runs/lesson
```

上面及后文的python指已安装项目的解释器。第一个参数为答案，第二个为待评图。分区文件指定纸面比例、单位和视图框。已有真实图包可直接传目录。输出review.html和report.json，批量任务另有index.html和summary.json。结果含输入摘要、候选到答案的矩阵、每个圆的误差和交并比、各层覆盖率、尺寸证据和建议复核项。输出目录仅用于报告，重新运行会更新同名文件。

状态consistent表示可比项目一致，differences表示发现差异，review表示待复核，unscorable表示图形证据不足。批处理另将输入失败记为rejected。后两类保留在分母中并返回退出码2。命令成功表示报告已生成，具体结论看报告。

## 生成新图

按[工作站配置](docs/nx75.md)准备已授权的NX7.5和外部运行目录。在配置好的工作站执行以下命令。

```powershell
python -m inkaxis doctor
python tools/make_plate.py C:/InkAxisRuns/lesson
python -m inkaxis convert C:/InkAxisRuns/lesson/plate.step runs/plate --title IA-PLATE
python -m inkaxis verify runs/plate --source C:/InkAxisRuns/lesson/plate.step
python -m inkaxis evaluate examples/answer.dxf runs/plate --ref-layout examples/drawing.json --cand-layout examples/good.json -o runs/plate-report
```

再次生成需要新输出目录。错误模型用plate-error.step并将分区换为bad.json。因为出图器给不同板选择不同主视方向，题目指定比对两图的XY安装面。厚度和剖面留在原图复核。

## 模块与部署

|路径|责任|
|---|---|
|[nx75](inkaxis/nx75)|独立工作进程、原生调用、证据重算和文件完整性|
|[io2d](docs/io2d.md)|读取矢量图及原生尺寸，按毫米和视图分区归一|
|[geometry](docs/geometry.md)|刚体配准、最优一对一分配、分层曲线和整圆重合|
|[dimensions](docs/dimensions.md)|按对象和测量端点比较孔组、符号、数值与尺寸链|
|[evaluation](inkaxis/evaluation.py)|按证据和教学权重汇总，保留未能自动判断的分值|
|[report](inkaxis/review.html)|离线HTML和教师评语导出|
|[数据约定](docs/contract.md)与[验收方法](docs/validation.md)|移动端和教师端接入、指标与局限|

移动端可离线阅读HTML或解析JSON。原生出图留在Windows工作站，几何和标注评测可独立运行。电脑端支持纸面拍照、OCR与DXF回读，手机浏览器可复用接口。Android原生应用和课程系统对接待开发。教师确认前不自动发布成绩，不作加工放行。

## 测试

```powershell
python -m unittest discover -q
```

本地已有R10归档时设置环境变量INKAXIS_R10指向nx75-r10.zip，再运行同一命令。外部模型、NX许可、商业工具包、登记表和第三方图包均不入库。生成的报告可能含作业原图信息，分发前需核对范围。
