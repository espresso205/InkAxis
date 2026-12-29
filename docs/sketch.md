# 手绘图轮廓提取

`inkaxis.sketch.vectorize`从已经校正的图像提取轮廓、线段和整圆。输入只包括图像、可选的文字框和分区配置。几何拟合不读取参考答案、OCR数值或标注置信度。

## 从一张图开始

安装项目的`studio`依赖后，在Python中运行以下示例。示例要求工作图在校正后每10像素对应零件实长1mm。按实际标定结果填写该值。

```python
from inkaxis.recognition import open_photo, recognize
from inkaxis.sketch import vectorize

image, metadata = open_photo("homework.jpg")
words = recognize(image)
drawing = vectorize(image, texts=words, layout={"px_per_mm": 10})
view = drawing["views"][0]
print(view["pixel_box"], len(view["curves"]), len(view["circles"]))
print(drawing["warnings"])
```

如需自动关联尺寸并导出可编辑的DXF，使用`inkaxis.scan.scan("homework.jpg", "runs/homework")`。该流程会单独处理比例、标注和校正结果。单独调用`vectorize`只提供几何，保留`dimensions=[]`和`dimensions_readable=false`。

## 坐标和分区

- 输入`image`是OpenCV的三通道BGR、8位无符号整数数组。`texts`为文字记录列表，每条可含`text`、`confidence`和`box`。仅用文字框分离文字与线条。
- 全部像素框相对校正后图像的左上角，横向向右、纵向向下，格式为`[左, 上, 右, 下]`，右边和下边为开区间。框内应留出轮廓笔宽。默认把全图作为一个未知角色的视图。多视图需要指定不重叠的框。
- 视图局部坐标相对框左下角，横向向右、纵向向上。像素点`(u, v)`转成`((u - 左) / px_per_mm, (下 - v) / px_per_mm)`。输出的`pixel_points`、`pixel_center`、`pixel_radius`仍以校正图的像素表示，可直接用于叠图。完整扫描流程会再次将局部原点移到可见轮廓包络的左下角。
- 省略`px_per_mm`时按1保留像素坐标，`source.calibrated=false`，并附加比例提示。此时仅可作预览和后续标定。完成标定后才可与机械图上的毫米数比较。

例如一张包含主视图和俯视图的照片可以使用下面的分区。

```json
{
  "px_per_mm": 8,
  "projection": "first",
  "views": [
    {"id": "front", "role": "front", "pixel_box": [35, 30, 850, 370]},
    {"id": "top", "role": "top", "pixel_box": [35, 410, 850, 990]}
  ]
}
```

## 如何核对识别结果

1. 从局部亮度分离深色笔迹，估算笔宽。文字区域中连续穿过该区域的长直线会优先保留。
2. 在原始笔迹和去字笔迹中查找圆形边界，沿半径逐向寻找内外笔画的中点。至少86% 的采样方向要能定位到两侧边界。再按圆心和半径去重，同心不同径的圆保留。落在文字框内的疑似小圆被视为符号候选。
3. 提取单像素骨架，对闭合轮廓分段并拟合直线，取相邻边交点为共享角点。短距离重合的边只保留一次。未闭合的笔迹单独提取，保留带缺口的轮廓。规则间隔的三段以上共线短划可合并为虚线，穿过同一个圆并向两侧伸出的水平、竖直十字标记可归入中心线。
4. 结合外轮廓、文字框和圆边位置排除疑似尺寸线、引线及文字残片。`source.suppressed_paths`记录被筛除的开放路径数。大面积噪声或空白会产生提示。所有视图都无可用几何时，`geometry_readable=false`。

圆的`fit_error_px`为径向误差的第90百分位，直线对应垂向误差的第90百分位。合并虚线和十字标记使用像素容差。`confidence`综合采样覆盖或拟合偏差，仅供筛查。它无法保证识别完整，也没有经人工阅卷数据校准。

适用场景是浅色纸张、深色笔画、简单机械零件图。密集剖面、尺寸线紧贴轮廓、铅笔过浅、擦划重描、圆弧断裂、遮挡及OCR漏框均可能导致误读。检查图纸时先核对比例与视图，再比对整圆、外轮廓和标注引线，尤其注意尺寸文字识别正确与否。代码不会据参考图主动补孔或补线。

## 验证

运行`python -X utf8 -m unittest tests.test_sketch`。测试涵盖已知比例、多视图偏移、同心圆、交叉轴线、虚线、重复共享边、文字框碰到圆或外框、尺寸界线连到轮廓、开放边、椭圆和空白噪声。所有测试均自行生成图像。另以`tools/pen_sample.py`生成的平面图和透视图检查扫描及导出。受控样图仅用于验证程序行为，真实课堂作业还需独立评估。
