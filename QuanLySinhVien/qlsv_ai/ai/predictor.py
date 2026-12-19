"""
MÔ HÌNH HỌC MÁY DỰ ĐOÁN KẾT QUẢ HỌC TẬP
=======================================

Mục đích duy nhất: với mỗi môn sinh viên ĐANG HỌC (chưa có điểm tổng kết), dự đoán
  1. điểm tổng kết (hệ 10)                -> mô hình hồi quy
  2. xác suất rớt môn (tổng kết < 4.0)     -> mô hình phân loại
Mỗi lần huấn luyện so sánh 5 thuật toán hồi quy (Ridge, kNN, cây quyết định, rừng ngẫu nhiên, HistGB)
và 4 thuật toán phân loại (hồi quy logistic, cây quyết định, rừng ngẫu nhiên, HistGB) bằng kiểm định chéo
theo sinh viên, rồi tự chọn mô hình tốt nhất.
rồi suy ra mức rủi ro, GPA học kỳ / tích lũy dự kiến và các yếu tố ảnh hưởng.

Dữ liệu huấn luyện: các môn ĐÃ có tổng kết trong CSDL. Mỗi bản ghi được nhân thành 3
"thời điểm" (đầu kỳ, có chuyên cần, có giữa kỳ) bằng cách ẩn bớt cột điểm, để mô hình
dự đoán được ở bất kỳ giai đoạn nào của học kỳ. Đặc trưng chỉ dùng dữ liệu của các học kỳ
TRƯỚC đó (không rò rỉ thông tin tương lai). Tách tập kiểm tra theo sinh viên.

Ràng buộc: dự đoán luôn bị kẹp trong khoảng điểm mà công thức cho phép (core.grading),
môn "không thể qua" theo công thức có xác suất rớt = 100%.

Nếu máy chưa cài scikit-learn, hệ thống dùng ước lượng thống kê đơn giản và ghi rõ trên giao diện.
"""
import json
import logging
import math
import os
import re
from collections import defaultdict

from flask import current_app, g

from core import grading
from core.db import get_db

log = logging.getLogger(__name__)

FEATURES = [
    ("attendance", "Điểm chuyên cần"),
    ("midterm", "Điểm giữa kỳ"),
    ("prior_gpa4", "GPA tích lũy trước học kỳ"),
    ("last_sem_gpa4", "GPA học kỳ gần nhất"),
    ("prior_avg10", "Điểm TB các môn đã học"),
    ("group_avg", "Điểm TB nhóm môn cùng loại"),
    ("prior_fail", "Số môn từng rớt"),
    ("course_avg", "Điểm TB lịch sử của môn"),
    ("absence_rate", "Tỉ lệ buổi vắng"),
    ("sem_load", "Số tín chỉ học kỳ này"),
]
FEATURE_KEYS = [k for k, _ in FEATURES]
FEATURE_LABEL = dict(FEATURES)
STAGES = [("dau_ky", "Đầu kỳ (chưa có điểm thành phần)"),
          ("chuyen_can", "Đã có điểm chuyên cần"),
          ("giua_ky", "Đã có chuyên cần + giữa kỳ")]
ALERT_PROB = 0.35   # ngưỡng xác suất rớt để đưa vào cảnh báo

RISK = {
    "safe": ("An toàn", "good"),
    "low": ("Thấp", "good"),
    "medium": ("Trung bình", "warning"),
    "high": ("Cao", "serious"),
    "critical": ("Rất cao", "critical"),
    "impossible": ("Không thể qua", "critical"),
}
NAN = float("nan")


def _isnan(v):
    return v is None or (isinstance(v, float) and math.isnan(v))


