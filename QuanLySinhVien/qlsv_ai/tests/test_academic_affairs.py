"""Kiểm thử các nghiệp vụ bổ sung: điểm danh, đăng ký học phần, xét học vụ, lịch thi, phúc khảo, so sánh mô hình."""
import json
import sqlite3
from datetime import date

import pytest

from core import exams as exam_mod
from core import standing


def _row(course_id, credits, total, gpa4):
    return {"course_id": course_id, "credits": credits, "total": total, "gpa4": gpa4}


# ----------------------------------------------------------------------------
# XÉT HỌC VỤ (thuần logic)
# ----------------------------------------------------------------------------
def test_standing_first_semester_threshold_is_0_8():
    sem = [_row(1, 3, 3.0, 0.0), _row(2, 3, 5.5, 2.0), _row(3, 4, 4.5, 1.0)]  # GPA = 1.0, 3/10 TC rớt
    ev = standing.evaluate([], sem)
    assert ev["first"] and ev["sem_gpa"] == 1.0
    assert not any("học kỳ" in r and "dưới" in r for r in ev["reasons"])   # 1.0 >= 0.8 ở học kỳ đầu
    ev2 = standing.evaluate([_row(9, 3, 7.0, 3.0)], sem)
    assert not any("Điểm trung bình học kỳ" in r for r in ev2["reasons"])  # 1.0 không dưới 1.0


def test_standing_failed_over_half_and_debt():
    sem = [_row(1, 3, 2.0, 0.0), _row(2, 3, 3.0, 0.0), _row(3, 4, 8.0, 3.5)]   # 6/10 TC rớt > 50%
    ev = standing.evaluate([], sem)
    assert any("vượt quá 50%" in r for r in ev["reasons"])
    before = [_row(10 + i, 5, 2.0, 0.0) for i in range(5)]                      # nợ 25 TC
    ev = standing.evaluate(before, [_row(1, 3, 9.0, 4.0)])
    assert ev["debt_credits"] == 25 and any("nợ đọng" in r for r in ev["reasons"])


def test_standing_cumulative_limit_by_year():
    passed = [_row(i, 3, 4.2, 1.0) for i in range(12)]          # 36 TC đạt -> năm thứ 2, GPA 1.0 < 1.4
    ev = standing.evaluate(passed[:-1], passed[-1:], credits_per_year=30)
    assert ev["year_level"] == 2
    assert any("dưới 1.4" in r for r in ev["reasons"])


def test_seeded_standings_follow_consecutive_rule(db):
    rows = db.execute("SELECT a.student_id, a.result, a.consecutive, sm.start_date FROM academic_standings a "
                      "JOIN semesters sm ON sm.id = a.semester_id ORDER BY a.student_id, sm.start_date").fetchall()
    assert rows
    for r in rows:
        if r["result"] == "dismissal":
            assert r["consecutive"] >= 2
        if r["result"] == "normal":
            assert r["consecutive"] == 0


def test_admin_standing_pages_and_forecast(login):
    c = login("admin", "admin123")
    assert "Xét học vụ" in c.get("/admin/standings").get_data(as_text=True)
    html = c.get("/admin/standings?tab=forecast").get_data(as_text=True)
    assert "Dự báo cuối kỳ này" in html


def test_cannot_run_standing_on_current_semester(login, db):
    c = login("admin", "admin123")
    cur = db.execute("SELECT id FROM semesters WHERE is_current = 1").fetchone()[0]
    r = c.post("/admin/standings", data={"semester_id": cur, "csrf_token": c.csrf}, follow_redirects=True)
    assert "chưa thể xét học vụ" in r.get_data(as_text=True)


# ----------------------------------------------------------------------------
# ĐIỂM DANH
# ----------------------------------------------------------------------------
def _teacher_current_section(db, code="GV01"):
    return db.execute("SELECT se.id FROM sections se JOIN teachers t ON t.id = se.teacher_id JOIN semesters sm "
                      "ON sm.id = se.semester_id WHERE t.teacher_code = ? AND sm.is_current = 1 ORDER BY se.id",
                      (code,)).fetchone()[0]


