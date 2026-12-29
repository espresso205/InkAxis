"""Build a local ONNX file from the pinned eDOCr2 dimension model.

See THIRD_PARTY_NOTICES.md. Reads only fixed numeric tensors from Keras/HDF5.
No Lambda deserialization or third-party code execution is required.
"""

import argparse
import hashlib
import io
import os
from pathlib import Path
import urllib.request
import zipfile

import h5py
import numpy as np
import onnx
from onnx import TensorProto, helper as op, numpy_helper

from inkaxis.engineering_ocr import ALPHABET, MODEL_SHA, model_path


def download():
    url = "https://github.com/javvi51/eDOCr2/releases/download/v1.0.0/recognizer_dimensions_2.keras"
    request = urllib.request.Request(url, headers={"User-Agent": "InkAxis-Model-Setup/0.2"})
    with urllib.request.urlopen(request, timeout=120) as stream:
        return stream.read(70501939)


def convert(raw):
    if hashlib.sha256(raw).hexdigest() != MODEL_SHA:
        raise ValueError("模型摘要不匹配。请使用eDOCr2的v1.0.0尺寸模型。")
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        hdf5 = archive.read("model.weights.h5")
    tensors = {}

    def collect(name, item):
        if isinstance(item, h5py.Dataset):
            tensors[name] = np.array(item)

    with h5py.File(io.BytesIO(hdf5), "r") as f:
        f["layers"].visititems(collect)
    nodes = []
    values = []

    def const(x):
        name = f"param{len(values)}"
        values.append(numpy_helper.from_array(np.asarray(x), name=name))
        return name

    def call(kind, *args, **options):
        name = f"{kind}{len(nodes)}"
        nodes.append(op.make_node(kind, list(args), [name], **options))
        return name

    def weight(layer, i):
        return tensors[layer + "/vars/" + str(i)]

    def key(layer, i):
        return layer + (f"_{i}" if i else "")

    def conv(x, layer):
        return call(
            "Relu",
            call(
                "Conv",
                x,
                const(weight(layer, 0).transpose(3, 2, 0, 1)),
                const(weight(layer, 1)),
                auto_pad="SAME_UPPER",
            ),
        )

    def dense(x, layer):
        return call("Add", call("MatMul", x, const(weight(layer, 0))), const(weight(layer, 1)))

    def reshape(x, *dims):
        return call("Reshape", x, const(np.array(dims, dtype=np.int64)))

    def nhwc(x):
        return call("Transpose", x, perm=[0, 2, 3, 1])

    x = "line"
    for i in range(7):
        x = conv(x, key("conv2d", i))
        if i in (2, 4, 6):
            x = call(
                "BatchNormalization",
                x,
                *[const(weight(key("batch_normalization", i // 2 - 1), j)) for j in range(4)],
                epsilon=0.001,
            )
            if i < 6:
                x = call("MaxPool", x, kernel_shape=[2, 2], strides=[2, 2])
    local = "functional/layers/"
    y = conv(conv(x, local + "conv2d"), local + "conv2d_1")
    y = call("Relu", dense(reshape(nhwc(y), 1, -1), local + "dense"))
    theta = reshape(dense(y, local + "dense_1"), 1, 2, 3)
    # eDOCr2 / keras-ocr use the full width and height before clipping the
    # bilinear sampler. Mask collapsed intervals to reproduce their zero border.
    gy, gx = np.mgrid[-1:1:50j, -1:1:7j]
    plane = np.stack([gx, gy, np.ones_like(gx)]).reshape(3, -1).astype("f")
    grid = call("Transpose", call("MatMul", theta, const(plane)), perm=[0, 2, 1])
    one = const(np.float32(1))
    coords = call("Mul", call("Add", grid, one), const(np.array([3.5, 25], dtype="f")))
    extent = const(np.array([6, 49], dtype="f"))
    bounds = call(
        "And", call("GreaterOrEqual", coords, const(np.float32(0))), call("Less", coords, extent)
    )
    mask = call("ReduceMin", call("Cast", bounds, to=TensorProto.FLOAT), axes=[2], keepdims=1)
    normalized = call("Sub", call("Div", call("Add", coords, coords), extent), one)
    sampled = call("GridSample", x, reshape(normalized, 1, 50, 7, 2), mode="bilinear", align_corners=1)
    x = call("Mul", nhwc(sampled), reshape(mask, 1, 50, 7, 1))
    x = call("Relu", dense(reshape(x, 50, 1, 3584), "dense"))

    def recurrent(x, i):
        layer = key("lstm", i) + "/cell"

        # Keras gates i,f,c,o -> ONNX i,o,f,c.
        def gates(a):
            return const(np.stack([np.concatenate([np.split(a, 4)[j] for j in (0, 3, 1, 2)])]))

        if i % 2:
            x = call("Gather", x, const(np.arange(49, -1, -1, dtype="int64")), axis=0)
        W, R = (gates(weight(layer, j).T) for j in (0, 1))
        b = weight(layer, 2)
        bias = const(
            np.r_[np.concatenate([np.split(b, 4)[j] for j in (0, 3, 1, 2)]), np.zeros_like(b)][None]
        )
        return reshape(call("LSTM", x, W, R, bias, hidden_size=128), 50, 1, 128)

    x = call("Add", recurrent(x, 0), recurrent(x, 1))
    x = call("Concat", recurrent(x, 2), recurrent(x, 3), axis=2)
    x = call("Gather", reshape(x, 50, 256), const(np.arange(2, 50, dtype="int64")), axis=0)
    result = call("Softmax", dense(x, "dense_1"), axis=1)
    graph = op.make_graph(
        nodes,
        "InkAxis/eDOCr2-v1.0.0",
        [op.make_tensor_value_info("line", TensorProto.FLOAT, [1, 1, 200, 31])],
        [op.make_tensor_value_info(result, TensorProto.FLOAT, [48, len(ALPHABET) + 1])],
        values,
    )
    model = op.make_model(graph, opset_imports=[op.make_opsetid("", 17)], ir_version=9)
    op.set_model_props(
        model,
        {
            "source": "https://github.com/javvi51/eDOCr2/releases/tag/v1.0.0",
            "sha256": MODEL_SHA,
            "alphabet": ALPHABET,
        },
    )
    onnx.checker.check_model(model)
    return model.SerializeToString()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--source",
        type=Path,
        help="Local recognizer_dimensions_2.keras. Otherwise fetch the official release.",
    )
    parser.add_argument("--out", type=Path, default=model_path())
    args = parser.parse_args()
    data = convert(args.source.read_bytes() if args.source else download())
    import onnxruntime as ort

    runtime = ort.InferenceSession(data, providers=["CPUExecutionProvider"])
    prediction = runtime.run(None, {"line": np.zeros((1, 1, 200, 31), dtype=np.float32)})[0]
    if not np.isfinite(prediction).all():
        raise ValueError("Invalid model output")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    temp = args.out.with_suffix(".onnx.tmp")
    temp.write_bytes(data)
    os.replace(temp, args.out)
    print(args.out, len(data), hashlib.sha256(data).hexdigest())
