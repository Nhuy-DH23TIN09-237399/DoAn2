"""
ĐĂNG KÝ HỌC PHẦN

Phòng đào tạo mở đợt đăng ký cho một học kỳ (semesters.reg_open .. reg_close). Trong đợt, sinh viên
đăng ký / hủy lớp học phần. Hệ thống kiểm tra:
  - còn chỗ (sĩ số tối đa của lớp học phần),
  - không trùng lịch với lớp đã đăng ký,
  - chưa đăng ký môn đó trong học kỳ, chưa học đạt môn đó,
  - tổng tín chỉ không vượt mức tối đa (mức thấp hơn nếu đang bị cảnh báo học tập). Mức tối thiểu chỉ nhắc,
    vì sinh viên đăng ký dần trong đợt.
Mô hình học máy dự báo điểm và khả năng rớt cho từng môn TRƯỚC khi đăng ký (ai.predictor.predict_hypothetical).
"""
from datetime import date

from . import grading
from .academics import WEEKDAYS, period_time_text, teacher_label
from .db import execute, int_setting, query
from .standing import RESULT


def window(sem, today=None):
    today = today or date.today()
    if not sem or not sem["reg_open"] or not sem["reg_close"]:
        return "none"
    if today < date.fromisoformat(sem["reg_open"]):
        return "upcoming"
    if today > date.fromisoformat(sem["reg_close"]):
        return "closed"
    return "open"


def registration_semester(today=None):
    """Học kỳ có đợt đăng ký đang mở; nếu không có thì đợt sắp mở / gần nhất."""
    rows = query("SELECT * FROM semesters WHERE reg_open IS NOT NULL ORDER BY start_date DESC")
    for state in ("open", "upcoming"):
        for r in rows:
            if window(r, today) == state:
                return r
    return rows[0] if rows else None


OFFER_SQL = """
SELECT se.*, c.code AS course_code, c.name AS course_name, c.credits, c.category,
       t.full_name AS teacher_name, t.degree AS teacher_degree, cl.code AS class_code,
       (SELECT COUNT(*) FROM enrollments e WHERE e.section_id = se.id) AS n_students
FROM sections se
JOIN courses c ON c.id = se.course_id
LEFT JOIN teachers t ON t.id = se.teacher_id
LEFT JOIN classes cl ON cl.id = se.class_id
WHERE se.semester_id = ?
ORDER BY c.code, se.code
"""


def offerings(semester_id):
    rows = [dict(r) for r in query(OFFER_SQL, (semester_id,))]
    slots = {}
    for s in query("SELECT sc.* FROM schedule sc JOIN sections se ON se.id = sc.section_id WHERE se.semester_id = ? "
                   "ORDER BY sc.weekday, sc.start_period", (semester_id,)):
        slots.setdefault(s["section_id"], []).append(dict(s))
    for r in rows:
        r["slots"] = slots.get(r["id"], [])
        r["slot_text"] = "; ".join(f"{WEEKDAYS[s['weekday']]}, tiết {s['start_period']}-{s['end_period']} "
                                   f"({period_time_text(s['start_period'], s['end_period'])}), phòng {s['room']}"
                                   for s in r["slots"]) or "Chưa xếp lịch"
        r["teacher_label"] = teacher_label(r["teacher_degree"], r["teacher_name"])
        r["full"] = r["n_students"] >= r["capacity"]
    return rows


def history(student_id):
    """{course_id: điểm tổng kết cao nhất} các môn đã có điểm."""
    best = {}
    for r in query("SELECT se.course_id, e.total FROM enrollments e JOIN sections se ON se.id = e.section_id "
                   "WHERE e.student_id = ? AND e.total IS NOT NULL", (student_id,)):
        best[r["course_id"]] = max(best.get(r["course_id"], -1), r["total"])
    return best