def test_teacher_takes_attendance(login, db):
    c = login("gv01", "gv123456")
    sec = _teacher_current_section(db)
    html = c.get(f"/teacher/sections/{sec}/attendance").get_data(as_text=True)
    assert "Lưu điểm danh" in html
    session = db.execute("SELECT session_date, start_period FROM attendance_sessions WHERE section_id = ? "
                         "ORDER BY session_date DESC LIMIT 1", (sec,)).fetchone()
    key = f"{session[0]}:{session[1]}"
    enr = [r[0] for r in db.execute("SELECT id FROM enrollments WHERE section_id = ? ORDER BY id", (sec,))]
    data = {"csrf_token": c.csrf, "session": key, f"st_{enr[0]}": "absent", f"st_{enr[1]}": "late"}
    r = c.post(f"/teacher/sections/{sec}/attendance", data=data)
    assert r.status_code == 302
    db.commit()
    got = dict(db.execute("SELECT r.enrollment_id, r.status FROM attendance_records r JOIN attendance_sessions s "
                          "ON s.id = r.session_id WHERE s.section_id = ? AND s.session_date = ?",
                          (sec, session[0])).fetchall())
    assert got[enr[0]] == "absent" and got[enr[1]] == "late" and got[enr[2]] == "present"
    bad = c.post(f"/teacher/sections/{sec}/attendance", data=dict(data, **{f"st_{enr[0]}": "ngủ"}))
    assert bad.status_code == 400


def test_teacher_cannot_take_attendance_for_other_section(login, db):
    c = login("gv01", "gv123456")
    other = _teacher_current_section(db, "GV05")
    assert c.get(f"/teacher/sections/{other}/attendance").status_code == 403


def test_banned_student_final_must_be_zero(login, app, db):
    from core import attendance as att
    with app.test_request_context():
        from flask import g
        g.user = None
        for sec in db.execute("SELECT se.id, se.semester_id, t.teacher_code FROM sections se JOIN teachers t "
                              "ON t.id = se.teacher_id JOIN semesters sm ON sm.id = se.semester_id "
                              "WHERE sm.is_current = 1").fetchall():
            summary, _ = att.section_summary(dict(sec))
            banned = [eid for eid, v in summary.items() if v["banned"]]
            if banned:
                break
        else:
            pytest.skip("Dữ liệu mẫu không có sinh viên cấm thi")
    c = login(sec["teacher_code"].lower(), "gv123456")
    e = db.execute("SELECT * FROM enrollments WHERE id = ?", (banned[0],)).fetchone()
    form = {"csrf_token": c.csrf}
    for r in db.execute("SELECT * FROM enrollments WHERE section_id = ?", (sec["id"],)):
        for col, k in (("att", "attendance"), ("mid", "midterm"), ("fin", "final")):
            form[f"{col}_{r['id']}"] = "" if r[k] is None else str(r[k])
    form[f"fin_{e['id']}"] = "7"
    html = c.post(f"/teacher/sections/{sec['id']}", data=form, follow_redirects=True).get_data(as_text=True)
    assert "không đủ điều kiện dự thi" in html


def test_student_attendance_and_exam_pages(login):
    c = login("sv240005", "sv123456")
    assert "Chuyên cần" in c.get("/me/attendance").get_data(as_text=True)
    html = c.get("/me/exams").get_data(as_text=True)
    assert "Lịch thi" in html and "Ca " in html


# ----------------------------------------------------------------------------
# ĐĂNG KÝ HỌC PHẦN
# ----------------------------------------------------------------------------
def _reg_sem(db):
    return db.execute("SELECT * FROM semesters WHERE reg_open IS NOT NULL").fetchone()


def _free_student(db):
    sem = _reg_sem(db)
    return db.execute(
        "SELECT s.student_code, s.id, s.class_id FROM students s JOIN classes c ON c.id = s.class_id WHERE "
        "s.id NOT IN (SELECT e.student_id FROM enrollments e JOIN sections se ON se.id = e.section_id "
        "WHERE se.semester_id = ?) AND s.id NOT IN (SELECT student_id FROM academic_standings WHERE result != 'normal') "
        "AND s.student_code NOT LIKE '%0001' AND s.student_code NOT LIKE '%0005' ORDER BY s.id LIMIT 1",
        (sem["id"],)).fetchone()


