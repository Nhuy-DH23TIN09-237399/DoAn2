"""
LỊCH HỌC THEO NGÀY: áp dụng các thay đổi lên thời khóa biểu cố định.

Thời khóa biểu cố định (bảng schedule) lặp lại mỗi tuần trong học kỳ. Khi giảng viên vắng,
Phòng đào tạo ghi một thay đổi cho đúng buổi (ngày) bị ảnh hưởng (bảng schedule_changes):
  - substitute : dạy thay, cùng giờ cùng phòng, đổi giảng viên
  - cancel     : nghỉ; nếu có makeup_* thì là nghỉ và dạy bù vào ngày/tiết/phòng khác
Mọi trang lịch (tuần, hôm nay, ngày mai) và kiểm tra trùng lịch đều đi qua module này.
"""
from datetime import date, datetime, timedelta

from .academics import WEEKDAYS, period_time_text, schedule_rows, teacher_label
from .db import query

STATUS_LABEL = {"normal": "", "substitute": "Dạy thay", "cancelled": "Nghỉ", "makeup": "Dạy bù",
                "substitute_in": "Dạy thay"}


def to_date(v):
    if isinstance(v, date):
        return v
    return datetime.strptime(v, "%Y-%m-%d").date()


EXAM_DAYS = 14   # hai tuần cuối học kỳ dành cho thi kết thúc học phần, không xếp buổi học


def teach_end(sem):
    """Ngày học cuối cùng của học kỳ (sau đó là đợt thi)."""
    start, end = to_date(sem["start_date"]), to_date(sem["end_date"])
    return max(start, end - timedelta(days=EXAM_DAYS))


def exam_period(sem):
    return teach_end(sem) + timedelta(days=1), to_date(sem["end_date"])


def weekday_of(d):
    return d.weekday() + 2


def date_label(d):
    return f"{WEEKDAYS[weekday_of(d)]}, {d:%d/%m/%Y}"


# ----------------------------------------------------------------------------
# TUẦN HỌC
# ----------------------------------------------------------------------------
def semester_weeks(sem):
    start, end = to_date(sem["start_date"]), to_date(sem["end_date"])
    monday = start - timedelta(days=start.weekday())
    weeks, n = [], 1
    while monday <= end:
        weeks.append({"no": n, "start": monday, "end": monday + timedelta(days=6)})
        monday += timedelta(days=7)
        n += 1
    return weeks


def pick_week(sem, week_no=None, today=None):
    weeks = semester_weeks(sem)
    if not weeks:
        return [], None
    if week_no:
        for w in weeks:
            if w["no"] == week_no:
                return weeks, w
    today = today or date.today()
    for w in weeks:
        if w["start"] <= today <= w["end"]:
            return weeks, w
    return weeks, (weeks[0] if today < weeks[0]["start"] else weeks[-1])


def slot_dates(weekday, sem, from_date=None):
    """Các ngày trong học kỳ rơi vào thứ `weekday` (từ from_date trở đi)."""
    start, end = to_date(sem["start_date"]), teach_end(sem)
    d = max(start, from_date or start)
    d += timedelta(days=(weekday - weekday_of(d)) % 7)
    out = []
    while d <= end:
        out.append(d)
        d += timedelta(days=7)
    return out


# ----------------------------------------------------------------------------
# THAY ĐỔI
# ----------------------------------------------------------------------------
CHANGE_SQL = """
SELECT ch.*, sc.section_id, sc.weekday, sc.start_period, sc.end_period, sc.room,
       se.code AS section_code, se.teacher_id, se.class_id, se.semester_id,
       c.id AS course_id, c.name AS course_name, cl.code AS class_code,
       t.full_name AS teacher_name, t.degree AS teacher_degree,
       st.full_name AS sub_name, st.degree AS sub_degree, u.full_name AS creator
FROM schedule_changes ch
JOIN schedule sc ON sc.id = ch.schedule_id
JOIN sections se ON se.id = sc.section_id
JOIN courses c ON c.id = se.course_id
LEFT JOIN classes cl ON cl.id = se.class_id
LEFT JOIN teachers t ON t.id = se.teacher_id
LEFT JOIN teachers st ON st.id = ch.substitute_id
LEFT JOIN users u ON u.id = ch.created_by
"""


