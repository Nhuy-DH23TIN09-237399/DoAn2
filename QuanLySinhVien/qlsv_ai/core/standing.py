"""
XÉT HỌC VỤ THEO QUY CHẾ (Điều 11, Quy chế đào tạo trình độ đại học ban hành kèm Thông tư 08/2021/TT-BGDĐT)

Cuối mỗi học kỳ chính, sinh viên bị CẢNH BÁO HỌC TẬP nếu rơi vào một trong các điều kiện:
  a) Tổng số tín chỉ không đạt trong học kỳ vượt quá 50% khối lượng đã đăng ký,
     hoặc tổng số tín chỉ nợ đọng từ đầu khóa vượt quá 24;
  b) Điểm trung bình học kỳ đạt dưới 0,8 với học kỳ đầu khóa, dưới 1,0 với các học kỳ tiếp theo;
  c) Điểm trung bình tích lũy dưới 1,2 / 1,4 / 1,6 / 1,8 với sinh viên trình độ năm thứ nhất / hai / ba / các năm sau.
Bị cảnh báo liên tiếp số lần do trường quy định (quy chế cho phép tối đa 2) thì ĐỀ NGHỊ BUỘC THÔI HỌC;
quyết định cuối cùng do Hiệu trưởng ký, hệ thống chỉ lập danh sách đề nghị.

Trình độ năm học: xác định theo số tín chỉ đã tích lũy so với khối lượng chuẩn một năm (M, cấu hình được).
Các hàm nhận `conn` để dùng được cả khi nạp dữ liệu mẫu (ngoài ngữ cảnh Flask).
"""
import json
from collections import defaultdict

from . import grading
from .db import DEFAULT_SETTINGS

CUM_LIMITS = [1.2, 1.4, 1.6, 1.8]
RESULT = {"normal": ("Bình thường", "ok"), "warning": ("Cảnh báo học tập", "warn"),
          "dismissal": ("Đề nghị buộc thôi học", "bad")}

HIST_SQL = """
SELECT e.id, e.student_id, e.total, e.gpa4, c.id AS course_id, c.credits, c.name AS course_name,
       sm.id AS semester_id, sm.start_date
FROM enrollments e
JOIN sections se ON se.id = e.section_id
JOIN courses c ON c.id = se.course_id
JOIN semesters sm ON sm.id = se.semester_id
WHERE e.total IS NOT NULL
"""


def setting(conn, key):
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    try:
        return int(row[0]) if row else int(DEFAULT_SETTINGS[key])
    except (TypeError, ValueError):
        return int(DEFAULT_SETTINGS[key])


def _best(rows):
    best = {}
    for r in rows:
        b = best.get(r["course_id"])
        if b is None or r["total"] > b["total"]:
            best[r["course_id"]] = r
    return list(best.values())