def test_registration_flow(login, db):
    st = _free_student(db)
    sem = _reg_sem(db)
    c = login(st["student_code"].lower(), "sv123456")
    html = c.get("/me/registration").get_data(as_text=True)
    assert "Nếu đăng ký" in html and "dự báo" in html
    secs = db.execute("SELECT se.id, se.course_id FROM sections se WHERE se.semester_id = ? AND se.class_id = ? "
                      "ORDER BY se.id", (sem["id"], st["class_id"])).fetchall()
    r = c.post("/me/registration", data={"csrf_token": c.csrf, "section_id": secs[0]["id"], "action": "add"})
    assert r.status_code == 302
    assert db.execute("SELECT 1 FROM enrollments WHERE student_id = ? AND section_id = ?",
                      (st["id"], secs[0]["id"])).fetchone()
    # Đăng ký trùng môn: lớp khác cùng môn
    dup = db.execute("SELECT id FROM sections WHERE semester_id = ? AND course_id = ? AND id != ?",
                     (sem["id"], secs[0]["course_id"], secs[0]["id"])).fetchone()
    if dup:
        html = c.post("/me/registration", data={"csrf_token": c.csrf, "section_id": dup[0], "action": "add"},
                      follow_redirects=True).get_data(as_text=True)
        assert "Đã đăng ký môn này" in html
    # Đã có môn đăng ký -> có dự báo GPA học kỳ
    html = c.get("/me/registration").get_data(as_text=True)
    assert "Đã đăng ký" in html
    # Hủy đăng ký
    r = c.post("/me/registration", data={"csrf_token": c.csrf, "section_id": secs[0]["id"], "action": "drop"})
    assert r.status_code == 302
    assert not db.execute("SELECT 1 FROM enrollments WHERE student_id = ? AND section_id = ?",
                          (st["id"], secs[0]["id"])).fetchone()


def test_registration_rejects_full_section_and_credit_limit(login, db, app):
    from core import registration as reg
    st = _free_student(db)
    sem = _reg_sem(db)
    with app.test_request_context():
        offers = reg.offerings(sem["id"])
        by_id = {o["id"]: o for o in offers}
        full = next((o for o in offers if o["full"]), None)
        lim = {"min": 10, "max": 4, "warned": True, "standing": None}
        any_offer = next(o for o in offers if not o["full"] and o["credits"] <= 4)
        mine = [{"id": any_offer["id"], "course_id": any_offer["course_id"], "credits": any_offer["credits"]}]
        other = next(o for o in offers if o["course_id"] != any_offer["course_id"] and not o["full"])
        errs = reg.check(st["id"], other, by_id, mine, lim, {})
        assert any("tín chỉ tối đa" in e for e in errs)
        if full:
            assert any("đủ sĩ số" in e for e in reg.check(st["id"], full, by_id, [], dict(lim, max=30), {}))


def test_registration_closed_window(login, db):
    sem = _reg_sem(db)
    st = _free_student(db)
    db.execute("UPDATE semesters SET reg_close = ? WHERE id = ?", ("2000-01-01", sem["id"]))
    db.execute("UPDATE semesters SET reg_open = ? WHERE id = ?", ("1999-12-01", sem["id"]))
    db.commit()
    try:
        c = login(st["student_code"].lower(), "sv123456")
        sec = db.execute("SELECT id FROM sections WHERE semester_id = ? LIMIT 1", (sem["id"],)).fetchone()[0]
        r = c.post("/me/registration", data={"csrf_token": c.csrf, "section_id": sec, "action": "add"})
        assert r.status_code == 400
    finally:
        db.execute("UPDATE semesters SET reg_open = ?, reg_close = ? WHERE id = ?",
                   (sem["reg_open"], sem["reg_close"], sem["id"]))
        db.commit()


