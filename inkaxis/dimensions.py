"""Compare dimension obligations using explicit, registered drawing evidence."""

from __future__ import annotations

from collections import Counter

from ._dimensions_data import (
    IDENTITY,
    KINDS,
    NAMES,
    is_rigid,
    measure_circles,
    normalize,
    number,
)
from ._dimensions_match import (
    assign,
    chain_value,
    chains,
    combine_depths,
    distance,
    merge_split,
)


def _ratio(a, b):
    return round(a / b, 6) if b else None


def _location(r, c):
    evidence = {}
    for prefix, d in (("ref", r), ("cand", c)):
        if not d:
            continue
        evidence[prefix + "_id"] = d.id
        if d.targets:
            evidence[prefix + "_targets"] = list(d.targets)
        if d.members:
            evidence[prefix + "_ids"] = d.members
        if d.anchor:
            evidence[prefix + "_anchor"] = list(d.anchor)
        if d.points:
            evidence[prefix + "_points"] = list(map(list, d.points))
        if d.text:
            evidence[prefix + "_text"] = d.text
        if d.raw.get("picture_text"):
            evidence[prefix + "_picture_text"] = d.raw["picture_text"]
    return evidence


class _Report:
    def __init__(self, tol):
        self.tol = tol
        self.issues = []
        self.matches = []
        self.view = {}
        self.stats = Counter(
            dict.fromkeys(
                (
                    "reference_count",
                    "candidate_count",
                    "matched_count",
                    "comparable",
                    "correct",
                    "pending",
                    "missing",
                    "duplicates",
                    "closed_chains",
                    "equivalent_chains",
                    "numeric_checked",
                    "numeric_correct",
                    "measurement_checked",
                    "measurement_errors",
                    "syntax_checked",
                    "syntax_errors",
                ),
                0,
            )
        )

    def issue(self, code, message, r=None, c=None, severity="error", **details):
        self.issues.append(
            dict(
                code=code, message=message, severity=severity, **self.view, **_location(r, c), **details
            )
        )

    def review(self, reason, r=None, c=None, count=1, **details):
        self.stats["pending"] += count
        self.issue("dimension_review", reason, r, c, "review", **details)

    def compare_pair(self, reference, candidate):
        r, c = reference, candidate
        self.stats["matched_count"] += 1
        entry = {**self.view, **_location(r, c), "kind": r.kind, "fields": []}
        self.matches.append(entry)
        for key, expected in r.fields.items():
            r, c = reference.sources.get(key, reference), candidate.sources.get(key, candidate)
            actual = candidate.fields.get(key)
            if key == "quantity" and expected == actual == 1 and "quantity" not in candidate.uncertain:
                continue
            field = {"field": key, "expected": expected, "actual": actual}
            if key in reference.sources or key in candidate.sources:
                field["source_ids"] = [r.id, c.id]
            entry["fields"].append(field)
            if key in reference.uncertain or key in candidate.uncertain:
                self.review("该字段尚未确认，请核对原标注。", r, c, **field)
                field["status"] = "review"
                continue
            label = NAMES[r.kind if key == "value" else key]
            self.stats["comparable"] += 1
            field["status"] = "error"
            if actual is None:
                self.stats["missing"] += 1
                self.issue("missing_obligation", f"引注缺少{label}，请核对参考图后补全。", r, c, **field)
                continue
            if key in {"quantity", "through", "side", "bottom"}:
                if expected != actual:
                    code = (
                        "dimension_quantity_mismatch"
                        if key == "quantity"
                        else "dimension_callout_mismatch"
                    )
                    self.issue(code, f"{label}与参考引注不符，请核对孔组及开口方向。", r, c, **field)
                    continue
            else:
                self.stats["numeric_checked"] += 1
                delta = abs(expected - actual)
                field["error"] = delta
                if (key == "value" or key in candidate.sources) and c.measured is not None:
                    self.stats["measurement_checked"] += 1
                    field["measured"] = c.measured
                    if c.measured_target is not None:
                        field["measured_target"] = c.measured_target
                    field["measurement_error"] = abs(c.measured - actual)
                    if field["measurement_error"] > self.tol + 1e-8:
                        self.stats["measurement_errors"] += 1
                        self.issue(
                            "dimension_measurement_mismatch",
                            f"{label}注值 {actual:g} 与实测 {c.measured:g} 不符，请复查尺寸关联、比例和文字替换。",
                            r,
                            c,
                            **field,
                        )
                        continue
                if delta > self.tol + 1e-8:
                    self.issue(
                        "dimension_value_mismatch",
                        f"{label}应为 {expected:g}，读到 {actual:g}，请核对被测部位。",
                        r,
                        c,
                        **field,
                    )
                    continue
                self.stats["numeric_correct"] += 1
            field["status"] = "ok"
            self.stats["correct"] += 1
        r, c = reference, candidate
        if c.text and "<>" not in c.text and "value" not in c.uncertain:
            self.stats["syntax_checked"] += 1
            if c.syntax:
                self.stats["syntax_errors"] += 1
                for code, msg in c.syntax:
                    self.issue(code, msg, r, c, "warning")

    def missing(self, r, c=None):
        # A whole missing or misdirected leader has a single root cause.
        self.stats["comparable"] += 1
        self.stats["missing"] += 1
        if c:
            self.issue("dimension_target_mismatch", "该引线指向另一对象，请核对孔位和引线端点。", r, c)
        else:
            self.issue(
                "missing_obligation",
                f"未找到对应的{NAMES[r.kind]}标注，请核对图中的被测部位。",
                r,
                field=r.kind,
                expected=r.fields["value"],
            )

    def report(self):
        m = self.stats
        if not m["comparable"] and not m["pending"]:
            self.review("未找到可比的尺寸要求，请确认本题是否考查尺寸。")
        m["obligation_coverage"] = _ratio(m["correct"], m["comparable"])
        m["numeric_accuracy"] = _ratio(m["numeric_correct"], m["numeric_checked"])
        m["syntax_rate"] = _ratio(m["syntax_checked"] - m["syntax_errors"], m["syntax_checked"])
        # Redundant constraints and notation blemishes never remove more than one item each.
        denom = m["comparable"] + m["duplicates"] + m["closed_chains"] + 0.25 * m["syntax_errors"]
        score = round(100 * m["correct"] / denom, 2) if m["comparable"] else None
        return {"score": score, "metrics": dict(m), "issues": self.issues, "matches": self.matches}