def evaluate(before, sem_rows, credits_per_year=30):
    """Áp dụng 3 điều kiện cảnh báo cho một học kỳ. before: các môn đã có điểm ở học kỳ trước."""
    registered = sum(r["credits"] for r in sem_rows)
    failed = sum(r["credits"] for r in sem_rows if r["total"] < grading.PASS_SCORE)
    sem_gpa = grading.weighted_gpa((r["gpa4"], r["credits"]) for r in sem_rows)
    best = _best(list(before) + list(sem_rows))
    cum_gpa = grading.weighted_gpa((r["gpa4"], r["credits"]) for r in best)
    passed = sum(r["credits"] for r in best if r["total"] >= grading.PASS_SCORE)
    debt = sum(r["credits"] for r in best if r["total"] < grading.PASS_SCORE)
    year = min(4, passed // max(1, credits_per_year) + 1)
    first = not before
    reasons = []
    if registered and failed * 2 > registered:
        reasons.append(f"Số tín chỉ không đạt trong học kỳ ({failed}/{registered} TC) vượt quá 50% khối lượng đăng ký")
    if debt > 24:
        reasons.append(f"Số tín chỉ nợ đọng từ đầu khóa ({debt} TC) vượt quá 24")
    sem_limit = 0.8 if first else 1.0
    if sem_gpa is not None and sem_gpa < sem_limit:
        reasons.append(f"Điểm trung bình học kỳ {sem_gpa:.2f} dưới {sem_limit:.1f}"
                       + (" (học kỳ đầu khóa)" if first else ""))
    cum_limit = CUM_LIMITS[year - 1]
    if cum_gpa is not None and cum_gpa < cum_limit:
        reasons.append(f"Điểm trung bình tích lũy {cum_gpa:.2f} dưới {cum_limit:.1f} (trình độ năm thứ {year})")
    return {"sem_gpa": sem_gpa, "cum_gpa": cum_gpa, "credits_registered": registered, "credits_failed": failed,
            "debt_credits": debt, "year_level": year, "reasons": reasons, "first": first,
            "cum_limit": cum_limit, "sem_limit": sem_limit}


def _history(conn, student_ids=None):
    sql, params = HIST_SQL, ()
    if student_ids is not None:
        sql += " AND e.student_id IN (" + ",".join("?" * len(student_ids)) + ")"
        params = tuple(student_ids)
    hist = defaultdict(list)
    for r in conn.execute(sql, params).fetchall():
        hist[r["student_id"]].append(dict(r))
    return hist


def last_standing(conn, student_id, before_start=None):
    sql = ("SELECT a.*, sm.code AS semester, sm.start_date FROM academic_standings a "
           "JOIN semesters sm ON sm.id = a.semester_id WHERE a.student_id = ?")
    params = [student_id]
    if before_start:
        sql += " AND sm.start_date < ?"
        params.append(before_start)
    row = conn.execute(sql + " ORDER BY sm.start_date DESC LIMIT 1", params).fetchone()
    return dict(row) if row else None


def run_semester(conn, semester_id, decided_by=None):
    """Xét học vụ một học kỳ đã có điểm tổng kết. Trả về số sinh viên theo kết quả."""
    sem = conn.execute("SELECT * FROM semesters WHERE id = ?", (semester_id,)).fetchone()
    per_year = setting(conn, "credits_per_year")
    limit = max(1, min(2, setting(conn, "dismiss_after")))
    counts = {"normal": 0, "warning": 0, "dismissal": 0}
    for sid, rows in _history(conn).items():
        sem_rows = [r for r in rows if r["semester_id"] == semester_id]
        if not sem_rows:
            continue
        before = [r for r in rows if r["start_date"] < sem["start_date"]]
        ev = evaluate(before, sem_rows, per_year)
        prev = last_standing(conn, sid, sem["start_date"])
        warned = bool(ev["reasons"])
        consecutive = ((prev["consecutive"] if prev and prev["result"] != "normal" else 0) + 1) if warned else 0
        result = "normal" if not warned else ("dismissal" if consecutive >= limit else "warning")
        conn.execute(
            "INSERT INTO academic_standings (student_id, semester_id, sem_gpa, cum_gpa, credits_registered, "
            "credits_failed, debt_credits, year_level, result, reasons, consecutive, decided_by) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(student_id, semester_id) DO UPDATE SET "
            "sem_gpa = excluded.sem_gpa, cum_gpa = excluded.cum_gpa, credits_registered = excluded.credits_registered, "
            "credits_failed = excluded.credits_failed, debt_credits = excluded.debt_credits, "
            "year_level = excluded.year_level, result = excluded.result, reasons = excluded.reasons, "
            "consecutive = excluded.consecutive, decided_by = excluded.decided_by, "
            "decided_at = datetime('now', 'localtime')",
            (sid, semester_id, ev["sem_gpa"], ev["cum_gpa"], ev["credits_registered"], ev["credits_failed"],
             ev["debt_credits"], ev["year_level"], result, json.dumps(ev["reasons"], ensure_ascii=False),
             consecutive, decided_by))
        counts[result] += 1
    return counts


def run_from(conn, semester_id, decided_by=None):
    """Xét học kỳ được chọn và xét lại các học kỳ sau đó đã từng xét (vì số lần cảnh báo liên tiếp thay đổi)."""
    sem = conn.execute("SELECT * FROM semesters WHERE id = ?", (semester_id,)).fetchone()
    later = conn.execute("SELECT DISTINCT sm.id FROM academic_standings a JOIN semesters sm ON sm.id = a.semester_id "
                         "WHERE sm.start_date > ? ORDER BY sm.start_date", (sem["start_date"],)).fetchall()
    counts = run_semester(conn, semester_id, decided_by)
    for r in later:
        run_semester(conn, r[0], decided_by)
    return counts


def gradable(conn, semester_id):
    """Học kỳ chỉ được xét khi mọi lớp học phần đã có đủ điểm tổng kết."""
    row = conn.execute("SELECT COUNT(*) AS n, SUM(e.total IS NULL) AS missing FROM enrollments e "
                       "JOIN sections se ON se.id = e.section_id WHERE se.semester_id = ?", (semester_id,)).fetchone()
    return bool(row["n"]) and not row["missing"], row["missing"] or 0


def decorate(row):
    d = dict(row)
    d["reasons"] = json.loads(d["reasons"] or "[]")
    d["result_label"], d["status"] = RESULT[d["result"]]
    return d


def standings(conn, where="1=1", params=()):
    rows = conn.execute(
        "SELECT a.*, s.student_code, s.full_name, cl.code AS class_code, sm.code AS semester "
        "FROM academic_standings a JOIN students s ON s.id = a.student_id JOIN classes cl ON cl.id = s.class_id "
        "JOIN semesters sm ON sm.id = a.semester_id WHERE " + where +
        " ORDER BY CASE a.result WHEN 'dismissal' THEN 0 WHEN 'warning' THEN 1 ELSE 2 END, a.cum_gpa", params)
    return [decorate(r) for r in rows.fetchall()]


def forecast(conn, rows, credits_per_year=None):
    """
    DỰ BÁO HỌC VỤ CUỐI KỲ NÀY bằng mô hình học máy: thay điểm tổng kết các môn đang học bằng điểm mô hình
    dự đoán rồi áp dụng đúng các điều kiện của quy chế. rows: kết quả predictor.pending_predictions().
    Trả về danh sách sinh viên có nguy cơ, nặng nhất trước.
    """
    per_year = credits_per_year or setting(conn, "credits_per_year")
    limit = max(1, min(2, setting(conn, "dismiss_after")))
    by_student = defaultdict(list)
    for r in rows:
        by_student[r["student_id"]].append(r)
    if not by_student:
        return []
    hist = _history(conn, list(by_student))
    out = []
    for sid, items in by_student.items():
        cur = conn.execute("SELECT start_date FROM semesters WHERE is_current = 1").fetchone()
        before = [h for h in hist.get(sid, []) if not cur or h["start_date"] < cur["start_date"]]
        sem_rows = []
        for r in items:
            p = r["pred"]
            sem_rows.append({"course_id": r.get("course_id") or r["course_code"], "credits": r["credits"],
                             "total": p["pred_total"], "gpa4": p["pred_gpa4"]})
        ev = evaluate(before, sem_rows, per_year)
        risky = [r for r in items if r["pred"]["risk"] in ("high", "critical", "impossible")]
        if not ev["reasons"] and not risky:
            continue
        prev = last_standing(conn, sid)
        warned = bool(ev["reasons"])
        consecutive = ((prev["consecutive"] if prev and prev["result"] != "normal" else 0) + 1) if warned else 0
        result = "normal" if not warned else ("dismissal" if consecutive >= limit else "warning")
        first = items[0]
        out.append({"student_id": sid, "student_code": first["student_code"], "full_name": first["full_name"],
                    "class_code": first["class_code"], "class_id": first["class_id"], "result": result,
                    "result_label": RESULT[result][0], "status": RESULT[result][1], "eval": ev,
                    "risky": risky, "prev": prev,
                    "expected_fail_credits": round(sum(r["credits"] * r["pred"]["fail_prob"] for r in items), 1)})
    order = {"dismissal": 0, "warning": 1, "normal": 2}
    out.sort(key=lambda d: (order[d["result"]], d["eval"]["sem_gpa"] if d["eval"]["sem_gpa"] is not None else 9))
    return out
