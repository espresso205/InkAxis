# OCR组件、模型与许可

本工程在原有NX出图和评图流程中增加了分区识别、投影约束、结构化尺寸、候选读数融合以及文字校正。以下项目提供模型、算法或移植参考。保留各自的许可和版权声明。

- [eDOCr2](https://github.com/javvi51/eDOCr2/tree/f6f96517a531021ac946f6fc45063bdb77440085)的尺寸识别器来自[v1.0.0官方发布](https://github.com/javvi51/eDOCr2/releases/tag/v1.0.0)。本地转换脚本只读取数值张量，未在代码仓库中分发官方权重。参考了文字方向归一与局部线条清理方法。相关论文见[SSRN5045921](https://doi.org/10.2139/ssrn.5045921)。
- [eDOCr2-pytorch](https://github.com/FutureworkLabCorp/eDOCr2-pytorch/tree/cdf369e25229495e8819dad1094c810755764e2d)提供张量对应关系、特殊边界采样与反序LSTM的移植参考。InkAxis将其适配成ONNX计算图，输入输出保持原字表顺序。
- [keras-ocr](https://github.com/faustomorales/keras-ocr)是该识别网络的原始架构来源。
- [mech-drawing-reader](https://github.com/harmless0819-dev/mech-drawing-reader/tree/6e359d3b9f60b03b6ec18b5f201c1424290ef1d1)的尺寸语法用于参考数量优先、符号规范化和公差带解析，InkAxis另行实现中文深度、通孔和双向偏差字段。
- [RapidOCR](https://github.com/RapidAI/RapidOCR)和[PaddleOCR](https://github.com/PaddlePaddle/PaddleOCR)采用Apache-2.0。通过依赖包rapidocr-onnxruntime加载PP-OCRv4。由部署方保留依赖包中附带的许可文件。
- 手写数字头使用[MNIST](https://storage.googleapis.com/tensorflow/tf-keras-datasets/mnist.npz)训练分区，感谢Yann LeCun、Corinna Cortes和Christopher J.C.Burges。测试图片使用测试分区数字与程序生成的扰动线条，没有包含学生作业。模型只负责孤立数字分类。
- 原生NX工具和授权随工作站单独配置。工程中使用的PyMuPDF由其自身的AGPL或商业许可约束，对外分发或提供网络服务前应确认相应授权。

## eDOCr2

```text
MIT License

Copyright (c) 2024 javvi51

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## eDOCr2-pytorch

```text
MIT License

Copyright (c) 2024 javvi51
Copyright (c) 2026 the eDOCr2-pytorch contributors

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```

## keras-ocr

```text
Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in
all copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN
THE SOFTWARE.
```

## mech-drawing-reader

```text
MIT License

Copyright (c) 2026 harmless0819-dev

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
```
