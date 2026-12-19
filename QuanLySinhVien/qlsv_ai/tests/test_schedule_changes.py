"""Kiểm thử xử lý khi giảng viên vắng: dạy thay, nghỉ và dạy bù, kiểm tra trùng lịch, lịch theo tuần."""
from datetime import date, timedelta

import pytest

from core import timetable as tt


def _cur_sem(db):
    return db.execute("SELECT * FROM semesters WHERE is_current = 1").fetchone()


def _slots(db):
    return db.execute("SELECT sc.*, se.teacher_id, se.class_id, se.id AS sec FROM schedule sc "
                      "JOIN sections se ON se.id = sc.section_id JOIN semesters sm ON sm.id = se.semester_id "
                      "WHERE sm.is_current = 1 ORDER BY sc.id").fetchall()


def _free_date(db, slot, skip=0):
    """Ngày sắp tới của buổi cố định chưa có thay đổi."""
    taken = {r[0] for r in db.execute("SELECT original_date FROM schedule_changes WHERE schedule_id = ?", (slot["id"],))}
    days = [d for d in tt.slot_dates(slot["weekday"], dict(_cur_sem(db)), date.today() + timedelta(days=1))
            if d.isoformat() not in taken]
    if len(days) <= skip:
        pytest.skip("Học kỳ mẫu không còn buổi trống để kiểm thử")
    return days[skip]


def _post(c, data):
    data = dict(data, csrf_token=c.csrf)
    return c.post("/admin/schedule/change", data=data, follow_redirects=True).get_data(as_text=True)


def test_substitute_flow(app, login, db):
    c = login("admin", "admin123")
    slot = _slots(db)[0]
    d = _free_date(db, slot)
    with app.test_request_context():
        free = [t for t in tt.available_teachers(d, slot["start_period"], slot["end_period"], slot["teacher_id"])
                if t["free"]]
    html = _post(c, {"schedule_id": slot["id"], "date": d.isoformat(), "kind": "substitute",
                     "substitute_id": free[0]["id"], "reason": "Giảng viên ốm", "notify": "1"})
    assert "Đã lưu" in html
    with app.test_request_context():
        s = [x for x in tt.sessions_between(d, d, "se.id = ?", (slot["sec"],)) if x["id"] == slot["id"]][0]
        assert s["status"] == "substitute" and s["effective_teacher_id"] == free[0]["id"]
        # người dạy thay giờ đã bận vào buổi đó
        assert tt.conflicts_on(d, slot["start_period"], slot["end_period"], teacher_id=free[0]["id"])
    assert db.execute("SELECT COUNT(*) FROM announcements WHERE audience = ? AND title LIKE '%dạy thay%'",
                      (f"section:{slot['sec']}",)).fetchone()[0] >= 1


def test_busy_substitute_rejected(login, db):
    c = login("admin", "admin123")
    slots = _slots(db)
    pair = next(((a, b) for a in slots for b in slots if a["weekday"] == b["weekday"]
                 and a["teacher_id"] != b["teacher_id"] and a["start_period"] == b["start_period"]), None)
    if not pair:
        pytest.skip("Không có hai buổi cùng giờ khác giảng viên")
    a, b = pair
    d = _free_date(db, a)
    html = _post(c, {"schedule_id": a["id"], "date": d.isoformat(), "kind": "substitute",
                     "substitute_id": b["teacher_id"], "reason": "Ốm"})
    assert "đã có lịch dạy" in html


def test_makeup_room_conflict_rejected(login, db):
    c = login("admin", "admin123")
    slots = _slots(db)
    a, other = slots[1], next(s for s in slots if s["id"] != slots[1]["id"] and s["room"] != slots[1]["room"])
    d = _free_date(db, a)
    md = _free_date(db, other)           # ngày mà phòng của `other` đang có lớp
    html = _post(c, {"schedule_id": a["id"], "date": d.isoformat(), "kind": "makeup", "makeup_date": md.isoformat(),
                     "makeup_start": other["start_period"], "makeup_end": other["end_period"],
                     "makeup_room": other["room"], "reason": "Công tác"})
    assert f"Phòng {other['room']} đã có lớp" in html


