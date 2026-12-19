"""
HỖ TRỢ SINH VIÊN: trao đổi trực tiếp giữa sinh viên và Phòng đào tạo qua bóng chat.

- Mỗi sinh viên có một cuộc trao đổi (thread) liên tục với Phòng đào tạo, giống hộp thư.
- Đây là kênh NGƯỜI với NGƯỜI: nội dung không gửi cho AI.
- Tin nhắn có trạng thái đã đọc; ngoài giờ hành chính hệ thống tự gửi một lời nhắn báo thời gian phản hồi.
"""
import time
from datetime import datetime, timedelta

from .db import commit, execute, query, scalar

MAX_LEN = 1000
COOLDOWN = 1.5            # giây giữa hai tin nhắn của cùng người dùng
_LAST = {}

TOPICS = ["Điểm và bảng điểm", "Lịch học, lịch thi", "Thủ tục học vụ", "Tài khoản đăng nhập", "Khác"]
OFFICE_HOURS = "7:30–17:00, thứ 2 đến thứ 6"
AUTO_TEXT = ("Phòng đào tạo đã nhận tin nhắn của bạn. Hiện ngoài giờ làm việc ({hours}) nên cán bộ sẽ phản hồi "
             "trong giờ hành chính gần nhất. Việc gấp về thi cử, bạn liên hệ trực tiếp văn phòng khoa.")
CANNED = [
    "Phòng đào tạo đã nhận thông tin, sẽ kiểm tra và phản hồi em trong hôm nay.",
    "Em vui lòng liên hệ giảng viên phụ trách môn để xem lại điểm thành phần; nếu vẫn cần phúc khảo, "
    "em nộp đơn tại Phòng đào tạo trong thời hạn quy định.",
    "Lịch thi chi tiết sẽ được công bố ở mục Thông báo trước kỳ thi 2 tuần.",
    "Em mang thẻ sinh viên đến Phòng đào tạo trong giờ hành chính để được hỗ trợ trực tiếp.",
    "Phòng đào tạo đã đặt lại mật khẩu cho em; mật khẩu tạm sẽ được gửi qua cố vấn học tập.",
]


def is_office_hours(now=None):
    now = now or datetime.now()
    return now.weekday() < 5 and (7, 30) <= (now.hour, now.minute) < (17, 0)


def thread_for_student(student_id, create=False):
    t = query("SELECT * FROM support_threads WHERE student_id = ?", (student_id,), one=True)
    if t is None and create:
        execute("INSERT INTO support_threads (student_id) VALUES (?)", (student_id,))
        t = query("SELECT * FROM support_threads WHERE student_id = ?", (student_id,), one=True)
    return t


def check_limits(user_id, body):
    body = (body or "").strip()
    if not body:
        return None, "Hãy nhập nội dung tin nhắn."
    if len(body) > MAX_LEN:
        return None, f"Tin nhắn tối đa {MAX_LEN} ký tự."
    now = time.time()
    if now - _LAST.get(user_id, 0) < COOLDOWN:
        return None, "Bạn đang gửi hơi nhanh, đợi một chút nhé."
    _LAST[user_id] = now
    return body, None


def add_message(thread_id, sender_id, from_staff, body, kind="text"):
    mid = execute("INSERT INTO support_messages (thread_id, sender_id, from_staff, body, kind) VALUES (?,?,?,?,?)",
                  (thread_id, sender_id, 1 if from_staff else 0, body, kind))
    execute("UPDATE support_threads SET updated_at = datetime('now','localtime'), last_from_staff = ? WHERE id = ?",
            (1 if from_staff else 0, thread_id))
    return mid


