"""
ĐIỂM DANH TỪNG BUỔI HỌC

- Buổi học lấy từ thời khóa biểu theo ngày (đã trừ buổi nghỉ, cộng buổi dạy bù) -> core.timetable.
- Trạng thái: có mặt, đi muộn, vắng có phép, vắng.
- Tỉ lệ vắng = (vắng + vắng có phép) / tổng số buổi của học phần. Vượt ngưỡng (mặc định 20%,
  Phòng đào tạo cấu hình) thì không đủ điều kiện dự thi.
- Gợi ý điểm chuyên cần = 10 x (buổi có mặt + nửa buổi đi muộn / vắng có phép) / số buổi đã điểm danh.
- Tỉ lệ vắng cũng là một đặc trưng của mô hình dự đoán (ai.predictor).
"""
from datetime import date

from . import timetable as tt
from .db import execute, int_setting, query

STATUS = {"present": "Có mặt", "late": "Đi muộn", "excused": "Vắng có phép", "absent": "Vắng"}


def semester_of(section):
    return query("SELECT * FROM semesters WHERE id = ?", (section["semester_id"],), one=True)


def planned_sessions(section):
    """Tất cả buổi học thực tế của lớp học phần trong học kỳ (không tính buổi nghỉ)."""
    sem = semester_of(section)
    return [s for s in tt.sessions_between(tt.to_date(sem["start_date"]), tt.to_date(sem["end_date"]),
                                           "se.id = ?", (section["id"],)) if s["status"] != "cancelled"]


def held_sessions(section, until=None):
    until = until or date.today()
    taken = {(r["session_date"], r["start_period"]): r for r in
             query("SELECT s.*, (SELECT COUNT(*) FROM attendance_records r WHERE r.session_id = s.id) AS n "
                   "FROM attendance_sessions s WHERE s.section_id = ?", (section["id"],))}
    out = []
    for s in planned_sessions(section):
        if s["date"] <= until:
            t = taken.get((s["date"].isoformat(), s["start_period"]))
            out.append(dict(s, taken=bool(t), session_id=t["id"] if t else None))
    return out


def stats(where="1=1", params=()):
    """{enrollment_id: {taken, absent, excused, late}} tổng hợp từ bảng điểm danh."""
    rows = query("SELECT r.enrollment_id AS eid, COUNT(*) AS n, SUM(r.status = 'absent') AS a, "
                 "SUM(r.status = 'excused') AS e, SUM(r.status = 'late') AS l FROM attendance_records r "
                 "JOIN attendance_sessions s ON s.id = r.session_id WHERE " + where +
                 " GROUP BY r.enrollment_id", params)
    return {r["eid"]: {"taken": r["n"], "absent": r["a"], "excused": r["e"], "late": r["l"]} for r in rows}


def suggested_score(st):
    if not st or not st["taken"]:
        return None
    good = st["taken"] - st["absent"] - 0.5 * st["excused"] - 0.5 * st["late"]
    return max(0.0, min(10.0, round(10 * good / st["taken"] * 2) / 2))


def summarize(st, planned):
    """Tóm tắt chuyên cần một sinh viên trong một học phần."""
    st = st or {"taken": 0, "absent": 0, "excused": 0, "late": 0}
    missed = st["absent"] + st["excused"]
    limit = int_setting("max_absence_pct")
    pct = round(100 * missed / planned) if planned else 0
    allowed = int(planned * limit / 100) if planned else 0
    return dict(st, missed=missed, planned=planned, pct=pct, limit=limit, allowed=allowed,
                banned=bool(planned) and missed > allowed,
                near=bool(planned) and missed == allowed and missed > 0,
                score=suggested_score(st))


def section_summary(section):
    planned = len(planned_sessions(section))
    st = stats("s.section_id = ?", (section["id"],))
    return {eid: summarize(st.get(eid), planned) for eid in
            [r["id"] for r in query("SELECT id FROM enrollments WHERE section_id = ?", (section["id"],))]}, planned


def student_summary(student_id, semester_id):
    """{enrollment_id: tóm tắt} cho các học phần của sinh viên trong học kỳ."""
    rows = query("SELECT e.id, se.id AS section_id, se.semester_id FROM enrollments e JOIN sections se "
                 "ON se.id = e.section_id WHERE e.student_id = ? AND se.semester_id = ?", (student_id, semester_id))
    if not rows:
        return {}
    st = stats("r.enrollment_id IN (" + ",".join("?" * len(rows)) + ")", tuple(r["id"] for r in rows))
    out = {}
    for r in rows:
        sec = {"id": r["section_id"], "semester_id": r["semester_id"]}
        out[r["id"]] = summarize(st.get(r["id"]), len(planned_sessions(sec)))
    return out


def save(section, session, statuses, user_id):
    """Ghi điểm danh một buổi. statuses: {enrollment_id: status}."""
    row = query("SELECT id FROM attendance_sessions WHERE section_id = ? AND session_date = ? AND start_period = ?",
                (section["id"], session["date"].isoformat(), session["start_period"]), one=True)
    if row:
        sid = row["id"]
        execute("UPDATE attendance_sessions SET taken_by = ?, taken_at = datetime('now','localtime') WHERE id = ?",
                (user_id, sid))
    else:
        sid = execute("INSERT INTO attendance_sessions (section_id, session_date, start_period, end_period, taken_by) "
                      "VALUES (?,?,?,?,?)", (section["id"], session["date"].isoformat(), session["start_period"],
                                             session["end_period"], user_id))
    for eid, status in statuses.items():
        execute("INSERT INTO attendance_records (session_id, enrollment_id, status) VALUES (?,?,?) "
                "ON CONFLICT(session_id, enrollment_id) DO UPDATE SET status = excluded.status", (sid, eid, status))
    return sid


def records_for(session_id):
    return {r["enrollment_id"]: r["status"] for r in
            query("SELECT enrollment_id, status FROM attendance_records WHERE session_id = ?", (session_id,))}


def current_flags():
    """{enrollment_id: tóm tắt} của các môn học kỳ hiện tại đã vắng quá hoặc chạm giới hạn."""
    out = {}
    secs = query("SELECT se.id, se.semester_id FROM sections se JOIN semesters sm ON sm.id = se.semester_id "
                 "WHERE sm.is_current = 1")
    if not secs:
        return out
    st = stats("s.section_id IN (" + ",".join("?" * len(secs)) + ")", tuple(s["id"] for s in secs))
    planned = {s["id"]: len(planned_sessions(s)) for s in secs}
    for r in query("SELECT e.id, e.section_id FROM enrollments e JOIN sections se ON se.id = e.section_id "
                   "JOIN semesters sm ON sm.id = se.semester_id WHERE sm.is_current = 1"):
        sm = summarize(st.get(r["id"]), planned[r["section_id"]])
        if sm["banned"] or sm["near"]:
            out[r["id"]] = sm
    return out