def test_predict_hypothetical(app, db):
    from ai import predictor
    st = _free_student(db)
    sem = _reg_sem(db)
    courses = [dict(r) for r in db.execute("SELECT c.id, c.code, c.credits FROM sections se JOIN courses c "
                                           "ON c.id = se.course_id WHERE se.semester_id = ? LIMIT 3", (sem["id"],))]
    with app.test_request_context():
        res, engine = predictor.predict_hypothetical(st["id"], courses, sem["start_date"])
    assert set(res) == {c["id"] for c in courses}
    for p in res.values():
        assert 0 <= p["pred_total"] <= 10 and 0 <= p["fail_prob"] <= 1


# ----------------------------------------------------------------------------
# LỊCH THI
# ----------------------------------------------------------------------------
def test_exam_schedule_has_no_student_clash(db):
    cur = db.execute("SELECT id FROM semesters WHERE is_current = 1").fetchone()[0]
    rows = db.execute("SELECT ex.*, e.student_id FROM exams ex JOIN sections se ON se.id = ex.section_id "
                      "JOIN enrollments e ON e.section_id = se.id WHERE se.semester_id = ?", (cur,)).fetchall()
    assert rows
    seen = set()
    for r in rows:
        key = (r["student_id"], r["exam_date"], r["start_period"])
        assert key not in seen, "Sinh viên có 2 môn thi cùng ca"
        seen.add(key)
    rooms = db.execute("SELECT exam_date, start_period, room, COUNT(*) n FROM exams GROUP BY 1, 2, 3 HAVING n > 1").fetchall()
    assert not rooms


def test_exam_check_detects_room_clash(db):
    a, b = db.execute("SELECT * FROM exams ORDER BY id LIMIT 2").fetchall()
    msgs = exam_mod.check(db, b["section_id"], a["exam_date"], a["start_period"], a["end_period"], a["room"])
    assert any("Phòng" in m for m in msgs)


def test_admin_exam_page_and_rearrange(login):
    c = login("admin", "admin123")
    assert "Lịch thi kết thúc học phần" in c.get("/admin/exams").get_data(as_text=True)
    r = c.post("/admin/exams", data={"csrf_token": c.csrf, "action": "rearrange"}, follow_redirects=True)
    assert "Đã xếp" in r.get_data(as_text=True)


# ----------------------------------------------------------------------------
# PHÚC KHẢO
# ----------------------------------------------------------------------------
def test_regrade_request_and_handling(login, db):
    sem = db.execute("SELECT * FROM semesters WHERE regrade_open IS NOT NULL").fetchone()
    e = db.execute("SELECT e.id, e.final, s.student_code FROM enrollments e JOIN sections se ON se.id = e.section_id "
                   "JOIN students s ON s.id = e.student_id WHERE se.semester_id = ? AND e.final IS NOT NULL "
                   "AND e.id NOT IN (SELECT enrollment_id FROM regrade_requests) ORDER BY e.id DESC LIMIT 1",
                   (sem["id"],)).fetchone()
    c = login(e["student_code"].lower(), "sv123456")
    r = c.post("/me/regrades", data={"csrf_token": c.csrf, "enrollment_id": e["id"], "reason": "ngắn"},
               follow_redirects=True)
    assert "từ 10 đến 600" in r.get_data(as_text=True)
    r = c.post("/me/regrades", data={"csrf_token": c.csrf, "enrollment_id": e["id"],
                                     "reason": "Nhờ thầy cô chấm lại phần tự luận giúp em."})
    assert r.status_code == 302
    req = db.execute("SELECT * FROM regrade_requests WHERE enrollment_id = ?", (e["id"],)).fetchone()
    assert req["status"] == "pending"
    again = c.post("/me/regrades", data={"csrf_token": c.csrf, "enrollment_id": e["id"],
                                         "reason": "Gửi lần nữa cho chắc ạ nha."}, follow_redirects=True)
    assert "đã có đơn" in again.get_data(as_text=True)
    a = login("admin", "admin123")
    new_final = min(10.0, (e["final"] or 0) + 1.5)
    r = a.post("/admin/regrades", data={"csrf_token": a.csrf, "action": "accept", "id": req["id"],
                                        "new_final": str(new_final), "response": "Cộng sót điểm."})
    assert r.status_code == 302
    db.commit()
    row = db.execute("SELECT e.final, e.total, r.status FROM enrollments e JOIN regrade_requests r "
                     "ON r.enrollment_id = e.id WHERE e.id = ?", (e["id"],)).fetchone()
    assert row["final"] == new_final and row["status"] == "accepted" and row["total"] is not None


