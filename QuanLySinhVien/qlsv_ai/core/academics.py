"""
Nghiệp vụ học vụ dùng chung cho cả 3 vai trò: học kỳ, bảng điểm, GPA, lịch học, quyền xem.
"""
from collections import OrderedDict
from datetime import date, datetime, timedelta

from flask import g

from . import grading
from .db import query

WEEKDAYS = {2: "Thứ 2", 3: "Thứ 3", 4: "Thứ 4", 5: "Thứ 5", 6: "Thứ 6", 7: "Thứ 7", 8: "Chủ nhật"}
PERIOD_STARTS = ["07:00", "07:50", "08:40", "09:30", "10:20", "11:10",
                 "13:00", "13:50", "14:40", "15:30", "16:20", "17:10"]
PERIOD_MINUTES = 45
GENDERS = ["Nam", "Nữ", "Khác"]
STUDENT_STATUSES = ["Đang học", "Bảo lưu", "Thôi học", "Tốt nghiệp"]
GRADE_STATUS = {"open": "Đang nhập điểm", "submitted": "Đã nộp, chờ duyệt", "locked": "Đã khóa"}
ALERT_STATUS = {"new": "Mới", "in_progress": "Đang xử lý", "resolved": "Đã xử lý"}


# ----------------------------------------------------------------------------
# HỌC KỲ
# ----------------------------------------------------------------------------
def all_semesters():
    return query("SELECT * FROM semesters ORDER BY start_date DESC")


def current_semester():
    if "cur_sem" not in g:
        g.cur_sem = (query("SELECT * FROM semesters WHERE is_current = 1", one=True)
                     or query("SELECT * FROM semesters ORDER BY start_date DESC LIMIT 1", one=True))
    return g.cur_sem


def semester_code_for(d):
    """Mã học kỳ theo quy ước: HK1 từ tháng 8 đến tháng 1, HK2 từ tháng 2 đến tháng 7."""
    start = d.year if d.month >= 8 else d.year - 1
    term = 1 if (d.month >= 8 or d.month == 1) else 2
    return f"HK{term} {start}-{start + 1}"


# ----------------------------------------------------------------------------
# LỊCH HỌC
# ----------------------------------------------------------------------------
def period_time_text(start, end):
    s = datetime.strptime(PERIOD_STARTS[start - 1], "%H:%M")
    e = datetime.strptime(PERIOD_STARTS[end - 1], "%H:%M") + timedelta(minutes=PERIOD_MINUTES)
    return f"{s:%H:%M}–{e:%H:%M}"


def today_weekday(d=None):
    return (d or date.today()).weekday() + 2


SCHEDULE_SQL = """
SELECT sc.*, se.code AS section_code, se.class_id, se.teacher_id, se.semester_id,
       c.id AS course_id, c.code AS course_code, c.name AS course_name,
       t.full_name AS teacher_name, t.degree AS teacher_degree, cl.code AS class_code
FROM schedule sc
JOIN sections se ON se.id = sc.section_id
JOIN courses c ON c.id = se.course_id
LEFT JOIN teachers t ON t.id = se.teacher_id
LEFT JOIN classes cl ON cl.id = se.class_id
"""


def schedule_rows(where, params):
    rows = query(SCHEDULE_SQL + " WHERE " + where + " ORDER BY sc.weekday, sc.start_period", params)
    out = []
    for r in rows:
        d = dict(r)
        d["time_text"] = period_time_text(d["start_period"], d["end_period"])
        d["teacher_label"] = teacher_label(d.get("teacher_degree"), d.get("teacher_name"))
        out.append(d)
    return out


def teacher_label(degree, name):
    if not name:
        return "Chưa phân công"
    return f"{degree} {name}" if degree else name


def build_timetable(entries):
    days = [2, 3, 4, 5, 6, 7] + ([8] if any(e["weekday"] == 8 for e in entries) else [])
    cells = {}
    for e in entries:
        cells[(e["start_period"], e["weekday"])] = {"entry": e,
                                                    "span": e["end_period"] - e["start_period"] + 1}
        for p in range(e["start_period"] + 1, e["end_period"] + 1):
            cells[(p, e["weekday"])] = "skip"
    return {"days": days, "periods": list(range(1, 13)), "cells": cells}


def student_schedule(student_id, semester_id):
    return schedule_rows("se.semester_id = ? AND se.id IN "
                         "(SELECT section_id FROM enrollments WHERE student_id = ?)",
                         (semester_id, student_id))


def teacher_schedule(teacher_id, semester_id):
    return schedule_rows("se.semester_id = ? AND se.teacher_id = ?", (semester_id, teacher_id))