# ----------------------------------------------------------------------------
# DỮ LIỆU & ĐẶC TRƯNG
# ----------------------------------------------------------------------------
RECORDS_SQL = """
SELECT e.id, e.student_id, e.attendance, e.midterm, e.final, e.total, e.gpa4,
       c.id AS course_id, c.code AS course_code, c.credits, sm.start_date
FROM enrollments e
JOIN sections se ON se.id = e.section_id
JOIN courses c ON c.id = se.course_id
JOIN semesters sm ON sm.id = se.semester_id
"""


ABSENCE_SQL = """
SELECT r.enrollment_id, COUNT(*) AS n, SUM(r.status IN ('absent', 'excused')) AS missed
FROM attendance_records r GROUP BY r.enrollment_id
"""


def load_records(conn):
    records = [dict(r) for r in conn.execute(RECORDS_SQL).fetchall()]
    absent = {r[0]: (r[1], r[2]) for r in conn.execute(ABSENCE_SQL).fetchall()}
    for r in records:
        n, missed = absent.get(r["id"], (0, 0))
        r["abs_rate"] = missed / n if n else None
    return records


def _group(code):
    m = re.match(r"[A-Za-z]+", code or "")
    return m.group(0).upper() if m else ""


def course_stats(records):
    course_sum = defaultdict(lambda: [0.0, 0])
    for r in records:
        if r["total"] is not None:
            course_sum[r["course_id"]][0] += r["total"]
            course_sum[r["course_id"]][1] += 1
    return course_sum


def build_features(records, course_sum=None):
    """Đặc trưng lịch sử (không gồm điểm thành phần) cho từng bản ghi: {enrollment_id: {...}}."""
    by_student = defaultdict(list)
    for r in records:
        by_student[r["student_id"]].append(r)
    if course_sum is None:
        course_sum = course_stats(records)

    feats = {}
    for items in by_student.values():
        load = defaultdict(float)
        for i in items:
            load[i["start_date"]] += i["credits"]
        for r in items:
            prior = [i for i in items if i["start_date"] < r["start_date"] and i["total"] is not None]
            f = {k: NAN for k in FEATURE_KEYS}
            f["sem_load"] = load[r["start_date"]]
            f["prior_fail"] = float(sum(1 for i in prior if i["total"] < grading.PASS_SCORE))
            if prior:
                cr = sum(i["credits"] for i in prior)
                f["prior_gpa4"] = sum(i["gpa4"] * i["credits"] for i in prior) / cr
                f["prior_avg10"] = sum(i["total"] for i in prior) / len(prior)
                last = max(i["start_date"] for i in prior)
                ls = [i for i in prior if i["start_date"] == last]
                f["last_sem_gpa4"] = sum(i["gpa4"] * i["credits"] for i in ls) / sum(i["credits"] for i in ls)
                grp = [i["total"] for i in prior if _group(i["course_code"]) == _group(r["course_code"])]
                if grp:
                    f["group_avg"] = sum(grp) / len(grp)
            s, n = course_sum.get(r["course_id"], (0.0, 0))
            if r["total"] is not None:           # loại chính bản ghi này (leave-one-out)
                s, n = s - r["total"], n - 1
            if n >= 3:
                f["course_avg"] = s / n
            feats[r["id"]] = f
    return feats


def _row(feat, att, mid, absr=None):
    f = dict(feat)
    f["attendance"] = NAN if att is None else float(att)
    f["midterm"] = NAN if mid is None else float(mid)
    f["absence_rate"] = NAN if absr is None else float(absr)
    return [f[k] for k in FEATURE_KEYS]


def _stage_inputs(r, stage):
    """Ẩn bớt thông tin để mô phỏng từng thời điểm trong học kỳ: (chuyên cần, giữa kỳ, tỉ lệ vắng)."""
    if stage == "giua_ky":
        return r["attendance"], r["midterm"], r.get("abs_rate")
    if stage == "chuyen_can":
        return r["attendance"], None, r.get("abs_rate")
    return None, None, None