def test_student_other_cannot_regrade_foreign_enrollment(login, db):
    sem = db.execute("SELECT * FROM semesters WHERE regrade_open IS NOT NULL").fetchone()
    foreign = db.execute("SELECT e.id FROM enrollments e JOIN sections se ON se.id = e.section_id JOIN students s "
                         "ON s.id = e.student_id WHERE se.semester_id = ? AND s.student_code != 'SV240001' LIMIT 1",
                         (sem["id"],)).fetchone()[0]
    c = login("sv240001", "sv123456")
    r = c.post("/me/regrades", data={"csrf_token": c.csrf, "enrollment_id": foreign,
                                     "reason": "Thử gửi đơn cho bạn khác."})
    assert r.status_code == 404


# ----------------------------------------------------------------------------
# MÔ HÌNH, CẤU HÌNH, PHÂN QUYỀN, NÂNG CẤP CSDL
# ----------------------------------------------------------------------------
def test_model_comparison_selects_best(db):
    m = json.loads(db.execute("SELECT metrics FROM model_runs WHERE active = 1").fetchone()[0])
    cmp = m["comparison"]
    assert {r["key"] for r in cmp["reg"]} == {"ridge", "knn", "tree", "rf", "hgb"}
    assert {r["key"] for r in cmp["clf"]} == {"logreg", "tree", "rf", "hgb"}
    assert cmp["chosen_reg"] == min(cmp["reg"], key=lambda r: r["mae"])["key"]
    assert m["cv_folds"] == 5 and m["mae"] < m["baseline_mae"]
    assert any(i["key"] == "absence_rate" for i in m["importances"])


def test_rules_settings_validation(login):
    c = login("admin", "admin123")
    data = {"csrf_token": c.csrf, "form": "rules", "max_absence_pct": "20", "credits_min": "30", "credits_max": "20",
            "credits_max_warned": "14", "dismiss_after": "2", "credits_per_year": "30"}
    html = c.post("/admin/settings", data=data, follow_redirects=True).get_data(as_text=True)
    assert "không được lớn hơn mức tối đa" in html
    html = c.post("/admin/settings", data=dict(data, dismiss_after="3"), follow_redirects=True).get_data(as_text=True)
    assert "từ 1 đến 2" in html


@pytest.mark.parametrize("url", ["/admin/standings", "/admin/exams", "/admin/regrades", "/admin/registration",
                                 "/teacher/attendance"])
def test_students_cannot_open_staff_pages(login, url):
    c = login("sv240001", "sv123456")
    assert c.get(url).status_code in (302, 403)


def test_migration_adds_columns_to_old_db(tmp_path):
    from core.db import init_schema
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE semesters (id INTEGER PRIMARY KEY AUTOINCREMENT, code TEXT NOT NULL UNIQUE, "
                 "start_date TEXT NOT NULL, end_date TEXT NOT NULL, is_current INTEGER NOT NULL DEFAULT 0)")
    conn.execute("INSERT INTO semesters (code, start_date, end_date) VALUES ('HK1 2020-2021', '2020-09-01', '2021-01-15')")
    conn.commit()
    init_schema(conn)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(semesters)")}
    assert {"reg_open", "reg_close", "regrade_open", "regrade_close"} <= cols
    assert conn.execute("SELECT code FROM semesters").fetchone()[0] == "HK1 2020-2021"


def test_teaching_stops_before_exam_weeks(app, db):
    from core import timetable as tt
    sem = db.execute("SELECT * FROM semesters WHERE is_current = 1").fetchone()
    with app.test_request_context():
        last = tt.teach_end(sem)
        sessions = tt.sessions_between(last, date.fromisoformat(sem["end_date"]))
    assert all(s["date"] <= last or s["status"] == "makeup" for s in sessions)