def find_conflicts(section, weekday, start, end, room, ignore_id=None):
    """Kiểm tra trùng lịch theo phòng, giảng viên và lớp sinh hoạt (kể cả giao nhau một phần)."""
    rows = query(SCHEDULE_SQL + " WHERE se.semester_id = ? AND sc.weekday = ? "
                 "AND sc.start_period <= ? AND sc.end_period >= ? AND sc.id IS NOT ?",
                 (section["semester_id"], weekday, end, start, ignore_id))
    msgs = []
    when = f"{WEEKDAYS[weekday]}, tiết {start}-{end}"
    for r in rows:
        if r["room"].lower() == room.lower():
            msgs.append(f"Phòng {room} đã có lớp {r['section_code']} ({when}).")
        if section["teacher_id"] and r["teacher_id"] == section["teacher_id"]:
            msgs.append(f"Giảng viên đã dạy lớp {r['section_code']} vào {when}.")
        if section["class_id"] and r["class_id"] == section["class_id"] and r["section_id"] != section["id"]:
            msgs.append(f"Lớp {r['class_code']} đã học {r['course_name']} vào {when}.")
    return msgs


# ----------------------------------------------------------------------------
# BẢNG ĐIỂM & PHÂN TÍCH HỌC TẬP
# ----------------------------------------------------------------------------
RECORD_SQL = """
SELECT e.*, se.code AS section_code, se.semester_id, se.grade_status, se.teacher_id,
       c.id AS course_id, c.code AS course_code, c.name AS course_name, c.credits,
       sm.code AS semester, sm.start_date, sm.is_current,
       t.full_name AS teacher_name, t.degree AS teacher_degree
FROM enrollments e
JOIN sections se ON se.id = e.section_id
JOIN courses c ON c.id = se.course_id
JOIN semesters sm ON sm.id = se.semester_id
LEFT JOIN teachers t ON t.id = se.teacher_id
"""


def student_profile(student_id):
    return query("SELECT s.*, c.code AS class_code, c.major, c.cohort, c.advisor_id, "
                 "t.full_name AS advisor_name, t.degree AS advisor_degree, t.email AS advisor_email, "
                 "u.username, u.active AS account_active "
                 "FROM students s JOIN classes c ON c.id = s.class_id "
                 "LEFT JOIN teachers t ON t.id = c.advisor_id "
                 "LEFT JOIN users u ON u.id = s.user_id WHERE s.id = ?", (student_id,), one=True)


def student_insight(student_id, with_ai=True):
    student = student_profile(student_id)
    if student is None:
        return None
    rows = [dict(r) for r in query(RECORD_SQL + " WHERE e.student_id = ? "
                                   "ORDER BY sm.start_date, c.name", (student_id,))]
    semesters = OrderedDict()
    done, pending, upcoming = [], [], []
    today = date.today().isoformat()
    for r in rows:
        if r["total"] is None and not r["is_current"] and r["start_date"] > today:
            upcoming.append(r)           # đăng ký học kỳ sau: chưa học, không tính vào dự báo kỳ này
            continue
        semesters.setdefault(r["semester"], []).append(r)
        if r["total"] is None:
            r["plan"] = grading.required_scores(r["attendance"], r["midterm"], r["final"])
            pending.append(r)
        else:
            done.append(r)

    # GPA tích lũy lấy lần học có điểm cao nhất của mỗi môn
    best = {}
    for r in done:
        b = best.get(r["course_id"])
        if b is None or r["total"] > b["total"]:
            best[r["course_id"]] = r
    best_rows = list(best.values())
    done_credits = sum(r["credits"] for r in best_rows)
    done_points = sum(r["gpa4"] * r["credits"] for r in best_rows)
    cumulative = grading.weighted_gpa((r["gpa4"], r["credits"]) for r in best_rows)
    sem_gpa = OrderedDict()
    for sem, items in semesters.items():
        sem_gpa[sem] = grading.weighted_gpa((i["gpa4"], i["credits"]) for i in items if i["total"] is not None)
    pending_credits = sum(r["credits"] for r in pending)

    ins = {
        "student": student, "semesters": semesters, "sem_gpa": sem_gpa,
        "trend": [(s, v) for s, v in sem_gpa.items() if v is not None],
        "cumulative": cumulative, "classification": grading.classify(cumulative),
        "credits_done": done_credits,
        "credits_passed": sum(r["credits"] for r in best_rows if r["total"] >= grading.PASS_SCORE),
        "failed": [r for r in best_rows if r["total"] < grading.PASS_SCORE],
        "pending": pending, "pending_credits": pending_credits, "upcoming": upcoming,
        "projection": grading.gpa_targets(done_points, done_credits, pending_credits),
        "done_points": done_points, "forecast": None, "ai_engine": None,
    }
    if with_ai and pending:
        from ai import predictor
        preds, engine = predictor.predict_for_ids([r["id"] for r in pending])
        ins["ai_engine"] = engine
        for r in pending:
            r["pred"] = preds.get(r["id"])
        ins["pending"].sort(key=lambda r: -(r["pred"]["fail_prob"] if r.get("pred") else 0))
        ins["forecast"] = forecast(done_points, done_credits, pending)
    return ins