def test_makeup_and_cancel_show_in_student_week(app, login, db):
    c = login("admin", "admin123")
    slot = _slots(db)[2]
    d = _free_date(db, slot)
    md = d + timedelta(days=(8 - tt.weekday_of(d)) % 7 or 7)   # Chủ nhật gần nhất sau buổi nghỉ
    sem_end = tt.to_date(_cur_sem(db)["end_date"])
    if md > sem_end:
        pytest.skip("Hết học kỳ")
    html = _post(c, {"schedule_id": slot["id"], "date": d.isoformat(), "kind": "makeup", "makeup_date": md.isoformat(),
                     "makeup_start": 10, "makeup_end": 12, "makeup_room": "Z901", "reason": "Dự hội thảo"})
    assert "Đã lưu" in html, html[:400]
    stu = db.execute("SELECT student_id FROM enrollments WHERE section_id = ? LIMIT 1", (slot["sec"],)).fetchone()[0]
    with app.test_request_context():
        ss = tt.student_sessions(stu, min(d, md), max(d, md))
        assert any(s["id"] == slot["id"] and s["date"] == d and s["status"] == "cancelled" for s in ss)
        mk = [s for s in ss if s["status"] == "makeup" and s["date"] == md]
        assert mk and mk[0]["room"] == "Z901" and mk[0]["start_period"] == 10
        # tuần có buổi bù: lưới thời khóa biểu có thêm Chủ nhật
        weeks, week = tt.pick_week(dict(_cur_sem(db)), today=md)
        grid = tt.build_week(tt.student_sessions(stu, week["start"], week["end"]), week)
        assert 8 in grid["days"]


def test_wrong_weekday_rejected(login, db):
    c = login("admin", "admin123")
    slot = _slots(db)[3]
    d = _free_date(db, slot) + timedelta(days=1)
    html = _post(c, {"schedule_id": slot["id"], "date": d.isoformat(), "kind": "cancel", "reason": "Ốm"})
    assert "không phải buổi" in html


def test_delete_change_restores(app, login, db):
    c = login("admin", "admin123")
    slot = _slots(db)[4]
    d = _free_date(db, slot)
    _post(c, {"schedule_id": slot["id"], "date": d.isoformat(), "kind": "cancel", "reason": "Ốm"})
    cid = db.execute("SELECT id FROM schedule_changes WHERE schedule_id = ? AND original_date = ?",
                     (slot["id"], d.isoformat())).fetchone()[0]
    c.post(f"/admin/schedule/change/{cid}/delete", data={"csrf_token": c.csrf})
    with app.test_request_context():
        s = [x for x in tt.sessions_between(d, d, "se.id = ?", (slot["sec"],)) if x["id"] == slot["id"]][0]
        assert s["status"] == "normal"


def test_edit_fixed_slot_checks_conflicts(login, db):
    c = login("admin", "admin123")
    slots = _slots(db)
    a = slots[5]
    b = next(s for s in slots if s["id"] != a["id"] and s["room"] != a["room"])
    r = c.post(f"/admin/sections/{a['sec']}/schedule", data={"csrf_token": c.csrf, "edit": a["id"], "weekday": b["weekday"],
               "start_period": b["start_period"], "end_period": b["end_period"], "room": b["room"]}, follow_redirects=True)
    assert "đã có lớp" in r.get_data(as_text=True)
    r = c.post(f"/admin/sections/{a['sec']}/schedule", data={"csrf_token": c.csrf, "edit": a["id"], "weekday": 8,
               "start_period": 10, "end_period": 12, "room": "Z777"}, follow_redirects=True)
    assert "Đã cập nhật buổi học cố định" in r.get_data(as_text=True)
    assert tuple(db.execute("SELECT weekday, room FROM schedule WHERE id = ?", (a["id"],)).fetchone()) == (8, "Z777")