def latest_standing(student_id):
    row = query("SELECT a.result, sm.code AS semester FROM academic_standings a JOIN semesters sm "
                "ON sm.id = a.semester_id WHERE a.student_id = ? ORDER BY sm.start_date DESC LIMIT 1",
                (student_id,), one=True)
    return dict(row, label=RESULT[row["result"]][0]) if row else None


def limits(student_id):
    standing = latest_standing(student_id)
    warned = bool(standing and standing["result"] != "normal")
    return {"min": int_setting("credits_min"),
            "max": int_setting("credits_max_warned") if warned else int_setting("credits_max"),
            "warned": warned, "standing": standing}


def registered(student_id, semester_id):
    return [dict(r) for r in query(
        "SELECT e.id AS enrollment_id, se.id, se.course_id, c.code AS course_code, c.name AS course_name, c.credits, "
        "se.code AS section_code FROM enrollments e JOIN sections se ON se.id = e.section_id "
        "JOIN courses c ON c.id = se.course_id WHERE e.student_id = ? AND se.semester_id = ? ORDER BY c.code",
        (student_id, semester_id))]


def _clash(a_slots, b_slots):
    for a in a_slots:
        for b in b_slots:
            if a["weekday"] == b["weekday"] and a["start_period"] <= b["end_period"] \
                    and b["start_period"] <= a["end_period"]:
                return a
    return None


def check(student_id, offer, offers_by_id, mine, lim, best):
    """Lý do không thể đăng ký lớp học phần `offer` (rỗng = đăng ký được)."""
    errs = []
    if any(m["course_id"] == offer["course_id"] for m in mine):
        errs.append("Đã đăng ký môn này trong học kỳ.")
    if best.get(offer["course_id"], -1) >= grading.PASS_SCORE:
        errs.append("Đã học đạt môn này.")
    if offer["full"]:
        errs.append("Lớp đã đủ sĩ số.")
    credits = sum(m["credits"] for m in mine)
    if credits + offer["credits"] > lim["max"]:
        errs.append(f"Vượt quá {lim['max']} tín chỉ tối đa"
                    + (" (đang bị cảnh báo học tập)" if lim["warned"] else "") + ".")
    for m in mine:
        other = offers_by_id.get(m["id"])
        if other and _clash(offer["slots"], other["slots"]):
            errs.append(f"Trùng lịch với {other['course_name']} ({other['code']}).")
    return errs


def register(student_id, section_id):
    return execute("INSERT INTO enrollments (section_id, student_id) VALUES (?,?)", (section_id, student_id))


def drop(student_id, section_id):
    row = query("SELECT e.id, e.attendance, e.midterm, e.final FROM enrollments e WHERE e.student_id = ? "
                "AND e.section_id = ?", (student_id, section_id), one=True)
    if not row or any(row[k] is not None for k in ("attendance", "midterm", "final")):
        return False
    execute("DELETE FROM enrollments WHERE id = ?", (row["id"],))
    return True


def stats(semester_id):
    """Thống kê cho Phòng đào tạo: số sinh viên theo khối lượng đăng ký."""
    lo = int_setting("credits_min")
    rows = query("SELECT s.id, s.student_code, s.full_name, cl.code AS class_code, "
                 "COALESCE((SELECT SUM(c.credits) FROM enrollments e JOIN sections se ON se.id = e.section_id "
                 "JOIN courses c ON c.id = se.course_id WHERE e.student_id = s.id AND se.semester_id = ?), 0) AS credits "
                 "FROM students s JOIN classes cl ON cl.id = s.class_id JOIN users u ON u.id = s.user_id "
                 "WHERE u.active = 1 ORDER BY credits, s.student_code", (semester_id,))
    rows = [dict(r) for r in rows]
    return {"none": [r for r in rows if r["credits"] == 0], "below": [r for r in rows if 0 < r["credits"] < lo],
            "ok": sum(1 for r in rows if r["credits"] >= lo), "total": len(rows)}