def training_rows(records, feats):
    X, y_total, y_fail, groups, stages, bounds = [], [], [], [], [], []
    for r in records:
        if r["total"] is None or r["id"] not in feats:
            continue
        for stage, _ in STAGES:
            att, mid, absr = _stage_inputs(r, stage)
            X.append(_row(feats[r["id"]], att, mid, absr))
            y_total.append(r["total"])
            y_fail.append(1 if r["total"] < grading.PASS_SCORE else 0)
            groups.append(r["student_id"])
            stages.append(stage)
            bounds.append(grading.score_bounds(att, mid, None))
    return X, y_total, y_fail, groups, stages, bounds


def _naive(row):
    """Mốc so sánh: thành phần còn thiếu = TB điểm đã có (hoặc TB các môn trước, hoặc 6.0)."""
    att, mid, prior = row[0], row[1], row[4]
    known = [v for v in (att, mid) if not _isnan(v)]
    est = sum(known) / len(known) if known else (prior if not _isnan(prior) else 6.0)
    a = est if _isnan(att) else att
    m = est if _isnan(mid) else mid
    return grading.calc_total(a, m, est)


# ----------------------------------------------------------------------------
# HUẤN LUYỆN & ĐÁNH GIÁ
# ----------------------------------------------------------------------------
def sklearn_available():
    try:
        import sklearn  # noqa: F401
        import numpy  # noqa: F401
        return True
    except ImportError:
        return False


def candidates():
    """Các thuật toán được so sánh. Mô hình tuyến tính/kNN/cây/rừng cần điền giá trị thiếu; HistGB xử lý sẵn."""
    from sklearn.ensemble import (HistGradientBoostingClassifier, HistGradientBoostingRegressor,
                                  RandomForestClassifier, RandomForestRegressor)
    from sklearn.impute import SimpleImputer
    from sklearn.linear_model import LogisticRegression, Ridge
    from sklearn.neighbors import KNeighborsRegressor
    from sklearn.pipeline import make_pipeline
    from sklearn.preprocessing import StandardScaler
    from sklearn.tree import DecisionTreeClassifier, DecisionTreeRegressor

    def imp():
        return SimpleImputer(strategy="median", add_indicator=True)
    hgb = dict(max_iter=300, learning_rate=0.05, max_leaf_nodes=15, min_samples_leaf=20,
               l2_regularization=1.0, random_state=42)
    regs = {
        "ridge": ("Hồi quy tuyến tính (Ridge)", lambda: make_pipeline(imp(), StandardScaler(), Ridge(alpha=1.0))),
        "knn": ("k láng giềng gần nhất (kNN)", lambda: make_pipeline(imp(), StandardScaler(),
                                                                     KNeighborsRegressor(n_neighbors=25, weights="distance"))),
        "tree": ("Cây quyết định", lambda: make_pipeline(imp(), DecisionTreeRegressor(
            max_depth=6, min_samples_leaf=20, random_state=42))),
        "rf": ("Rừng ngẫu nhiên (Random Forest)", lambda: make_pipeline(imp(), RandomForestRegressor(
            n_estimators=120, min_samples_leaf=8, n_jobs=-1, random_state=42))),
        "hgb": ("Gradient Boosting (HistGB)", lambda: HistGradientBoostingRegressor(**hgb)),
    }
    clfs = {
        "logreg": ("Hồi quy logistic", lambda: make_pipeline(imp(), StandardScaler(), LogisticRegression(max_iter=2000))),
        "tree": ("Cây quyết định", lambda: make_pipeline(imp(), DecisionTreeClassifier(
            max_depth=6, min_samples_leaf=20, random_state=42))),
        "rf": ("Rừng ngẫu nhiên (Random Forest)", lambda: make_pipeline(imp(), RandomForestClassifier(
            n_estimators=120, min_samples_leaf=8, n_jobs=-1, random_state=42))),
        "hgb": ("Gradient Boosting (HistGB)", lambda: HistGradientBoostingClassifier(**hgb)),
    }
    return regs, clfs


