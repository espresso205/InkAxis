# 电脑端和移动端接入

## 工作站

安装步骤见[首页](../README.md)。原生NX依赖见[工作站配置](nx75.md)。批改工作台仅绑定127.0.0.1，访问[工作台](http://127.0.0.1:8732)。浏览器不会把照片发送到外部OCR服务。原始照片、答案、文字位置、评分和每次修订保存在用户目录.inkaxis/jobs中，命令行可通过--root更改。报告嵌有原图，分享前请核对隐私。

```powershell
python -m inkaxis scan examples/hand-fault.jpg --answer examples/hand-answer.dxf -o runs/scan
python -m inkaxis scan sheet.png --ocr-mode print --width-mm 100 -o runs/print
python -m inkaxis convert input.step runs/sheet --engine auto
python -m inkaxis bind runs/sheet -o runs/witness
python -m inkaxis verify runs/sheet --source input.step
```

默认先用NX7.5。无原生环境或原生转换失败时，独立OCCT投影路径生成第一角三视图和检查清单。指定--engine nx75只接受原生结果。指定--engine occt直接投影。图包通过manifest.json区分路径，核验同时检查文件摘要、外部STEP及重算的约束。通用投影校验不等于NX重开检查。实际工艺、设计基准、材料、精度等级和加工公差须有题目或设计数据支持。

绑定表constraints.json提供标注到面、孔或投影图元以及反向查询。NX标注保留原生关联证据，独立投影记录二维图元和DXF句柄。手绘图保留原始标记编号和实测值。它们是可追溯的测量关系，不会在NX中重建参数化设计历史。

## 与3dto2dpipeline共用一套NX流程

```powershell
python tools/connect_pipeline.py E:/3dto2dpipeline
python tools/compare_workers.py E:/3dto2dpipeline E:/InkAxisRuns/plate.step E:/InkAxisRuns
```

连接工具核对R10配方并在原工程添加分派入口。启用后原工程的NX批量任务直接使用InkAxis工作进程。原本的其他引擎和旧图包保持可用。在原工程可执行下列命令。

```powershell
python pipeline.py inkaxis doctor
python pipeline.py inkaxis convert input.step work/drawing
python pipeline.py inkaxis bind work/drawing -o work/bindings
python pipeline.py inkaxis serve
```

配置保存在原工程.pipeline/inkaxis.json。移走这个配置即可让旧批量流程恢复原工作进程。compare_workers逐项检查输入、R10、审图结果、重开视图、尺寸、约束表和PNG图面。剖面填充的NX会话编号会变化，单独记录原值并比较对象数。验证板和反面沉孔件都通过两入口核对。24个有效STEP均产生3视图，285项尺寸通过回读和投影关联。9个图包存在待核项目，集中在密集定位、引注空间和拟合圆。

## 评分与手机接口

照片可直接输入JPG、PNG、WebP、TIFF或单页扫描PDF。DXF默认单视图模型比例1比1，复杂图纸通过[分区文件](io2d.md)说明。扫描图多视图需指定互不重叠的pixel_box，坐标原点为校正图像左上角。图形配准禁止自由缩放，拍照默认几何允许偏差0.75mm，尺寸0.45mm。CAD默认分别为0.25mm和0.05mm。由两个总尺寸标定时，这两个尺寸不构成独立实测。上课建议提供独立标尺。

接口使用同源POST /api/process，multipart/form-data，带请求头X-InkAxis值1。单文件上限80MB，单工作站同时处理一个任务。mode为scan、cad或step。source上传原图或模型，answer上传DXF、结构化JSON或矢量PDF。options、reference_layout、edits分别为作业配置、答案分区、修正读数的JSON字符串。下面是三个字段的示例。

```json
{
  "options":{"ocr_mode":"auto","width_mm":100},
  "reference_layout":{"scale":1,"views":[{"id":"main","role":"front"}]},
  "edits":{"T003":"Ø20"}
}
```

返回job、files、grade、score以及可用的words和bindings。grade.deductions中的issue_indices指向原始证据，可以用ref_id和cand_id高亮。grade.status为review时分数只覆盖已核实项目。无法标定时分数为空。grade为新版自动评分，旧版rubric.final保留空值用于兼容。GET /api/health可查询专用模型是否已安装。

在电脑Chrome已检查多种屏宽和拍照文件提交流程。移动端可用浏览器或WebView访问同源界面，系统拍照控件请求后置摄像头。校园部署需在工作站前配置带登录认证的HTTPS反向代理，代理重写上游Host为127.0.0.1，按用户隔离任务并限制上传。服务原型未内置多用户登录与清理策略，保持本地监听。专用模型为ONNX，移植到Android本地推理仍需验证GridSample和LSTM等算子、延迟与内存。NX继续运行在授权Windows工作站。
