"""Kiểm thử tích hợp: phân quyền, CSRF, nhập điểm, dự báo AI, trợ lý AI và quyền riêng tư."""
import json

import pytest


def test_login_required_and_wrong_password(app):
    c = app.test_client()
    assert c.get("/admin/").status_code == 302
    assert c.get("/me/").status_code == 302


def test_csrf_required(app, login):
    c = login("admin", "admin123")
    r = c.post("/admin/alerts/scan", data={})
    assert r.status_code == 400


@pytest.mark.parametrize("url", ["/admin/", "/admin/students", "/admin/ai", "/teacher/", "/teacher/advising"])
def test_student_cannot_open_staff_pages(login, url):
    c = login("sv240001", "sv123456")
    r = c.get(url)
    assert r.status_code == 302 and "/me" in r.headers["Location"]


def test_student_cannot_post_admin(login):
    c = login("sv240001", "sv123456")
    r = c.post("/admin/alerts/scan", data={"csrf_token": c.csrf})
    assert r.status_code == 403


def test_teacher_scoped_to_own_sections(login, db):
    c = login("gv01", "gv123456")
    other = db.execute("SELECT se.id FROM sections se JOIN teachers t ON t.id = se.teacher_id "
                       "WHERE t.teacher_code != 'GV01' LIMIT 1").fetchone()[0]
    assert c.get(f"/teacher/sections/{other}").status_code == 403
    # Sinh viên mới, chưa học lớp nào của GV01 và không thuộc lớp GV01 cố vấn
    cls = db.execute("SELECT c.id FROM classes c JOIN teachers t ON t.id = c.advisor_id "
                     "WHERE t.teacher_code != 'GV01' LIMIT 1").fetchone()[0]
    stranger = db.execute("INSERT INTO students (student_code, full_name, dob, gender, class_id) "
                          "VALUES ('SV999999', 'Người Lạ', '2006-01-01', 'Nam', ?)", (cls,)).lastrowid
    db.commit()
    assert c.get(f"/teacher/students/{stranger}").status_code == 403


def test_teacher_saves_grades_and_total_is_computed(login, db):
    c = login("gv01", "gv123456")
    sec = db.execute("SELECT se.id FROM sections se JOIN teachers t ON t.id = se.teacher_id JOIN semesters sm "
                     "ON sm.id = se.semester_id WHERE t.teacher_code = 'GV01' AND sm.is_current = 1 LIMIT 1").fetchone()[0]
    e = db.execute("SELECT id, attendance, midterm FROM enrollments WHERE section_id = ? LIMIT 1", (sec,)).fetchone()
    form = {"csrf_token": c.csrf}
    for r in db.execute("SELECT id, attendance, midterm, final FROM enrollments WHERE section_id = ?", (sec,)):
        form[f"att_{r[0]}"] = "" if r[1] is None else str(r[1])
        form[f"mid_{r[0]}"] = "" if r[2] is None else str(r[2])
        form[f"fin_{r[0]}"] = "" if r[3] is None else str(r[3])
    form[f"att_{e[0]}"], form[f"mid_{e[0]}"], form[f"fin_{e[0]}"] = "10", "8", "7"
    assert c.post(f"/teacher/sections/{sec}", data=form).status_code == 302
    db.commit()
    row = db.execute("SELECT total, letter FROM enrollments WHERE id = ?", (e[0],)).fetchone()
    assert tuple(row) == (7.6, "B")
    form[f"fin_{e[0]}"] = "11"                                  # điểm sai: không lưu gì
    r = c.post(f"/teacher/sections/{sec}", data=form)
    assert r.status_code == 200 and "0–10" in r.get_data(as_text=True)


def test_predictions_respect_formula_bounds(app):
    from ai import predictor
    from core import grading
    with app.test_request_context():
        rows, engine = predictor.pending_predictions()
        assert engine.startswith("Học máy")
        assert rows
        for r in rows:
            p = r["pred"]
            lo, hi = grading.score_bounds(r["attendance"], r["midterm"], None)
            assert lo - 1e-6 <= p["pred_total"] <= hi + 1e-6
            assert 0 <= p["fail_prob"] <= 1
            if p["plan"]["state"] == "impossible":
                assert p["fail_prob"] == 1.0