def train(conn, model_dir, folds=5):
    """
    So sánh các thuật toán bằng kiểm định chéo theo nhóm sinh viên (GroupKFold): sinh viên ở tập kiểm tra
    không xuất hiện trong tập huấn luyện. Chọn hồi quy có MAE nhỏ nhất và phân loại có F1 cao nhất ở ngưỡng
    cảnh báo (đo ở thời điểm đã có điểm giữa kỳ), rồi huấn luyện lại trên toàn bộ dữ liệu.
    """
    import joblib
    import numpy as np
    from sklearn.inspection import permutation_importance
    from sklearn.metrics import f1_score, mean_absolute_error, mean_squared_error, r2_score, roc_auc_score
    from sklearn.model_selection import GroupKFold, GroupShuffleSplit

    records = load_records(conn)
    feats = build_features(records)
    X, y, yf, groups, stages, bounds = training_rows(records, feats)
    n_students = len(set(groups))
    if n_students < 12 or len(X) < 90:
        raise ValueError("Chưa đủ dữ liệu để huấn luyện (cần điểm tổng kết của ít nhất 12 sinh viên).")
    X, y, yf = np.array(X, dtype=float), np.array(y), np.array(yf)
    groups, stages = np.array(groups), np.array(stages)
    lo = np.array([b[0] for b in bounds])
    hi = np.array([b[1] for b in bounds])
    regs, clfs = candidates()
    oof_reg = {k: np.zeros(len(y)) for k in regs}
    oof_clf = {k: np.zeros(len(y)) for k in clfs}
    fold_mae = {k: [] for k in regs}
    cv = GroupKFold(n_splits=min(folds, n_students))
    for tr, te in cv.split(X, y, groups):
        mid_te = stages[te] == "giua_ky"
        for k, (_, make) in regs.items():
            m = make().fit(X[tr], y[tr])
            p = np.clip(m.predict(X[te]), lo[te], hi[te])
            oof_reg[k][te] = p
            fold_mae[k].append(mean_absolute_error(y[te][mid_te], p[mid_te]))
        if len(set(yf[tr])) > 1:
            for k, (_, make) in clfs.items():
                oof_clf[k][te] = make().fit(X[tr], yf[tr]).predict_proba(X[te])[:, 1]
    naive = np.array([_naive(row) for row in X])
    mid = stages == "giua_ky"
    yt, ft = y[mid], yf[mid]

    reg_rows = []
    for k, (label, _) in regs.items():
        p = oof_reg[k]
        reg_rows.append({"key": k, "label": label, "mae": round(float(mean_absolute_error(yt, p[mid])), 3),
                         "mae_std": round(float(np.std(fold_mae[k])), 3),
                         "rmse": round(float(math.sqrt(mean_squared_error(yt, p[mid]))), 3),
                         "r2": round(float(r2_score(yt, p[mid])), 3),
                         "per_stage": {st: round(float(mean_absolute_error(y[stages == st], p[stages == st])), 3)
                                       for st, _ in STAGES}})
    clf_rows = []
    for k, (label, _) in clfs.items():
        pb = oof_clf[k][mid]
        flag = pb >= ALERT_PROB
        clf_rows.append({"key": k, "label": label,
                         "auc": round(float(roc_auc_score(ft, pb)), 3) if len(set(ft)) > 1 else None,
                         "f1": round(float(f1_score(ft, flag, zero_division=0)), 3),
                         "recall": round(float(np.sum(flag & (ft == 1)) / max(1, ft.sum())), 3),
                         "precision": round(float(np.sum(flag & (ft == 1)) / max(1, flag.sum())), 3)})
    best_reg = min(reg_rows, key=lambda r: r["mae"])["key"]
    # Cảnh báo sớm chạy ở một ngưỡng xác suất cố định (ALERT_PROB) nên chọn bộ phân loại có F1 cao nhất
    # tại ngưỡng đó (cân bằng giữa bắt được SV rớt và cảnh báo đúng); AUC dùng để tham khảo.
    best_clf = max(clf_rows, key=lambda r: (r["f1"], r["auc"] or 0))["key"]
    breg, bclf = next(r for r in reg_rows if r["key"] == best_reg), next(r for r in clf_rows if r["key"] == best_clf)
    pred = oof_reg[best_reg]
    metrics = {
        "n_records": int(sum(1 for r in records if r["total"] is not None)),
        "n_students": int(n_students), "n_rows": int(len(X)), "cv_folds": int(cv.get_n_splits()),
        "mae": breg["mae"], "rmse": breg["rmse"], "r2": breg["r2"],
        "baseline_mae": round(float(mean_absolute_error(yt, naive[mid])), 3),
        "fail_rate": round(float(ft.mean()), 3), "auc": bclf["auc"], "recall": bclf["recall"],
        "precision": bclf["precision"], "f1": bclf["f1"], "alert_prob": ALERT_PROB,
        "per_stage": [{"stage": st, "label": label, "mae": breg["per_stage"][st],
                       "baseline_mae": round(float(mean_absolute_error(y[stages == st], naive[stages == st])), 3)}
                      for st, label in STAGES],
        "scatter": [[round(float(a), 2), round(float(b), 2)] for a, b in list(zip(yt, pred[mid]))[:260]],
        "comparison": {"reg": reg_rows, "clf": clf_rows, "chosen_reg": best_reg, "chosen_clf": best_clf},
    }

    # Mức đóng góp của đặc trưng: permutation importance trên một nhóm sinh viên tách riêng
    tr, te = next(GroupShuffleSplit(n_splits=1, test_size=0.25, random_state=42).split(X, y, groups))
    probe = regs[best_reg][1]().fit(X[tr], y[tr])
    te_mid = te[stages[te] == "giua_ky"]
    imp = permutation_importance(probe, X[te_mid], y[te_mid], n_repeats=5, random_state=0)
    vals = np.maximum(imp.importances_mean, 0)
    total = float(vals.sum()) or 1.0
    metrics["importances"] = sorted(
        [{"key": k, "label": FEATURE_LABEL[k], "value": round(float(v) / total, 4)}
         for k, v in zip(FEATURE_KEYS, vals)], key=lambda d: -d["value"])

    # Mô hình dùng thật: thuật toán tốt nhất, huấn luyện lại trên toàn bộ dữ liệu
    reg = regs[best_reg][1]().fit(X, y)
    clf = clfs[best_clf][1]().fit(X, yf)
    ref = [float(np.nanmedian(X[:, j])) if not np.all(np.isnan(X[:, j])) else NAN for j in range(X.shape[1])]
    version = (conn.execute("SELECT MAX(version) FROM model_runs").fetchone()[0] or 0) + 1
    os.makedirs(model_dir, exist_ok=True)
    path = os.path.join(model_dir, f"model_v{version}.joblib")
    joblib.dump({"reg": reg, "clf": clf, "ref": ref, "features": FEATURE_KEYS, "version": version}, path)
    engine = f"{regs[best_reg][0]} + {clfs[best_clf][0]}"
    conn.execute("UPDATE model_runs SET active = 0")
    conn.execute("INSERT INTO model_runs (version, engine, metrics, file, active) VALUES (?,?,?,?,1)",
                 (version, engine, json.dumps(metrics), os.path.basename(path)))
    conn.commit()
    _MODEL_CACHE.clear()
    return version, metrics