def _compare_view(report, reference, candidate, matched, equivalent, orphan):
    tol = report.tol
    mapping = {
        p["cand"]: p["ref"]
        for p in matched.get("circles", [])
        if p.get("ref") is not None and p.get("cand") is not None
    }
    inverse = {v: k for k, v in mapping.items()}
    valid_pairs = sum(
        p.get("ref") is not None and p.get("cand") is not None for p in matched.get("circles", [])
    )
    if len(mapping) != valid_pairs or len(inverse) != valid_pairs:
        report.review("孔的对应关系不是一对一，请确认配准结果。")
        return
    refs = normalize(reference, {v: v for v in inverse}, IDENTITY, tol, reference=True)
    cands = normalize(candidate, mapping, matched["matrix"], tol)
    circles = {c["id"]: c for c in candidate.get("circles", [])}
    report.stats.update(reference_count=len(refs), candidate_count=len(cands))
    for i, r in enumerate(refs):
        for other in refs[i + 1 :]:
            if distance(r, other) <= 1e-8 and r.keys == other.keys:
                r.invalid = other.invalid = "同一对象对应多项参考尺寸，请核对目标或基准。"
    unknown = [d for d in cands if d.deferred]
    for r in refs:
        if r.deferred or "value" in r.uncertain:
            report.review(r.invalid or "参考尺寸的对象或读数不明确，请先核对参考图。", r)
    refs = [d for d in refs if not d.deferred and "value" not in d.uncertain]
    cands = [d for d in cands if not d.deferred]
    # Distinct controls sharing one object count once. Conflicting readings need review.
    unique = []
    for c in sorted(cands, key=lambda d: -len(d.keys)):
        first = next(
            (
                d
                for d in unique
                if distance(d, c) <= 1e-8
                and (
                    d.keys == c.keys
                    or (c.keys and c.keys < d.keys and d.fields["quantity"] == len(d.keys))
                )
            ),
            None,
        )
        if first is None:
            unique.append(c)
        elif (
            (
                first.fields == c.fields
                or (
                    first.keys != c.keys
                    and first.fields == dict(c.fields, quantity=first.fields["quantity"])
                )
            )
            and not first.uncertain
            and not c.uncertain
        ):
            report.stats["duplicates"] += 1
            report.issue(
                "duplicate_dimension",
                "同一对象重复标注，请保留一处清晰的控制尺寸。",
                c=c,
                original_id=first.id,
            )
        else:
            first.uncertain.add("*")
            report.review(
                "同一对象出现相互矛盾的尺寸，请核对控制关系。", c=c, original_id=first.id, count=0
            )
    cands = combine_depths(merge_split(refs, unique))
    refs = combine_depths(merge_split(cands, refs))
    pairs, missing, extra = assign(refs, cands, tol)
    for c in unknown:
        affects_ref = any(r.kind == c.kind for r in missing)
        report.review(
            c.invalid or "被测对象或读数未确认，请核对候选图。", c=c, count=0 if affects_ref else 1
        )
    for r, c in pairs:
        if c.deferred:
            report.review("候选图有多个可能的尺寸，请核对。", r, c)
        else:
            if len(r.keys) > 1 and len(r.keys) == c.fields["quantity"] and c.keys <= r.keys:
                measure_circles(c, circles, [inverse[t] for t in r.targets])
            if (
                "depth" in r.fields
                and "depth" not in c.fields
                and any(d.kind == "depth" and (not d.keys or d.keys == c.keys) for d in unknown)
            ):
                c.uncertain.add("depth")
            report.compare_pair(r, c)
    graph, closed = chains([c for _, c in pairs] + extra, tol)
    for c in cands:
        if c.id in closed:
            report.stats["closed_chains"] += 1
            report.issue(
                "closed_dimension_chain",
                "同一轴向的控制尺寸形成闭环，请核对基准并释放冗余约束。",
                c=c,
                axis=c.axis,
                chain_ids=closed[c.id],
            )
    used = set(closed)
    for r in missing:
        if equivalent and r.span and (path := graph.path(r)):
            used.update(c.id for c in path)
            total = chain_value(r, path)
            if abs(total - r.fields["value"]) > tol + 1e-8:
                report.stats.update(comparable=1, numeric_checked=1)
                report.issue(
                    "dimension_value_mismatch",
                    "分段注值合计超出总长容差，请复核各段的数值和基准。",
                    r,
                    field="value",
                    chain_ids=[c.id for c in path],
                    expected=r.fields["value"],
                    actual=total,
                )
                continue
            report.stats.update(equivalent_chains=1, comparable=1, correct=1, matched_count=1)
            report.matches.append(
                {
                    **report.view,
                    **_location(r, None),
                    "kind": "linear",
                    "chain_ids": [c.id for c in path],
                }
            )
            continue
        if orphan or any(d.kind == r.kind for d in unknown):
            report.review("存在无法定位的候选标注，请人工确认是否漏标。", r)
            continue
        wrong_kind = [
            c
            for c in extra
            if c.id not in used
            and r.keys
            and c.keys == r.keys
            and {r.kind, c.kind} == {"diameter", "radius"}
            and not c.deferred
        ]
        if len(wrong_kind) == 1:
            c = wrong_kind[0]
            report.stats.update(comparable=1, missing=1)
            report.issue(
                "dimension_kind_mismatch",
                f"参考图要求标{NAMES[r.kind]}，此处标为{NAMES[c.kind]}。",
                r,
                c,
                expected=r.kind,
                actual=c.kind,
            )
            used.add(c.id)
            continue
        options = [c for c in extra if c.id not in used and c.kind == r.kind and not c.deferred]
        if len(options) == 1 and sum(a.kind == r.kind for a in missing) == 1:
            c = options[0]
            used.add(c.id)
            if (
                equivalent
                and c.span
                and not c.uncertain
                and c.measured is not None
                and abs(c.fields["value"] - c.measured) > tol + 1e-8
            ):
                report.compare_pair(r, c)
            elif r.keys and c.keys:
                report.missing(r, c)
            else:
                report.review("尺寸的测量端点不同，请核对基准及允许的等效尺寸链。", r, c)
        else:
            report.missing(r)
    for c in extra:
        if c.id not in used:
            report.review("新增尺寸没有可比的参考项，请核对是否为允许的其他表示。", c=c)