def test_teacher_cannot_change_schedule(login, db):
    c = login("gv01", "gv123456")
    slot = _slots(db)[0]
    assert c.get(f"/admin/schedule/change?schedule_id={slot['id']}").status_code == 302
    r = c.post("/admin/schedule/change", data={"csrf_token": c.csrf, "schedule_id": slot["id"], "kind": "cancel"})
    assert r.status_code == 403


def test_student_chat_reports_cancelled_class_today(app, login, db):
    today = date.today()
    slot = next((s for s in _slots(db) if s["weekday"] == tt.weekday_of(today)), None)
    sem = _cur_sem(db)
    if not slot or not tt.to_date(sem["start_date"]) <= today <= tt.to_date(sem["end_date"]):
        pytest.skip("Hôm nay không có buổi học trong dữ liệu mẫu")
    db.execute("INSERT OR IGNORE INTO schedule_changes (schedule_id, original_date, kind, reason) VALUES (?,?,?,?)",
               (slot["id"], today.isoformat(), "cancel", "Giảng viên ốm đột xuất"))
    db.commit()
    user = db.execute("SELECT u.username FROM enrollments e JOIN students s ON s.id = e.student_id "
                      "JOIN users u ON u.id = s.user_id WHERE e.section_id = ? LIMIT 1", (slot["sec"],)).fetchone()[0]
    c = login(user, "sv123456")
    from ai import assistant
    assistant._LAST.clear()
    r = c.post("/api/chat", data={"message": "Hôm nay mình học gì?", "csrf_token": c.csrf}).get_json()
    assert "NGHỈ" in r["reply"] and "ốm đột xuất" in r["reply"]
    assert "Nghỉ" in c.get("/me/").get_data(as_text=True)


def test_add_makeup_to_pending_cancel(app, login, db):
    c = login("admin", "admin123")
    slot = _slots(db)[6]
    d = _free_date(db, slot)
    _post(c, {"schedule_id": slot["id"], "date": d.isoformat(), "kind": "cancel", "reason": "Ốm"})
    md = d + timedelta(days=(8 - tt.weekday_of(d)) % 7 or 7)
    if md > tt.to_date(_cur_sem(db)["end_date"]):
        pytest.skip("Hết học kỳ")
    html = _post(c, {"schedule_id": slot["id"], "date": d.isoformat(), "kind": "makeup", "makeup_date": md.isoformat(),
                     "makeup_start": 1, "makeup_end": 3, "makeup_room": "Z555", "reason": "Ốm"})
    assert "lịch dạy bù cho buổi nghỉ" in html
    row = db.execute("SELECT COUNT(*), MAX(makeup_room) FROM schedule_changes WHERE schedule_id = ? AND original_date = ?",
                     (slot["id"], d.isoformat())).fetchone()
    assert tuple(row) == (1, "Z555")


def test_old_database_is_upgraded(tmp_path):
    """CSDL tạo từ bản trước (chưa có bảng schedule_changes) tự được nâng cấp khi khởi động."""
    import sqlite3
    from app import create_app
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE users (id INTEGER PRIMARY KEY, username TEXT UNIQUE NOT NULL, full_name TEXT NOT NULL, "
                 "password_hash TEXT NOT NULL, role TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1, "
                 "must_change INTEGER NOT NULL DEFAULT 0, last_login TEXT, created_at TEXT)")
    conn.execute("INSERT INTO users (username, full_name, password_hash, role) VALUES ('x', 'x', 'x', 'admin')")
    conn.commit()
    conn.close()
    create_app({"DATABASE": str(path), "MODEL_DIR": str(tmp_path / "m"), "SECRET_KEY": "t", "TESTING": True})
    conn = sqlite3.connect(path)
    assert conn.execute("SELECT name FROM sqlite_master WHERE name = 'schedule_changes'").fetchone()