def active_run(conn=None):
    conn = conn or get_db()
    row = conn.execute("SELECT * FROM model_runs WHERE active = 1 ORDER BY id DESC LIMIT 1").fetchone()
    if not row:
        return None
    d = dict(row)
    d["metrics"] = json.loads(d["metrics"])
    return d


_MODEL_CACHE = {}


def _load_model():
    run = active_run()
    if not run or not run["file"] or not sklearn_available():
        return None
    path = os.path.join(current_app.config["MODEL_DIR"], run["file"])
    if not os.path.exists(path):
        return None
    key = (path, os.path.getmtime(path))
    if key not in _MODEL_CACHE:
        import joblib
        _MODEL_CACHE.clear()
        try:
            _MODEL_CACHE[key] = joblib.load(path)
        except Exception as exc:  # file hỏng / khác phiên bản thư viện
            log.warning("Không nạp được mô hình %s: %s", path, exc)
            return None
    model = _MODEL_CACHE[key]
    if model.get("features") != FEATURE_KEYS:      # mô hình cũ, khác bộ đặc trưng -> dùng ước lượng dự phòng
        return None
    return model


# ----------------------------------------------------------------------------
# DỰ ĐOÁN
# ----------------------------------------------------------------------------
def _context():
    if "ai_ctx" not in g:
        records = load_records(get_db())
        cs = course_stats(records)
        from core.attendance import current_flags
        flags = current_flags()
        by_id = {r["id"]: r for r in records}
        for eid, sm in flags.items():
            if eid in by_id:
                by_id[eid]["absence"] = sm
        g.ai_ctx = {"records": by_id, "feats": build_features(records, cs), "course_sum": cs}
    return g.ai_ctx