def compare_dimensions(reference, candidate, geometry, *, tolerance=0.25):
    """Return dimension evidence and a provisional score on comparable controls only."""
    tol = number(tolerance)
    if tol is None or tol < 0:
        raise ValueError("尺寸容差应为有限非负数")
    report = _Report(tol)
    orphan = False
    for drawing in (reference, candidate):
        if drawing.get("dimensions_readable") is False or drawing.get("units", "mm") != "mm":
            report.review("尺寸文字、关联或单位不可核实，请提供可读的毫米制标注。")
            return report.report()
        if drawing.get("dimensions") or drawing.get("unassigned_dimensions"):
            report.review("存在未归属视图的标注，请先确认引线和视图。")
            orphan = True
    cviews = {v["id"]: v for v in candidate.get("views", [])}
    matches = {m["ref"]: m for m in geometry.get("matches", []) if m.get("ref") is not None}
    weak = {
        i.get("ref_view") for i in geometry.get("issues", []) if i.get("code") == "alignment_uncertain"
    }
    for ref in reference.get("views", []):
        m = matches.get(ref["id"], {})
        cand = cviews.get(m.get("cand"))
        report.view = {"ref_view": ref["id"], "cand_view": m.get("cand")}
        if cand is None or not is_rigid(m.get("matrix")) or m.get("ambiguous") or ref["id"] in weak:
            if ref.get("dimensions"):
                report.review(
                    "视图未可靠配准，关联尺寸待核对，避免与漏视图重复扣分。",
                    count=len(ref["dimensions"]),
                )
            continue
        if any(
            not isinstance(v.get("dimensions"), list) or v.get("dimensions_readable") is False
            for v in (ref, cand)
        ):
            report.review("视图缺少可读的尺寸记录，请核对原始图纸。")
            continue
        unsupported = any(d.get("kind") not in KINDS for v in (ref, cand) for d in v["dimensions"])
        if unsupported:
            report.review("存在未解析的说明或复合引注，请核对其对应对象。")
        _compare_view(
            report, ref, cand, m, reference.get("allow_equivalent_chains", False), orphan or unsupported
        )
    # A size may be shown on another view. Equal values alone do not prove equivalence.
    for issue in report.issues:
        if issue["code"] != "missing_obligation" or issue.get("field") != "linear":
            continue
        options = [
            ctrl
            for ctrl in (candidate.get("nx") or {}).get("other_controls", [])
            if ctrl.get("type") in {"HorizontalDimension", "VerticalDimension"}
            and ctrl.get("value") is not None
            and abs(ctrl["value"] - issue["expected"]) <= tol
        ]
        if options:
            issue.update(
                code="cross_view_review",
                severity="review",
                other_controls=options,
                message="其他视图中存在同值线性尺寸，请核对基准与测量方向后再判漏标。",
            )
            report.stats["pending"] += 1
            report.stats["missing"] -= 1
            report.stats["comparable"] -= 1
    return report.report()
