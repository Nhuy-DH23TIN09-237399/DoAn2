"""
THỰC NGHIỆM TRÊN DỮ LIỆU CÔNG KHAI: UCI Student Performance (Cortez & Silva, 2008)

Mục đích: kiểm chứng phương pháp của hệ thống (so sánh cùng các thuật toán, cùng cách đánh giá) trên dữ liệu
THẬT, độc lập với dữ liệu mô phỏng của bản demo. Chỉ dùng đặc trưng học tập (không dùng giới tính, gia đình...):
    G1, G2      điểm kỳ 1, kỳ 2 (thang 0-20)       ~ điểm thành phần trong hệ thống
    failures    số lần rớt môn trước đó             ~ "Số môn từng rớt"
    absences    số buổi vắng                        ~ "Tỉ lệ buổi vắng"
    studytime   thời gian tự học mỗi tuần (1-4)
Mục tiêu: G3/2 (quy về thang 10) và rớt (G3 < 10, tương đương < 5/10).
Ba thời điểm như trong hệ thống: chưa có điểm thành phần / có G1 / có G1 và G2.

Chạy:
    python experiments/thuc_nghiem_uci.py                 # tự tải dữ liệu từ UCI (cần Internet)
    python experiments/thuc_nghiem_uci.py --data <đường dẫn file .zip / .csv / thư mục>
Kết quả ghi vào docs/ket_qua_thuc_nghiem_uci.md.
"""
import argparse
import csv
import io
import math
import os
import sys
import urllib.request
import zipfile
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

URL = "https://archive.ics.uci.edu/static/public/320/student+performance.zip"
DATA_DIR = os.path.join(ROOT, "experiments", "data")
OUT = os.path.join(ROOT, "docs", "ket_qua_thuc_nghiem_uci.md")
FAIL_PROB = 0.35
STAGES = [("dau_ky", "Chưa có điểm thành phần", ["failures", "absences", "studytime"]),
          ("co_g1", "Có điểm kỳ 1 (G1)", ["G1", "failures", "absences", "studytime"]),
          ("co_g1_g2", "Có G1 và G2", ["G1", "G2", "failures", "absences", "studytime"])]


# ----------------------------------------------------------------------------
# ĐỌC DỮ LIỆU
# ----------------------------------------------------------------------------
def _csv_from_zip(data, found):
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for name in z.namelist():
            base = os.path.basename(name)
            if base.endswith(".zip"):
                _csv_from_zip(z.read(name), found)
            elif base in ("student-mat.csv", "student-por.csv"):
                found[base] = z.read(name).decode("utf-8-sig")


def load(path=None):
    """Trả về {tên tệp: danh sách dòng (dict)}."""
    found = {}
    if path is None:
        os.makedirs(DATA_DIR, exist_ok=True)
        path = os.path.join(DATA_DIR, "student+performance.zip")
        if not os.path.exists(path):
            print("Đang tải dữ liệu từ", URL)
            try:
                urllib.request.urlretrieve(URL, path)
            except Exception as exc:  # mất mạng, bị chặn...
                sys.exit(f"Không tải được dữ liệu ({exc}). Tải thủ công tại https://archive.ics.uci.edu/dataset/320 "
                         f"rồi chạy lại với --data <đường dẫn file zip>.")
    if os.path.isdir(path):
        for base in ("student-mat.csv", "student-por.csv"):
            p = os.path.join(path, base)
            if os.path.exists(p):
                with open(p, encoding="utf-8-sig") as f:
                    found[base] = f.read()
    elif path.endswith(".zip"):
        with open(path, "rb") as f:
            _csv_from_zip(f.read(), found)
    else:
        with open(path, encoding="utf-8-sig") as f:
            found[os.path.basename(path)] = f.read()
    if not found:
        sys.exit("Không tìm thấy student-mat.csv / student-por.csv trong dữ liệu đã cho.")
    out = {}
    for name, text in found.items():
        rows = list(csv.DictReader(io.StringIO(text), delimiter=";"))
        out[name] = [{k: float(r[k]) for k in ("G1", "G2", "G3", "failures", "absences", "studytime")} for r in rows]
    return out