def band(prob, plan_state):
    if plan_state == "impossible":
        return "impossible"
    if plan_state == "ok":
        return "safe"
    if prob >= 0.6:
        return "critical"
    if prob >= ALERT_PROB:
        return "high"
    if prob >= 0.15:
        return "medium"
    return "low"


def _fmt_value(key, v):
    if key == "absence_rate":
        return f"{v * 100:.0f}%"
    if key == "sem_load":
        return f"{int(round(v))} TC"
    if key == "prior_fail":
        return str(int(round(v)))
    if key in ("prior_gpa4", "last_sem_gpa4"):
        return f"{v:.2f}"
    return f"{v:.1f}"


def _factor(key, value, delta):
    return {"key": key, "label": FEATURE_LABEL[key], "value": _fmt_value(key, value),
            "delta": round(delta, 2), "direction": "up" if delta > 0 else "down"}


def _finish(r, pred_total, fail_prob, factors, engine):
    absence = r.get("absence")
    if absence and absence["banned"] and r["final"] is None:
        r = dict(r, final=0.0)          # không đủ điều kiện dự thi: điểm cuối kỳ tính là 0
    plan = grading.required_scores(r["attendance"], r["midterm"], r["final"])
    lo, hi = plan["min_total"], plan["max_total"]
    pred_total = round(min(max(pred_total, lo), hi), 2)
    state = plan["state"]
    if state == "done":                 # đã đủ điểm (trường hợp cấm thi: cuối kỳ = 0)
        state = "ok" if plan["total"] >= grading.PASS_SCORE else "impossible"
    if state == "impossible":
        fail_prob = 1.0
    elif state == "ok":
        fail_prob = 0.0
    fail_prob = round(min(max(fail_prob, 0.0), 1.0), 3)
    letter, gpa4 = grading.to_letter(round(pred_total, 1))   # khớp với điểm hiển thị 1 chữ số thập phân
    risk = band(fail_prob, state)
    label, status = RISK[risk]
    return {"pred_total": pred_total, "pred_letter": letter, "pred_gpa4": gpa4,
            "fail_prob": fail_prob, "pass_prob": round(1 - fail_prob, 3),
            "risk": risk, "risk_label": label, "status": status,
            "factors": factors, "engine": engine, "plan": plan, "absence": absence,
            "banned": bool(absence and absence["banned"]),
            "stage": "giua_ky" if r["midterm"] is not None else (
                "chuyen_can" if r["attendance"] is not None else "dau_ky")}