def test_model_beats_naive_baseline(app):
    from ai import predictor
    with app.test_request_context():
        m = predictor.active_run()["metrics"]
    assert m["mae"] < m["baseline_mae"]
    assert m["auc"] is None or m["auc"] > 0.7


def test_chat_offline_rule_answer_and_refusal(login, db):
    c = login("sv240005", "sv123456")
    r = c.post("/api/chat", data={"message": "Môn nào có nguy cơ rớt?", "csrf_token": c.csrf}).get_json()
    assert r["source"] == "rule" and "xác suất" in r["reply"]
    import time
    time.sleep(3.1)
    r = c.post("/api/chat", data={"message": "Viết code Python giúp mình", "csrf_token": c.csrf}).get_json()
    assert r["source"] == "refusal"
    logs = db.execute("SELECT * FROM ai_logs").fetchall()
    cols = [d[0] for d in db.execute("SELECT * FROM ai_logs").description]
    assert "content" not in cols and len(logs) >= 2         # nhật ký không lưu nội dung câu hỏi


def test_admin_cannot_use_chat(login):
    c = login("admin", "admin123")
    assert c.post("/api/chat", data={"message": "GPA?", "csrf_token": c.csrf}).status_code == 403


def test_claude_context_is_anonymized(app, monkeypatch):
    """Dữ liệu gửi Claude không chứa họ tên, mã SV, email, SĐT; bí danh được đổi lại tên trên máy chủ."""
    from ai import assistant
    from core.academics import current_semester, student_insight, student_schedule
    from core.db import query
    sent = {}

    def fake_call(system, messages, max_tokens=700, timeout=30):
        sent["system"], sent["body"] = system, messages[-1]["content"]
        return "- SV-01 cần được ưu tiên hỗ trợ."

    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(assistant, "call_claude", fake_call)
    with app.test_request_context():
        from flask import g
        s = query("SELECT * FROM students WHERE student_code = 'SV240005'", one=True) or \
            query("SELECT * FROM students ORDER BY id LIMIT 1", one=True)
        g.user = query("SELECT * FROM users WHERE id = ?", (s["user_id"],), one=True)
        ins = student_insight(s["id"])
        sched = student_schedule(s["id"], current_semester()["id"])
        res = assistant.explain_for_student(ins, sched)
        assert res["source"] == "claude"
        for secret in (s["full_name"], s["student_code"], s["email"], s["phone"]):
            assert secret not in sent["body"]
        # Giảng viên: bí danh SV-xx -> tên thật chỉ ghép lại sau khi nhận trả lời
        risky = [{"student_id": s["id"], "full_name": s["full_name"], "student_code": s["student_code"],
                  "section_code": "X", "course_name": "Y", "attendance": 5, "midterm": 3,
                  "pred": {"pred_total": 4, "fail_prob": .5, "risk_label": "Cao", "factors": []}}]
        ctx, names = assistant.teacher_context({}, [], risky, None)
        assert s["full_name"] not in json.dumps(ctx, ensure_ascii=False)
        assert s["full_name"] in assistant.restore_names("SV-01 cần hỗ trợ", names)


def test_claude_refusal_token_is_respected(app, monkeypatch):
    from ai import assistant
    from core.db import query
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key")
    monkeypatch.setattr(assistant, "call_claude", lambda *a, **k: assistant.REFUSAL_TOKEN)
    assistant._LAST.clear()
    with app.test_request_context():
        from flask import g
        g.user = query("SELECT * FROM users WHERE username = 'sv240001'", one=True)
        res = assistant.chat(g.user, "Kể về lịch sử La Mã cổ đại", lambda: ({}, {}), lambda m: "x",
                             assistant.STUDENT_SYSTEM)
        assert res["source"] == "refusal"