def student_send(student, user, body, topic=None):
    """Sinh viên gửi tin; mở lại cuộc trao đổi nếu đã đóng; tự nhắn ngoài giờ (tối đa 1 lần / 12 giờ)."""
    t = thread_for_student(student["id"], create=True)
    if t["status"] == "closed":
        execute("UPDATE support_threads SET status = 'open' WHERE id = ?", (t["id"],))
    if topic in TOPICS:
        execute("UPDATE support_threads SET topic = ? WHERE id = ?", (topic, t["id"]))
    mid = add_message(t["id"], user["id"], False, body)
    if not is_office_hours():
        recent = scalar("SELECT COUNT(*) FROM support_messages WHERE thread_id = ? AND kind = 'auto' "
                        "AND created_at >= datetime('now','localtime','-12 hours')", (t["id"],))
        if not recent:
            add_message(t["id"], None, True, AUTO_TEXT.format(hours=OFFICE_HOURS), kind="auto")
    commit()
    return t["id"], mid


def staff_send(thread_id, user, body):
    mid = add_message(thread_id, user["id"], True, body)
    commit()
    return mid


def messages(thread_id, after=0, limit=200):
    rows = query("SELECT m.*, u.full_name AS sender_name FROM support_messages m "
                 "LEFT JOIN users u ON u.id = m.sender_id WHERE m.thread_id = ? AND m.id > ? "
                 "ORDER BY m.id LIMIT ?", (thread_id, after, limit))
    return [dict(r) for r in rows]


def mark_read(thread_id, staff_messages):
    """staff_messages=True: sinh viên đọc tin của PĐT; False: PĐT đọc tin của sinh viên."""
    execute("UPDATE support_messages SET read_at = datetime('now','localtime') "
            "WHERE thread_id = ? AND from_staff = ? AND read_at IS NULL", (thread_id, 1 if staff_messages else 0))
    commit()


def unread_for_student(student_id):
    return scalar("SELECT COUNT(*) FROM support_messages m JOIN support_threads t ON t.id = m.thread_id "
                  "WHERE t.student_id = ? AND m.from_staff = 1 AND m.read_at IS NULL", (student_id,)) or 0


def unread_for_staff():
    return scalar("SELECT COUNT(*) FROM support_messages WHERE from_staff = 0 AND read_at IS NULL") or 0


def serialize(m, viewer_is_staff):
    mine = bool(m["from_staff"]) == viewer_is_staff and m["kind"] != "auto"
    name = m["sender_name"]
    if m["kind"] == "auto":
        who = "Tin nhắn tự động"
    elif m["from_staff"] and viewer_is_staff:
        who = name or "Phòng đào tạo"
    elif m["from_staff"]:
        who = "Phòng đào tạo" + (f" ({name})" if name and name != "Phòng Đào tạo" else "")
    else:
        who = name or "Sinh viên"
    t = datetime.strptime(m["created_at"], "%Y-%m-%d %H:%M:%S")
    today = datetime.now().date()
    when = t.strftime("%H:%M") if t.date() == today else (
        "Hôm qua " + t.strftime("%H:%M") if t.date() == today - timedelta(days=1) else t.strftime("%d/%m %H:%M"))
    return {"id": m["id"], "mine": mine, "who": who, "body": m["body"], "when": when,
            "auto": m["kind"] == "auto", "staff": bool(m["from_staff"]), "read": bool(m["read_at"])}


def thread_list(status="open", q=""):
    sql = ("SELECT t.*, s.full_name, s.student_code, s.id AS sid, c.code AS class_code, "
           "(SELECT body FROM support_messages m WHERE m.thread_id = t.id AND m.kind = 'text' "
           " ORDER BY m.id DESC LIMIT 1) AS last_body, "
           "(SELECT COUNT(*) FROM support_messages m WHERE m.thread_id = t.id AND m.from_staff = 0 "
           " AND m.read_at IS NULL) AS unread "
           "FROM support_threads t JOIN students s ON s.id = t.student_id JOIN classes c ON c.id = s.class_id "
           "WHERE EXISTS (SELECT 1 FROM support_messages m WHERE m.thread_id = t.id)")
    params = []
    if status in ("open", "closed"):
        sql += " AND t.status = ?"
        params.append(status)
    if q:
        sql += " AND (s.full_name LIKE ? OR s.student_code LIKE ?)"
        params += [f"%{q}%"] * 2
    sql += " ORDER BY (unread > 0) DESC, t.updated_at DESC LIMIT 200"
    return query(sql, tuple(params))