def _fallback(r, f):
    """Ước lượng thống kê khi chưa có mô hình học máy (không phải AI)."""
    parts = [(r["midterm"], 0.5), (f["prior_avg10"], 0.3), (f["course_avg"], 0.2)]
    parts = [(v, w) for v, w in parts if not _isnan(v)]
    est = sum(v * w for v, w in parts) / sum(w for _, w in parts) if parts else 6.0
    att = r["attendance"] if r["attendance"] is not None else min(10.0, est + 1)
    mid = r["midterm"] if r["midterm"] is not None else est
    total = grading.calc_total(att, mid, est)
    prob = 0.5 * math.erfc((total - grading.PASS_SCORE) / (1.6 * math.sqrt(2)))
    return total, prob


def _predict_rows(rows, feats):
    model = _load_model()
    out = {}
    if model is None:
        engine = "Ước lượng thống kê (chưa có mô hình học máy)"
        for r in rows:
            total, prob = _fallback(r, feats[r["id"]])
            out[r["id"]] = _finish(r, total, prob, [], engine)
        return out, engine

    import numpy as np
    engine = f"Học máy v{model['version']}"
    X = np.array([_row(feats[r["id"]], r["attendance"], r["midterm"], r.get("abs_rate")) for r in rows],
                 dtype=float)
    base = model["reg"].predict(X)
    prob = model["clf"].predict_proba(X)[:, 1]

    # Giải thích cục bộ: thay từng đặc trưng bằng giá trị phổ biến (trung vị) và đo mức thay đổi
    d = X.shape[1]
    ref = np.array(model["ref"], dtype=float)
    pert = np.repeat(X, d, axis=0)
    for j in range(d):
        pert[j::d, j] = ref[j]
    pert_pred = model["reg"].predict(pert).reshape(len(rows), d)
    for i, r in enumerate(rows):
        factors = []
        for j, key in enumerate(FEATURE_KEYS):
            if np.isnan(X[i, j]) or np.isnan(ref[j]):
                continue
            delta = float(base[i] - pert_pred[i, j])
            if abs(delta) >= 0.15:
                factors.append(_factor(key, X[i, j], delta))
        factors.sort(key=lambda f: -abs(f["delta"]))
        out[r["id"]] = _finish(r, float(base[i]), float(prob[i]), factors[:3], engine)
    return out, engine


def predict_for_ids(ids):
    """Dự đoán cho danh sách enrollment id. Trả về ({id: kết quả}, tên engine)."""
    ids = [i for i in ids if i is not None]
    if not ids:
        return {}, None
    ctx = _context()
    rows = [ctx["records"][i] for i in ids if i in ctx["records"]]
    if not rows:
        return {}, None
    return _predict_rows(rows, ctx["feats"])


def predict_hypothetical(student_id, courses, start_date):
    """
    Dự báo TRƯỚC KHI ĐĂNG KÝ: nếu sinh viên học thêm từng môn trong `courses` ở học kỳ bắt đầu `start_date`
    (cùng các môn đã đăng ký của học kỳ đó) thì điểm và khả năng rớt ra sao. Mỗi môn được xét riêng.
    courses: [{"id": course_id, "code": ..., "credits": ...}]. Trả về ({course_id: kết quả}, engine).
    """
    if not courses:
        return {}, None
    ctx = _context()
    own = [r for r in ctx["records"].values() if r["student_id"] == student_id]
    fakes, feats = [], {}
    for k, c in enumerate(courses):
        fake = {"id": -(k + 1), "student_id": student_id, "attendance": None, "midterm": None, "final": None,
                "total": None, "gpa4": None, "course_id": c["id"], "course_code": c["code"],
                "credits": c["credits"], "start_date": start_date, "abs_rate": None}
        feats[fake["id"]] = build_features(own + [fake], ctx["course_sum"])[fake["id"]]
        fakes.append(fake)
    res, engine = _predict_rows(fakes, feats)
    return {f["course_id"]: res[f["id"]] for f in fakes}, engine