def _annotate(c):
    c["date"] = to_date(c["original_date"])
    c["time_text"] = period_time_text(c["start_period"], c["end_period"])
    c["teacher_label"] = teacher_label(c["teacher_degree"], c["teacher_name"])
    c["sub_label"] = teacher_label(c["sub_degree"], c["sub_name"]) if c["substitute_id"] else None
    c["has_makeup"] = bool(c["makeup_date"])
    if c["has_makeup"]:
        c["makeup"] = to_date(c["makeup_date"])
        c["makeup_time_text"] = period_time_text(c["makeup_start"], c["makeup_end"])
    if c["kind"] == "substitute":
        c["kind_label"] = "Dạy thay"
    elif c["has_makeup"]:
        c["kind_label"] = "Nghỉ, có dạy bù"
    else:
        c["kind_label"] = "Nghỉ, chưa xếp bù"
    return c


def changes(where="1=1", params=()):
    rows = query(CHANGE_SQL + " WHERE " + where + " ORDER BY ch.original_date, sc.start_period", params)
    return [_annotate(dict(r)) for r in rows]


# ----------------------------------------------------------------------------
# BUỔI HỌC THỰC TẾ THEO NGÀY
# ----------------------------------------------------------------------------
def _semester_bounds():
    return {r["id"]: (to_date(r["start_date"]), teach_end(r))
            for r in query("SELECT id, start_date, end_date FROM semesters")}


def sessions_between(d1, d2, where="1=1", params=(), include_cancelled=True):
    """
    Các buổi học thực tế trong [d1, d2] của những lớp học phần thỏa `where` (lọc trên se.*).
    Mỗi buổi có: date, status (normal|substitute|cancelled|makeup), effective_teacher_id, change.
    """
    entries = schedule_rows(where, params)
    if not entries:
        return []
    bounds = _semester_bounds()
    ids = [e["id"] for e in entries]
    marks = ",".join("?" * len(ids))
    chg = changes(f"ch.schedule_id IN ({marks}) AND (ch.original_date BETWEEN ? AND ? "
                  f"OR ch.makeup_date BETWEEN ? AND ?)", (*ids, d1.isoformat(), d2.isoformat(),
                                                         d1.isoformat(), d2.isoformat()))
    by_slot = {(c["schedule_id"], c["original_date"]): c for c in chg}
    by_id = {e["id"]: e for e in entries}
    out = []
    d = d1
    while d <= d2:
        wd = weekday_of(d)
        for e in entries:
            lo, hi = bounds.get(e["semester_id"], (None, None))
            if e["weekday"] != wd or lo is None or not lo <= d <= hi:
                continue
            s = dict(e, date=d, status="normal", effective_teacher_id=e["teacher_id"], change=None)
            c = by_slot.get((e["id"], d.isoformat()))
            if c:
                s["change"] = c
                if c["kind"] == "substitute":
                    s.update(status="substitute", effective_teacher_id=c["substitute_id"],
                             teacher_label=c["sub_label"])
                else:
                    s["status"] = "cancelled"
            if s["status"] != "cancelled" or include_cancelled:
                out.append(s)
        d += timedelta(days=1)
    for c in chg:
        if c["has_makeup"] and d1 <= c["makeup"] <= d2:
            e = by_id[c["schedule_id"]]
            out.append(dict(e, date=c["makeup"], weekday=weekday_of(c["makeup"]), start_period=c["makeup_start"],
                            end_period=c["makeup_end"], room=c["makeup_room"], status="makeup",
                            time_text=c["makeup_time_text"], effective_teacher_id=e["teacher_id"], change=c))
    out.sort(key=lambda s: (s["date"], s["start_period"], s["status"] == "cancelled"))
    return out