def forecast(done_points, done_credits, pending):
    """GPA học kỳ và GPA tích lũy dự kiến nếu các môn đang học đạt đúng điểm AI dự đoán."""
    items = [(r["pred"]["pred_gpa4"], r["credits"]) for r in pending if r.get("pred")]
    if not items:
        return None
    sem = grading.weighted_gpa(items)
    pts = done_points + sum(g * c for g, c in items)
    cred = done_credits + sum(c for _, c in items)
    cum = round(pts / cred, 2) if cred else None
    at_risk = [r for r in pending if r.get("pred") and r["pred"]["risk"] in ("high", "critical", "impossible")]
    return {"sem_gpa": sem, "cum_gpa": cum, "classification": grading.classify(cum),
            "at_risk": len(at_risk), "expected_fails": round(sum(r["pred"]["fail_prob"] for r in pending
                                                                  if r.get("pred")), 1)}


# ----------------------------------------------------------------------------
# LỚP HỌC PHẦN
# ----------------------------------------------------------------------------
SECTION_SQL = """
SELECT se.*, c.code AS course_code, c.name AS course_name, c.credits,
       sm.code AS semester, sm.is_current, t.full_name AS teacher_name, t.degree AS teacher_degree,
       cl.code AS class_code,
       (SELECT COUNT(*) FROM enrollments e WHERE e.section_id = se.id) AS n_students,
       (SELECT COUNT(*) FROM enrollments e WHERE e.section_id = se.id AND e.midterm IS NOT NULL) AS n_mid,
       (SELECT COUNT(*) FROM enrollments e WHERE e.section_id = se.id AND e.total IS NOT NULL) AS n_done
FROM sections se
JOIN courses c ON c.id = se.course_id
JOIN semesters sm ON sm.id = se.semester_id
LEFT JOIN teachers t ON t.id = se.teacher_id
LEFT JOIN classes cl ON cl.id = se.class_id
"""


def get_section(section_id):
    return query(SECTION_SQL + " WHERE se.id = ?", (section_id,), one=True)


def section_roster(section_id):
    return [dict(r) for r in query(
        "SELECT e.*, s.student_code, s.full_name, s.id AS sid, cl.code AS class_code "
        "FROM enrollments e JOIN students s ON s.id = e.student_id "
        "JOIN classes cl ON cl.id = s.class_id WHERE e.section_id = ? "
        "ORDER BY s.full_name COLLATE NOCASE, s.student_code", (section_id,))]


def apply_grade(att, mid, fin):
    """Tính tổng kết khi đủ 3 cột; thiếu cột thì để trống (môn đang học)."""
    if None in (att, mid, fin):
        return None, None, None
    total = grading.calc_total(att, mid, fin)
    letter, gpa4 = grading.to_letter(total)
    return total, letter, gpa4


def parse_score(raw, label, errors):
    raw = (raw or "").strip()
    if raw == "":
        return None
    try:
        v = float(raw.replace(",", "."))
    except ValueError:
        errors.append(f"{label}: '{raw}' không phải là số.")
        return None
    if not 0 <= v <= 10:
        errors.append(f"{label}: điểm phải trong khoảng 0–10.")
        return None
    return round(v, 2)


# ----------------------------------------------------------------------------
# QUYỀN XEM CỦA GIẢNG VIÊN
# ----------------------------------------------------------------------------
def teacher_can_view_student(teacher_id, student_id):
    """Giảng viên xem được sinh viên thuộc lớp mình dạy hoặc lớp mình làm cố vấn."""
    return bool(query(
        "SELECT 1 FROM enrollments e JOIN sections se ON se.id = e.section_id "
        "WHERE e.student_id = ? AND se.teacher_id = ? "
        "UNION SELECT 1 FROM students s JOIN classes c ON c.id = s.class_id "
        "WHERE s.id = ? AND c.advisor_id = ?", (student_id, teacher_id, student_id, teacher_id), one=True))


def is_advisor_of(teacher_id, student_id):
    return bool(query("SELECT 1 FROM students s JOIN classes c ON c.id = s.class_id "
                      "WHERE s.id = ? AND c.advisor_id = ?", (student_id, teacher_id), one=True))


def visible_announcements(user, student=None, teacher=None, limit=20):
    """Thông báo mà người dùng được xem theo đối tượng nhận."""
    aud = ["'all'"]
    params = []
    if user["role"] == "student" and student:
        aud += ["'student'", "?"]
        params.append(f"class:{student['class_id']}")
        sec = [f"section:{r['section_id']}" for r in query(
            "SELECT section_id FROM enrollments WHERE student_id = ?", (student["id"],))]
    elif user["role"] == "teacher":
        aud.append("'teacher'")
        sec = [f"section:{r['id']}" for r in query("SELECT id FROM sections WHERE teacher_id = ?",
                                                    (teacher["id"],))] if teacher else []
    else:
        aud += ["'student'", "'teacher'"]
        sec = []
    where = "a.audience IN (" + ",".join(aud) + ")"
    if sec:
        where += " OR a.audience IN (" + ",".join("?" * len(sec)) + ")"
        params += sec
    if user["role"] == "admin":
        where = "1=1"
        params = []
    if user["role"] == "teacher":
        where += " OR a.author_id = ?"
        params.append(user["id"])
    return query("SELECT a.*, u.full_name AS author_name, u.role AS author_role FROM announcements a "
                 "LEFT JOIN users u ON u.id = a.author_id WHERE " + where +
                 " ORDER BY a.pinned DESC, a.created_at DESC LIMIT ?", (*params, limit))