PENDING_SQL = """
SELECT e.id, e.attendance, e.midterm, e.final, e.section_id,
       s.id AS student_id, s.student_code, s.full_name, cl.code AS class_code, cl.id AS class_id,
       c.code AS course_code, c.name AS course_name, c.credits, se.code AS section_code,
       se.teacher_id, sm.code AS semester
FROM enrollments e
JOIN students s ON s.id = e.student_id
JOIN classes cl ON cl.id = s.class_id
JOIN sections se ON se.id = e.section_id
JOIN courses c ON c.id = se.course_id
JOIN semesters sm ON sm.id = se.semester_id
WHERE e.total IS NULL AND sm.is_current = 1
"""


def pending_predictions(extra_where="", params=()):
    """Các môn đang học (học kỳ hiện tại) kèm dự đoán, sắp xếp theo xác suất rớt giảm dần."""
    rows = [dict(r) for r in get_db().execute(PENDING_SQL + extra_where, params).fetchall()]
    preds, engine = predict_for_ids([r["id"] for r in rows])
    for r in rows:
        r["pred"] = preds.get(r["id"])
    rows = [r for r in rows if r["pred"]]
    rows.sort(key=lambda r: (-r["pred"]["fail_prob"], r["pred"]["pred_total"]))
    return rows, engine


def risk_summary(rows):
    counts = {k: 0 for k in RISK}
    for r in rows:
        counts[r["pred"]["risk"]] += 1
    return counts


def ensure_model(conn, model_dir):
    """Gọi khi khởi động: nếu chưa có mô hình và đủ điều kiện thì huấn luyện lần đầu."""
    if not sklearn_available():
        log.warning("Chưa cài scikit-learn: dùng ước lượng thống kê thay cho mô hình học máy.")
        return None
    run = conn.execute("SELECT file FROM model_runs WHERE active = 1").fetchone()
    if run and run[0] and os.path.exists(os.path.join(model_dir, run[0])):
        return None
    try:
        return train(conn, model_dir)
    except ValueError as exc:
        log.warning("Chưa huấn luyện mô hình: %s", exc)
        return None


def scan_alerts(created_by=None):
    """Tạo cảnh báo cho các môn mô hình đánh giá rủi ro cao (nếu chưa có cảnh báo AI đang mở)."""
    rows, _ = pending_predictions()
    db = get_db()
    created = 0
    for r in rows:
        p = r["pred"]
        if p["risk"] not in ("high", "critical", "impossible"):
            continue
        if db.execute("SELECT 1 FROM alerts WHERE student_id = ? AND section_id = ? AND source = 'ai' "
                      "AND status != 'resolved'", (r["student_id"], r["section_id"])).fetchone():
            continue
        level = "Nghiêm trọng" if p["risk"] in ("critical", "impossible") else "Cảnh báo"
        if p["banned"]:
            reason = (f"Môn {r['course_name']}: đã vắng {p['absence']['missed']}/{p['absence']['planned']} buổi, "
                      f"vượt {p['absence']['limit']}% số buổi nên không đủ điều kiện dự thi.")
        elif p["risk"] == "impossible":
            reason = (f"Môn {r['course_name']}: dù đạt tối đa phần còn lại, tổng kết chỉ được "
                      f"{p['plan']['max_total']:.1f} (< {grading.PASS_SCORE}).")
        else:
            reason = (f"Môn {r['course_name']}: mô hình dự đoán tổng kết {p['pred_total']:.1f} "
                      f"({p['pred_letter']}), xác suất rớt {round(p['fail_prob'] * 100)}%.")
            if p["factors"]:
                f = p["factors"][0]
                reason += f" Yếu tố chính: {f['label'].lower()} {f['value']}."
        db.execute("INSERT INTO alerts (student_id, section_id, source, level, reason, created_by) "
                   "VALUES (?,?,?,?,?,?)", (r["student_id"], r["section_id"], "ai", level, reason, created_by))
        created += 1
    db.commit()
    return created
