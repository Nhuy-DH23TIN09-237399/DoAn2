"""Kiểm thử bóng chat: gửi/nhận, đã đọc, ngoài giờ, phân quyền, CSRF, chống chèn mã."""
import pytest

from core import support


@pytest.fixture(autouse=True)
def _no_cooldown():
    support._LAST.clear()
    yield
    support._LAST.clear()


def _unread_staff(app):
    with app.test_request_context():
        return support.unread_for_staff()


def test_student_message_reaches_staff_and_reply_comes_back(app, login, db, monkeypatch):
    monkeypatch.setattr(support, "is_office_hours", lambda now=None: True)
    before = _unread_staff(app)
    sv = login("sv240001", "sv123456")
    r = sv.post("/me/support/send", data={"message": "Em hỏi lịch thi môn Học máy ạ", "topic": "Lịch học, lịch thi",
                                          "csrf_token": sv.csrf})
    assert r.status_code == 200 and r.get_json()["ok"]
    assert _unread_staff(app) == before + 1
    tid = db.execute("SELECT t.id FROM support_threads t JOIN students s ON s.id = t.student_id "
                     "WHERE s.student_code = 'SV240001'").fetchone()[0]
    assert db.execute("SELECT topic FROM support_threads WHERE id = ?", (tid,)).fetchone()[0] == "Lịch học, lịch thi"

    ad = login("admin", "admin123")
    assert "Em hỏi lịch thi" in ad.get(f"/admin/support/{tid}").get_data(as_text=True)   # mở xem -> đã đọc
    assert _unread_staff(app) == before
    support._LAST.clear()
    assert ad.post(f"/admin/support/{tid}/send", data={"message": "Lịch thi có trước 2 tuần em nhé.",
                                                       "csrf_token": ad.csrf}).status_code == 200

    res = sv.get("/me/support/messages?count=1").get_json()
    assert res["unread"] == 1 and res["messages"] == []
    res = sv.get("/me/support/messages?read=1").get_json()
    assert res["seen"] is True                                     # PĐT đã xem tin của SV
    assert any(m["staff"] and "2 tuần" in m["body"] and not m["mine"] for m in res["messages"])
    assert sv.get("/me/support/messages?count=1").get_json()["unread"] == 0


def test_off_hours_auto_reply_once(login, db, monkeypatch):
    monkeypatch.setattr(support, "is_office_hours", lambda now=None: False)
    sv = login("sv240031", "sv123456")
    for text in ("Câu hỏi 1", "Câu hỏi 2"):
        support._LAST.clear()
        assert sv.post("/me/support/send", data={"message": text, "csrf_token": sv.csrf}).status_code == 200
    autos = db.execute("SELECT COUNT(*) FROM support_messages m JOIN support_threads t ON t.id = m.thread_id "
                       "JOIN students s ON s.id = t.student_id WHERE s.student_code = 'SV240031' "
                       "AND m.kind = 'auto'").fetchone()[0]
    assert autos == 1


def test_validation_and_csrf(login):
    sv = login("sv240002", "sv123456")
    assert sv.post("/me/support/send", data={"message": "   ", "csrf_token": sv.csrf}).status_code == 400
    assert sv.post("/me/support/send", data={"message": "x" * 1001, "csrf_token": sv.csrf}).status_code == 400
    assert sv.post("/me/support/send", data={"message": "Xin chào"}).status_code == 400   # thiếu CSRF


def test_access_control(login, db):
    sv = login("sv240003", "sv123456")
    assert sv.get("/admin/support").status_code == 302
    assert sv.post("/admin/support/1/send", data={"message": "x", "csrf_token": sv.csrf}).status_code == 403
    gv = login("gv01", "gv123456")
    assert gv.get("/me/support/messages").status_code == 302
    # sinh viên chưa nhắn lần nào thì không thấy tin của ai cả
    assert sv.get("/me/support/messages").get_json()["messages"] == []


def test_messages_are_escaped_in_staff_inbox(login, db):
    sv = login("sv240004", "sv123456")
    sv.post("/me/support/send", data={"message": "<script>alert('x')</script>", "csrf_token": sv.csrf})
    tid = db.execute("SELECT t.id FROM support_threads t JOIN students s ON s.id = t.student_id "
                     "WHERE s.student_code = 'SV240004'").fetchone()[0]
    html = login("admin", "admin123").get(f"/admin/support/{tid}").get_data(as_text=True)
    assert "<script>alert(" not in html and "&lt;script&gt;" in html


def test_close_then_student_reopens(login, db):
    sv = login("sv240006", "sv123456")
    sv.post("/me/support/send", data={"message": "Em quên mật khẩu", "csrf_token": sv.csrf})
    tid = db.execute("SELECT t.id FROM support_threads t JOIN students s ON s.id = t.student_id "
                     "WHERE s.student_code = 'SV240006'").fetchone()[0]
    ad = login("admin", "admin123")
    ad.post(f"/admin/support/{tid}/status", data={"action": "close", "csrf_token": ad.csrf})
    assert db.execute("SELECT status FROM support_threads WHERE id = ?", (tid,)).fetchone()[0] == "closed"
    support._LAST.clear()
    sv.post("/me/support/send", data={"message": "Em vẫn chưa vào được ạ", "csrf_token": sv.csrf})
    db.commit()
    assert db.execute("SELECT status FROM support_threads WHERE id = ?", (tid,)).fetchone()[0] == "open"


def test_support_messages_never_go_to_ai(app, login, monkeypatch):
    """Kênh hỗ trợ là người với người: gửi tin không gọi Claude."""
    from ai import assistant
    called = []
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setattr(assistant, "call_claude", lambda *a, **k: called.append(1) or "x")
    sv = login("sv240007", "sv123456")
    sv.post("/me/support/send", data={"message": "Em hỏi về học phí", "csrf_token": sv.csrf})
    assert called == []