def teacher_sessions(teacher_id, d1, d2):
    """Buổi dạy của giảng viên: lớp mình phụ trách + các buổi được phân công dạy thay."""
    own = sessions_between(d1, d2, "se.teacher_id = ?", (teacher_id,))
    subs = []
    for c in changes("ch.substitute_id = ? AND ch.original_date BETWEEN ? AND ?",
                     (teacher_id, d1.isoformat(), d2.isoformat())):
        e = schedule_rows("sc.id = ?", (c["schedule_id"],))
        if e:
            subs.append(dict(e[0], date=c["date"], status="substitute_in", effective_teacher_id=teacher_id,
                             change=c, teacher_label=f"Dạy thay {c['teacher_label']}"))
    out = own + subs
    out.sort(key=lambda s: (s["date"], s["start_period"]))
    return out


def student_sessions(student_id, d1, d2):
    return sessions_between(d1, d2, "se.id IN (SELECT section_id FROM enrollments WHERE student_id = ?)",
                            (student_id,))


def conflicts_on(d, start, end, room=None, teacher_id=None, class_id=None, ignore=None):
    """
    Trùng lịch của một buổi đề xuất vào ngày d, tiết start-end (so với toàn trường, đã áp dụng thay đổi).
    ignore = (schedule_id, ngày gốc): buổi đang được thay thế nên không tính là trùng.
    """
    msgs = []
    when = f"{date_label(d)}, tiết {start}-{end}"
    for s in sessions_between(d, d, include_cancelled=False):
        if ignore and s["status"] != "makeup" and s["id"] == ignore[0] and s["date"] == ignore[1]:
            continue
        if not (s["start_period"] <= end and s["end_period"] >= start):
            continue
        label = f"{s['section_code']} ({s['course_name']}, tiết {s['start_period']}-{s['end_period']})"
        if room and s["room"].lower() == room.lower():
            msgs.append(f"Phòng {room} đã có lớp {label} vào {when}.")
        if teacher_id and s["effective_teacher_id"] == teacher_id:
            msgs.append(f"Giảng viên đã có lịch dạy {label} vào {when}.")
        if class_id and s["class_id"] == class_id:
            msgs.append(f"Lớp {s['class_code']} đã học {label} vào {when}.")
    return msgs


def available_teachers(d, start, end, exclude_id=None):
    """Giảng viên rảnh vào buổi đó (dùng để gợi ý người dạy thay)."""
    out = []
    for t in query("SELECT * FROM teachers ORDER BY full_name"):
        if t["id"] == exclude_id:
            continue
        busy = conflicts_on(d, start, end, teacher_id=t["id"])
        out.append(dict(t, free=not busy, busy_reason=busy[0] if busy else ""))
    return out


# ----------------------------------------------------------------------------
# HIỂN THỊ
# ----------------------------------------------------------------------------
def build_week(sessions, week):
    """Lưới thời khóa biểu của một tuần; buổi bị nghỉ nhường chỗ nếu có buổi khác trùng ô."""
    days = [2, 3, 4, 5, 6, 7] + ([8] if any(s["weekday"] == 8 for s in sessions) else [])
    cells = {}

    def free(s):
        return all((p, s["weekday"]) not in cells for p in range(s["start_period"], s["end_period"] + 1))

    hidden = []
    ordered = sorted(sessions, key=lambda s: s["status"] == "cancelled")
    for s in ordered:
        if not free(s):
            hidden.append(s)
            continue
        cells[(s["start_period"], s["weekday"])] = {"entry": s, "span": s["end_period"] - s["start_period"] + 1}
        for p in range(s["start_period"] + 1, s["end_period"] + 1):
            cells[(p, s["weekday"])] = "skip"
    dates = {wd: week["start"] + timedelta(days=wd - 2) for wd in days} if week else {}
    return {"days": days, "periods": list(range(1, 13)), "cells": cells, "dates": dates, "hidden": hidden}


def week_changes(sessions):
    return [s for s in sessions if s["status"] != "normal"]

