"""
Quy tắc tính điểm (thuần Python, không phụ thuộc Flask/CSDL nên dễ kiểm thử).

- Quy đổi điểm: hệ 10 -> điểm chữ -> hệ 4
- "Điểm cần đạt" ở các cột còn thiếu để qua môn / đạt C, B, A (công thức, không phải AI)
- GPA mục tiêu cho các mức học lực

Phần này kế thừa từ bản QLSV v2 và được dùng làm "ràng buộc cứng" cho mô hình AI:
dự đoán của AI luôn bị kẹp trong khoảng điểm mà công thức cho phép.
"""
import math

# Trọng số: chuyên cần 10% - giữa kỳ 30% - cuối kỳ 60%
W_ATT, W_MID, W_FIN = 0.1, 0.3, 0.6
WEIGHTS = {"attendance": W_ATT, "midterm": W_MID, "final": W_FIN}
COMPONENT_LABEL = {"attendance": "chuyên cần", "midterm": "giữa kỳ", "final": "cuối kỳ"}

PASS_SCORE = 4.0          # tổng kết >= 4.0 (điểm D) là qua môn

# Mức rủi ro theo điểm tối thiểu cần ở phần còn thiếu (dùng cho bảng "điểm cần đạt")
RISK_LOW, RISK_REQUIRED, RISK_HIGH = 4.0, 5.5, 6.5

# (ngưỡng hệ 10, điểm chữ, hệ 4) - giảm dần
SCALE = [(8.5, "A", 4.0), (8.0, "B+", 3.5), (7.0, "B", 3.0),
         (6.5, "C+", 2.5), (5.5, "C", 2.0), (5.0, "D+", 1.5), (4.0, "D", 1.0)]
LETTERS = ["A", "B+", "B", "C+", "C", "D+", "D", "F"]
TARGETS = [("D", 4.0), ("C", 5.5), ("B", 7.0), ("A", 8.5)]
GPA_LEVELS = [("Trung bình", 2.0), ("Khá", 2.5), ("Giỏi", 3.2), ("Xuất sắc", 3.6)]


def calc_total(att, mid, fin):
    return round(att * W_ATT + mid * W_MID + fin * W_FIN, 2)


def to_letter(total):
    """Quy đổi điểm hệ 10 sang (điểm chữ, hệ 4)."""
    for threshold, letter, gpa in SCALE:
        if total >= threshold - 1e-9:
            return letter, gpa
    return "F", 0.0


def classify(gpa):
    if gpa is None:
        return "Chưa có"
    if gpa >= 3.6:
        return "Xuất sắc"
    if gpa >= 3.2:
        return "Giỏi"
    if gpa >= 2.5:
        return "Khá"
    if gpa >= 2.0:
        return "Trung bình"
    return "Yếu"


def score_bounds(att, mid, fin):
    """Khoảng tổng kết có thể đạt được với các cột đã có: (thấp nhất, cao nhất)."""
    known = {"attendance": att, "midterm": mid, "final": fin}
    base = sum(v * WEIGHTS[k] for k, v in known.items() if v is not None)
    wsum = sum(WEIGHTS[k] for k, v in known.items() if v is None)
    return round(base, 2), round(base + 10 * wsum, 2)


# ----------------------------------------------------------------------------
# ĐIỂM CẦN ĐẠT
# ----------------------------------------------------------------------------
def _solve(base, wsum, target):
    """Điểm nhỏ nhất (bước 0.1) cần ở các cột thiếu (cùng một mức) để tổng kết >= target."""
    if round(base, 2) >= target - 1e-9:
        return "ok", 0.0
    if round(base + 10 * wsum, 2) < target - 1e-9:
        return "impossible", None
    v = max(0.0, math.floor((target - base) / wsum * 10 - 1e-6) / 10)
    while round(base + v * wsum, 2) < target - 1e-9 and v < 10:
        v = round(v + 0.1, 1)
    return "need", round(min(v, 10.0), 1)


def _unknown_text(unknown):
    if len(unknown) == 1:
        return "điểm " + COMPONENT_LABEL[unknown[0]]
    return "điểm " + " và ".join(COMPONENT_LABEL[k] for k in unknown) + " (mỗi phần)"


def required_scores(att, mid, fin):
    """Phân tích một môn dựa trên các cột điểm đã có (None = chưa có)."""
    known = {"attendance": att, "midterm": mid, "final": fin}
    unknown = [k for k, v in known.items() if v is None]
    base = sum(v * WEIGHTS[k] for k, v in known.items() if v is not None)

    if not unknown:
        total = round(base, 2)
        letter, gpa4 = to_letter(total)
        return {"complete": True, "unknown": [], "unknown_text": "", "total": total,
                "letter": letter, "gpa4": gpa4, "min_total": total, "max_total": total,
                "targets": [], "need_pass": None, "state": "done"}

    wsum = sum(WEIGHTS[k] for k in unknown)
    targets = []
    for grade, thr in TARGETS:
        state, need = _solve(base, wsum, thr)
        targets.append({"grade": grade, "threshold": thr, "state": state, "need": need})
    d = targets[0]
    return {"complete": False, "unknown": unknown, "unknown_text": _unknown_text(unknown),
            "min_total": round(base, 2), "max_total": round(base + 10 * wsum, 2),
            "targets": targets, "need_pass": d["need"], "state": d["state"]}


# ----------------------------------------------------------------------------
# GPA
# ----------------------------------------------------------------------------
_MIN_GRADE = [(1.0, "D", 4.0), (1.5, "D+", 5.0), (2.0, "C", 5.5), (2.5, "C+", 6.5),
              (3.0, "B", 7.0), (3.5, "B+", 8.0), (4.0, "A", 8.5)]


def min_grade_for_gpa(needed):
    for gpa4, letter, score in _MIN_GRADE:
        if gpa4 >= needed - 1e-9:
            return letter, score
    return None, None


def gpa_targets(done_points, done_credits, pending_credits):
    """Các môn đang học cần đạt trung bình bao nhiêu để GPA tích lũy chạm từng mức học lực."""
    out = []
    if pending_credits <= 0:
        return out
    total_credits = done_credits + pending_credits
    for label, thr in GPA_LEVELS:
        needed = (thr * total_credits - done_points) / pending_credits
        if needed <= 0:
            out.append({"label": label, "threshold": thr, "state": "ok", "needed": 0.0,
                        "letter": None, "min_score": None})
        elif needed > 4.0 + 1e-9:
            out.append({"label": label, "threshold": thr, "state": "impossible",
                        "needed": round(needed, 2), "letter": None, "min_score": None})
        else:
            letter, score = min_grade_for_gpa(needed)
            out.append({"label": label, "threshold": thr, "state": "need",
                        "needed": round(needed, 2), "letter": letter, "min_score": score})
    return out


def weighted_gpa(items):
    """items: iterable (gpa4, credits). Trả về GPA hệ 4 có trọng số tín chỉ."""
    items = [(g, c) for g, c in items if g is not None]
    credits = sum(c for _, c in items)
    if not credits:
        return None
    return round(sum(g * c for g, c in items) / credits, 2)