# ----------------------------------------------------------------------------
# ĐÁNH GIÁ
# ----------------------------------------------------------------------------
def evaluate(rows, folds=5, seed=42):
    import numpy as np
    from sklearn.metrics import f1_score, mean_absolute_error, mean_squared_error, r2_score, roc_auc_score
    from sklearn.model_selection import StratifiedKFold

    from ai.predictor import candidates

    regs, clfs = candidates()
    y10 = np.array([r["G3"] / 2 for r in rows])
    fail = (y10 < 5).astype(int)
    cv = StratifiedKFold(n_splits=folds, shuffle=True, random_state=seed)
    result = {"n": len(rows), "fail_rate": float(fail.mean()), "stages": []}
    for key, label, cols in STAGES:
        X = np.array([[r[c] for c in cols] for r in rows], dtype=float)
        oof_r = {k: np.zeros(len(rows)) for k in regs}
        oof_c = {k: np.zeros(len(rows)) for k in clfs}
        fold_mae = {k: [] for k in regs}
        for tr, te in cv.split(X, fail):
            for k, (_, make) in regs.items():
                p = np.clip(make().fit(X[tr], y10[tr]).predict(X[te]), 0, 10)
                oof_r[k][te] = p
                fold_mae[k].append(mean_absolute_error(y10[te], p))
            for k, (_, make) in clfs.items():
                oof_c[k][te] = make().fit(X[tr], fail[tr]).predict_proba(X[te])[:, 1]
        # Mốc so sánh: điểm gần nhất đã biết (G2, rồi G1), chưa có gì thì lấy trung bình tập huấn luyện
        if "G2" in cols:
            naive = np.array([r["G2"] / 2 for r in rows])
        elif "G1" in cols:
            naive = np.array([r["G1"] / 2 for r in rows])
        else:
            naive = np.full(len(rows), y10.mean())
        reg_rows = [{"key": k, "label": regs[k][0], "mae": mean_absolute_error(y10, oof_r[k]),
                     "std": float(np.std(fold_mae[k])), "rmse": math.sqrt(mean_squared_error(y10, oof_r[k])),
                     "r2": r2_score(y10, oof_r[k])} for k in regs]
        clf_rows = []
        for k in clfs:
            flag = oof_c[k] >= FAIL_PROB
            clf_rows.append({"key": k, "label": clfs[k][0], "auc": roc_auc_score(fail, oof_c[k]),
                             "f1": f1_score(fail, flag, zero_division=0),
                             "recall": float((flag & (fail == 1)).sum() / max(1, fail.sum())),
                             "precision": float((flag & (fail == 1)).sum() / max(1, flag.sum()))})
        result["stages"].append({"key": key, "label": label, "features": cols,
                                 "baseline_mae": mean_absolute_error(y10, naive),
                                 "reg": sorted(reg_rows, key=lambda r: r["mae"]),
                                 "clf": sorted(clf_rows, key=lambda r: -r["f1"])})
    return result


# ----------------------------------------------------------------------------
# BÁO CÁO
# ----------------------------------------------------------------------------
NAMES = {"student-mat.csv": "Môn Toán (student-mat.csv)", "student-por.csv": "Môn tiếng Bồ Đào Nha (student-por.csv)"}


