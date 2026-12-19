"""
LỊCH THI KẾT THÚC HỌC PHẦN

- Đợt thi: 2 tuần cuối học kỳ (core.timetable.exam_period), thứ 2 đến thứ 7, 4 ca mỗi ngày.
- Mỗi lớp học phần một ca thi, một phòng.
- Ràng buộc cứng: một sinh viên không có 2 môn thi cùng ca; một phòng không có 2 lớp cùng ca.
- Ràng buộc mềm: hạn chế sinh viên thi 2 môn trong cùng một ngày (chỉ nới khi không còn cách xếp khác).
- Sinh viên vắng quá số buổi cho phép (core.attendance) không đủ điều kiện dự thi.
Các hàm nhận `conn` để dùng được cả khi nạp dữ liệu mẫu.
"""
from collections import defaultdict
from datetime import timedelta

from .academics import period_time_text
from .timetable import date_label, exam_period, to_date

EXAM_SLOTS = [(1, 2), (3, 4), (7, 8), (9, 10)]
ROOMS = ["A101", "A102", "A103", "A201", "A202", "B101", "B102", "B203", "C301", "C302"]


def slot_label(start, end):
    for i, (s, e) in enumerate(EXAM_SLOTS, 1):
        if (s, e) == (start, end):
            return f"Ca {i}"
    return f"Tiết {start}-{end}"


def exam_days(sem):
    d1, d2 = exam_period(sem)
    out, d = [], d1
    while d <= d2:
        if d.weekday() < 6:          # bỏ Chủ nhật
            out.append(d)
        d += timedelta(days=1)
    return out


def _students_by_section(conn, semester_id):
    rows = conn.execute("SELECT e.section_id, e.student_id FROM enrollments e JOIN sections se "
                        "ON se.id = e.section_id WHERE se.semester_id = ?", (semester_id,)).fetchall()
    out = defaultdict(set)
    for r in rows:
        out[r["section_id"]].add(r["student_id"])
    return out


def _overlap(a1, a2, b1, b2):
    return a1 <= b2 and b1 <= a2


def check(conn, section_id, exam_date, start, end, room):
    """Các xung đột nếu xếp lớp học phần vào ca thi này (so với các ca thi khác đã xếp)."""
    sec = conn.execute("SELECT * FROM sections WHERE id = ?", (section_id,)).fetchone()
    msgs = []
    sem = conn.execute("SELECT * FROM semesters WHERE id = ?", (sec["semester_id"],)).fetchone()
    d1, d2 = exam_period(sem)
    if not d1 <= to_date(exam_date) <= d2:
        msgs.append(f"Ngày thi phải nằm trong đợt thi {d1:%d/%m/%Y} – {d2:%d/%m/%Y}.")
    students = _students_by_section(conn, sec["semester_id"])
    mine = students.get(section_id, set())
    others = conn.execute("SELECT ex.*, se.code FROM exams ex JOIN sections se ON se.id = ex.section_id "
                          "WHERE ex.exam_date = ? AND ex.section_id != ?", (exam_date, section_id)).fetchall()
    for o in others:
        if not _overlap(start, end, o["start_period"], o["end_period"]):
            continue
        if o["room"].lower() == room.lower():
            msgs.append(f"Phòng {room} đã có lớp {o['code']} thi cùng ca.")
        both = mine & students.get(o["section_id"], set())
        if both:
            msgs.append(f"{len(both)} sinh viên cũng thi lớp {o['code']} cùng ca.")
    return msgs


def arrange(conn, semester_id, replace=False):
    """Xếp tự động các lớp chưa có lịch thi (hoặc xếp lại toàn bộ nếu replace). Trả về (số lớp đã xếp, chưa xếp)."""
    sem = conn.execute("SELECT * FROM semesters WHERE id = ?", (semester_id,)).fetchone()
    days = exam_days(sem)
    if replace:
        conn.execute("DELETE FROM exams WHERE section_id IN (SELECT id FROM sections WHERE semester_id = ?)",
                     (semester_id,))
    students = _students_by_section(conn, semester_id)
    placed = conn.execute("SELECT ex.* FROM exams ex JOIN sections se ON se.id = ex.section_id "
                          "WHERE se.semester_id = ?", (semester_id,)).fetchall()
    slot_students = defaultdict(set)     # (ngày, ca) -> sinh viên
    day_students = defaultdict(set)      # ngày -> sinh viên
    rooms_used = defaultdict(set)        # (ngày, ca) -> phòng
    for p in placed:
        key = (p["exam_date"], p["start_period"])
        slot_students[key] |= students.get(p["section_id"], set())
        day_students[p["exam_date"]] |= students.get(p["section_id"], set())
        rooms_used[key].add(p["room"])
    done = {p["section_id"] for p in placed}
    todo = [r["id"] for r in conn.execute("SELECT id FROM sections WHERE semester_id = ? ORDER BY id",
                                          (semester_id,)).fetchall() if r["id"] not in done]
    todo.sort(key=lambda sid: -len(students.get(sid, ())))
    n_ok, failed = 0, []
    for i, sid in enumerate(todo):
        mine = students.get(sid, set())
        if not mine:
            continue
        spot = None
        for strict in (True, False):
            # bắt đầu từ các ngày khác nhau để rải đều lịch thi
            for k in range(len(days)):
                d = days[(i * 3 + k) % len(days)].isoformat()
                if strict and mine & day_students[d]:
                    continue
                for s, e in EXAM_SLOTS:
                    key = (d, s)
                    if mine & slot_students[key]:
                        continue
                    room = next((r for r in ROOMS if r not in rooms_used[key]), None)
                    if room:
                        spot = (d, s, e, room)
                        break
                if spot:
                    break
            if spot:
                break
        if not spot:
            failed.append(sid)
            continue
        d, s, e, room = spot
        conn.execute("INSERT INTO exams (section_id, exam_date, start_period, end_period, room) VALUES (?,?,?,?,?) "
                     "ON CONFLICT(section_id) DO UPDATE SET exam_date = excluded.exam_date, "
                     "start_period = excluded.start_period, end_period = excluded.end_period, room = excluded.room",
                     (sid, d, s, e, room))
        slot_students[(d, s)] |= mine
        day_students[d] |= mine
        rooms_used[(d, s)].add(room)
        n_ok += 1
    return n_ok, failed


EXAM_SQL = """
SELECT ex.*, se.code AS section_code, se.semester_id, se.teacher_id, c.name AS course_name, c.code AS course_code,
       c.credits, cl.code AS class_code, t.full_name AS teacher_name,
       (SELECT COUNT(*) FROM enrollments e WHERE e.section_id = se.id) AS n_students
FROM exams ex
JOIN sections se ON se.id = ex.section_id
JOIN courses c ON c.id = se.course_id
LEFT JOIN classes cl ON cl.id = se.class_id
LEFT JOIN teachers t ON t.id = se.teacher_id
"""


def decorate(r):
    d = dict(r)
    d["date"] = to_date(d["exam_date"])
    d["date_text"] = date_label(d["date"])
    d["slot"] = slot_label(d["start_period"], d["end_period"])
    d["time_text"] = period_time_text(d["start_period"], d["end_period"])
    return d


def list_exams(conn, where="1=1", params=()):
    rows = conn.execute(EXAM_SQL + " WHERE " + where + " ORDER BY ex.exam_date, ex.start_period, ex.room", params)
    return [decorate(r) for r in rows.fetchall()]
