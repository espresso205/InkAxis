"""Train only on the MNIST training split. Inputs are local, no network required."""

from pathlib import Path
import argparse
import numpy as np
import cv2
from inkaxis._digits import features, predict


def run(source, output):
    rng = np.random.default_rng(75)
    ds = np.load(source, allow_pickle=False)

    def augment(im):
        yy, xx = np.where(im > 50)
        tile = im[yy.min() : yy.max() + 1, xx.min() : xx.max() + 1]
        h = rng.integers(26, 58)
        w = max(
            7,
            round(
                h * min(rng.uniform(0.52, 1.1), tile.shape[1] / tile.shape[0]) * rng.uniform(0.85, 1.22)
            ),
        )
        img = cv2.resize(tile, (w, int(h)), interpolation=cv2.INTER_CUBIC)
        img = cv2.copyMakeBorder(img, 4, 4, 4, 4, cv2.BORDER_CONSTANT)
        rot = cv2.getRotationMatrix2D((w / 2 + 4, h / 2 + 4), rng.uniform(-6, 6), 1.0)
        img = cv2.warpAffine(img, rot, (img.shape[1], img.shape[0]))
        img = cv2.GaussianBlur(img, (3, 3), rng.uniform(0.1, 0.9))
        return (np.where(img > rng.integers(35, 110), img, 0) * rng.uniform(0.72, 0.97)).astype(np.uint8)

    x = np.stack([features(augment(im) if i else im) for i in range(4) for im in ds["x_train"]])
    y = np.eye(10, dtype="float32")[np.tile(ds["y_train"], 4)]
    params = [
        (rng.standard_normal((x.shape[1], 192)) * 0.07).astype("f"),
        np.zeros(192, "f"),
        (rng.standard_normal((192, 10)) * 0.1).astype("f"),
        np.zeros(10, "f"),
    ]
    W, b, V, c = params
    m = [np.zeros_like(p) for p in params]
    v = [np.zeros_like(p) for p in params]
    step = 0
    for epoch in range(25):
        lr = 0.003 if epoch < 18 else 0.0008
        indexes = rng.permutation(len(x))
        for i in range(0, len(x), 256):
            batch = indexes[i : i + 256]
            a = x[batch]
            h = np.maximum(a @ W + b, 0)
            logits = h @ V + c
            z = np.exp(logits - logits.max(axis=1, keepdims=True))
            err = (z / z.sum(axis=1, keepdims=True) - y[batch]) / len(batch)
            grad = (err @ V.T) * (h > 0)
            step += 1
            for j, g in enumerate([a.T @ grad, grad.sum(axis=0), h.T @ err, err.sum(axis=0)]):
                m[j] = 0.9 * m[j] + 0.1 * g
                v[j] = 0.999 * v[j] + 0.001 * g * g
                params[j] -= lr * m[j] / (1 - 0.9**step) / (np.sqrt(v[j] / (1 - 0.999**step)) + 1e-7)
    np.savez_compressed(output, **{k: p.astype("float16") for k, p in zip(("W", "b", "V", "c"), params)})
    p = predict(ds["x_test"], [a.astype("float16").astype("float32") for a in params])
    print("test correct", int((p.argmax(axis=1) == ds["y_test"]).sum()), len(p))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("mnist", type=Path)
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    cv2.setNumThreads(1)
    run(args.mnist, args.out)