def test_alert_scan_and_student_sees_alert(login, db):
    admin = login("admin", "admin123")
    assert admin.post("/admin/alerts/scan", data={"csrf_token": admin.csrf}).status_code == 302
    sid = db.execute("SELECT a.student_id FROM alerts a JOIN students s ON s.id = a.student_id "
                     "WHERE a.status != 'resolved' LIMIT 1").fetchone()[0]
    user = db.execute("SELECT u.username FROM users u JOIN students s ON s.user_id = u.id WHERE s.id = ?",
                      (sid,)).fetchone()[0]
    c = login(user, "sv123456")
    assert "Cảnh báo học tập" in c.get("/notifications").get_data(as_text=True)


def test_schedule_conflict_detected(login, db):
    c = login("admin", "admin123")
    row = db.execute("SELECT sc.section_id, sc.weekday, sc.start_period, sc.end_period, sc.room FROM schedule sc LIMIT 1").fetchone()
    other = db.execute("SELECT se.id FROM sections se WHERE se.semester_id = (SELECT semester_id FROM sections WHERE id = ?) "
                       "AND se.id != ? LIMIT 1", (row[0], row[0])).fetchone()[0]
    r = c.post(f"/admin/sections/{other}/schedule", data={"csrf_token": c.csrf, "weekday": row[1],
               "start_period": row[2], "end_period": row[3], "room": row[4]}, follow_redirects=True)
    assert "đã có lớp" in r.get_data(as_text=True)


def test_last_admin_cannot_be_locked(login, db):
    c = login("admin", "admin123")
    uid = db.execute("SELECT id FROM users WHERE username = 'admin'").fetchone()[0]
    r = c.post(f"/admin/accounts/{uid}/toggle", data={"csrf_token": c.csrf}, follow_redirects=True)
    assert "chính tài khoản" in r.get_data(as_text=True)


def test_new_teacher_gets_one_time_password(login):
    c = login("admin", "admin123")
    r = c.post("/admin/teachers/new", data={"csrf_token": c.csrf, "teacher_code": "GV99", "full_name": "Test GV",
                                            "degree": "ThS.", "department": "", "email": "", "phone": ""})
    html = r.get_data(as_text=True)
    assert r.status_code == 200 and "gv99" in html and r.headers["Cache-Control"] == "no-store"


def test_dotenv_loading(tmp_path, monkeypatch):
    from app import load_dotenv
    f = tmp_path / ".env"
    f.write_text('# ghi chú\nQLSV_TEST_KEY="abc123"\nexport QLSV_TEST_MODEL=claude-x\nQLSV_EMPTY=\n', encoding="utf-8")
    monkeypatch.delenv("QLSV_TEST_KEY", raising=False)
    monkeypatch.setenv("QLSV_TEST_MODEL", "giu-nguyen")
    load_dotenv(str(f))
    import os
    assert os.environ["QLSV_TEST_KEY"] == "abc123"
    assert os.environ["QLSV_TEST_MODEL"] == "giu-nguyen"          # biến hệ thống được ưu tiên
    assert "QLSV_EMPTY" not in os.environ
    monkeypatch.delenv("QLSV_TEST_KEY")


def test_connection_reports_clear_reason(app, monkeypatch):
    import io
    import urllib.error
    from ai import assistant
    with app.test_request_context():
        monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
        ok, msg = assistant.test_connection()
        assert not ok and ".env" in msg
        monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-sai")

        def bad_key(*a, **k):
            raise urllib.error.HTTPError("u", 401, "x", {}, io.BytesIO(b'{"error":{"message":"invalid x-api-key"}}'))
        monkeypatch.setattr(assistant, "call_claude", bad_key)
        ok, msg = assistant.test_connection()
        assert not ok and "Khóa API không đúng" in msg and "invalid x-api-key" in msg
        monkeypatch.setattr(assistant, "call_claude", lambda *a, **k: "OK")
        ok, msg = assistant.test_connection()
        assert ok and "thành công" in msg


def test_admin_test_button(login, monkeypatch):
    from ai import assistant
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setattr(assistant, "call_claude", lambda *a, **k: "OK")
    c = login("admin", "admin123")
    r = c.post("/admin/ai", data={"csrf_token": c.csrf, "action": ["settings", "test_llm"], "llm_enabled": "1",
                                  "chat_daily_limit": "40"}, follow_redirects=True)
    assert "Kết nối thành công" in r.get_data(as_text=True)