def report(results, source):
    lines = [
        "# Kết quả thực nghiệm trên dữ liệu công khai UCI Student Performance",
        "",
        f"Tạo tự động bởi `experiments/thuc_nghiem_uci.py` ngày {date.today():%d/%m/%Y}. Nguồn dữ liệu: {source}.",
        "",
        "Dữ liệu: P. Cortez, A. Silva (2008), *Using Data Mining to Predict Secondary School Student Performance*, "
        "UCI Machine Learning Repository (mã 320). Điểm thang 0-20 được quy về thang 10 (chia 2); "
        "\"rớt\" là điểm cuối năm G3 dưới 10/20 (tương đương dưới 5/10).",
        "",
        "Cách đánh giá giống hệt trang Mô hình AI của hệ thống: cùng các thuật toán (lấy từ `ai.predictor.candidates`), "
        "kiểm định chéo 5 phần, dự đoán ngoài mẫu (out-of-fold), ngưỡng cảnh báo xác suất rớt "
        f"{int(FAIL_PROB * 100)}%. Chỉ dùng đặc trưng học tập: G1, G2, số lần rớt trước đó, số buổi vắng, "
        "thời gian tự học; không dùng giới tính, hoàn cảnh gia đình hay thông tin cá nhân.",
        "",
    ]
    for name, res in results.items():
        lines += [f"## {NAMES.get(name, name)}", "",
                  f"{res['n']} học sinh, tỉ lệ rớt {res['fail_rate'] * 100:.1f}%.", ""]
        for st in res["stages"]:
            best = st["reg"][0]
            lines += [f"### {st['label']}", "",
                      f"Đặc trưng: {', '.join(st['features'])}. Mốc so sánh đơn giản: MAE {st['baseline_mae']:.3f}.", "",
                      "| Dự đoán điểm (thang 10) | MAE | ± độ lệch | RMSE | R² |", "|---|---:|---:|---:|---:|"]
            for r in st["reg"]:
                mark = " **(tốt nhất)**" if r is best else ""
                lines.append(f"| {r['label']}{mark} | {r['mae']:.3f} | {r['std']:.3f} | {r['rmse']:.3f} | {r['r2']:.3f} |")
            lines += ["", "| Dự đoán rớt | AUC | F1 | Recall | Precision |", "|---|---:|---:|---:|---:|"]
            for r in st["clf"]:
                lines.append(f"| {r['label']} | {r['auc']:.3f} | {r['f1']:.3f} | {r['recall'] * 100:.0f}% | "
                             f"{r['precision'] * 100:.0f}% |")
            lines.append("")
    lines += [
        "## Nhận xét để đưa vào báo cáo",
        "",
        "- So sánh MAE của mô hình tốt nhất với mốc so sánh đơn giản ở từng thời điểm: mức giảm sai số cho biết "
        "học máy có giá trị thêm hay không so với cách ước lượng thủ công.",
        "- Sai số giảm mạnh khi có thêm điểm thành phần (G1, G2), cùng xu hướng với trang Mô hình AI của hệ thống: "
        "đây là lý do hệ thống khuyến khích giảng viên nhập điểm giữa kỳ sớm.",
        "- Ở thời điểm chưa có điểm thành phần, dự đoán khó hơn nhiều; đó cũng là thời điểm cảnh báo sớm hữu ích nhất "
        "(nhóm tác giả bộ dữ liệu cũng nêu nhận xét này).",
        "- Dữ liệu là học sinh phổ thông ở Bồ Đào Nha, khác bối cảnh đại học Việt Nam: kết quả dùng để kiểm chứng "
        "phương pháp, không phải để chuyển nguyên mô hình sang dùng thật. Khi triển khai cần huấn luyện lại trên dữ liệu "
        "của trường.",
        "",
    ]
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(lines))
    return OUT


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--data", help="Đường dẫn file .zip, .csv hoặc thư mục chứa student-mat.csv / student-por.csv")
    args = ap.parse_args()
    data = load(args.data)
    results = {}
    for name in sorted(data):
        print(f"Đang đánh giá {name} ({len(data[name])} dòng)...")
        results[name] = evaluate(data[name])
        for st in results[name]["stages"]:
            b = st["reg"][0]
            c = st["clf"][0]
            print(f"  {st['label']:<26} MAE tốt nhất {b['mae']:.3f} ({b['key']}), mốc {st['baseline_mae']:.3f}; "
                  f"F1 rớt {c['f1']:.3f} ({c['key']}, AUC {c['auc']:.3f})")
    path = report(results, args.data or URL)
    print("Đã ghi báo cáo:", path)


if __name__ == "__main__":
    main()
