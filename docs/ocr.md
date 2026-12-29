# 工程图OCR选型与复测

## 工作台用法

拍照作业选择自动模式。原稿是机打图、带竖排尺寸或有大量公差代号时，选择工程图印刷件。工作台保留原始读数、文字框、校正角度、另一模型的候选读数和手动修订痕迹。放大预览中的编号即可核对。仅在确认矢量化覆盖完整后勾选漏画计分。

## 方案

|项目|许可证|处理方式|
|---|---|---|
|[eDOCr2](https://github.com/javvi51/eDOCr2)|MIT|本机转换v1.0.0尺寸模型，执行局部文字识别。没有加载整个上游工具链|
|[eDOCr2-pytorch](https://github.com/FutureworkLabCorp/eDOCr2-pytorch)|MIT|参考权重排列、反向时序和边缘采样，直接生成ONNX图|
|[RapidOCR](https://github.com/RapidAI/RapidOCR)与[PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR)|Apache-2.0|检测文字四边形，用PP-OCRv4识别中文及普通数字，旋转框方向校正后重读|
|[mech-drawing-reader](https://github.com/harmless0819-dev/mech-drawing-reader)|MIT|参考数量优先和标注语法，加入中文通孔与深度|
|[OCRX](https://github.com/aeewws/ocrx-engineering-drawings)|MIT|调研Windows集成方式，未引入其桌面工具|

详见[第三方声明](../inkaxis/THIRD_PARTY_NOTICES.md)。仓库只包含转换脚本与自训小模型。初次安装执行下面的命令。网络受限时可将官方[尺寸模型](https://github.com/javvi51/eDOCr2/releases/tag/v1.0.0)下载到本地，用第二种方式处理。无需反序列化模型中的可执行层。

```powershell
python tools/prepare_edocr.py
python tools/prepare_edocr.py --source recognizer_dimensions_2.keras
```

输入文件固定为recognizer_dimensions_2.keras。SHA256值为38cef806618da8b1d5c83c207fb5e4ee6964f7f14dc3f767a55bac96e9f54361。输出到用户目录下的.inkaxis/models/edocr2-dim-v1.onnx，允许通过INKAXIS_EDOCR指定其他位置。推理仅使用CPU和ONNXRuntime，未安装专用模型时采用基础识别。每张图片最多对前200个候选框执行专用识别，低置信度标为核对项。

## 核验结果

|输入|比较方式|实测|
|---|---|---|
|6张印刷标注表，共72项|Arial、Times、Consolas三种字体各有横排和竖排，每页12项。按所在格逐字比对，统一直径符号和乘号|RapidOCR关闭方向分类23项正确，开启方向分类40项正确。组合流程68项正确|
|6份真实NX图包的96个水平和垂直尺寸框|先按NX记录定位和旋正，再分别识别，与原生毫米数值核对|通用识别88项正确，单独运行专用模型81项正确。单模型会把8识别成B|
|三孔板80张合成照片|40组手写数字，每组一张正确图和一张错图。使用相同图形模板。按5组完整读数、扣分代码集合和无需复核三个条件核对|70张全部读数正确，68张同时通过三项检查。原稿出现手写2被判成7的误扣分，保留校正入口|

印刷标注表参与了调试，适合回归测试。真实NX样件的文字框已知，无法据此估计整页文字检测率。手写样件采用MNIST测试分区的独立数字、随机笔画、透视畸变和成像噪声。真实学生整页作业尚未测量。单个手写数字模型在MNIST测试集读对9927/10000个数字，与整页准确率分开统计。

```powershell
python tools/bench_symbols.py runs/print-test
python tools/bench_print.py E:/InkAxisRuns runs/nx-dim-ocr.json
python tools/check_pen.py runs/holdout runs/mnist.npz --start 2001 --count 40
python tools/train_digits.py runs/mnist.npz runs/retrained.npz
```

复测需要Windows对应字体、已校验的真实图包或[MNIST原始数据](https://storage.googleapis.com/tensorflow/tf-keras-datasets/mnist.npz)。测量脚本从real-*目录读取NX图包。自训使用训练分区的60000张数字，增加旋转、宽高变化、模糊和二值化扰动。保留原始模型，复训可另外指定输出位置。

## 识别和评分的边界

解析器支持孔数、Ø、R、深度、贯通、螺纹、角度、粗糙度、配合代号、对称公差和上下偏差。能够定位到几何的直径、半径和外形尺寸会写成DXF的DIMENSION。暂时无法定位的合法标记保留为TEXT。螺纹、配合、公差、粗糙度和形位公差框尚未完成全套工程验算，不据此判制造合格。未标定时DXF无长度单位，明确输入外轮廓宽度后重新生成毫米图纸。
