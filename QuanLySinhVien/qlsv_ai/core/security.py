"""
Bảo mật: CSRF, nạp người dùng, phân quyền theo vai trò, chống dò mật khẩu, mật khẩu tạm.

Nguyên tắc phân quyền: mỗi vai trò có một blueprint riêng (/admin, /teacher, /me).
Blueprint tự kiểm tra vai trò trong before_request nên mọi route mới thêm vào
đều mặc định bị chặn với vai trò khác (từ chối mặc định).
"""
import secrets
import time
from functools import wraps

from flask import abort, g, redirect, request, session, url_for

from .db import query

ROLE_LABEL = {"admin": "Phòng đào tạo", "teacher": "Giảng viên", "student": "Sinh viên"}
ROLE_HOME = {"admin": "admin.dashboard", "teacher": "teacher.dashboard", "student": "student.dashboard"}

# Endpoint được phép khi tài khoản đang bị buộc đổi mật khẩu
FORCE_CHANGE_OK = {"auth.change_password", "auth.logout", "static"}


def csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_hex(16)
    return session["_csrf"]


def check_csrf():
    if request.method == "POST":
        token = session.get("_csrf")
        sent = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
        if not token or not sent or not secrets.compare_digest(token, sent):
            abort(400, "Phiên làm việc đã hết hạn hoặc biểu mẫu không hợp lệ. Vui lòng tải lại trang.")


def load_user():
    g.user = None
    g.student = None
    g.teacher = None
    uid = session.get("user_id")
    if not uid:
        return
    user = query("SELECT * FROM users WHERE id = ? AND active = 1", (uid,), one=True)
    if user is None:                     # bị khóa hoặc xóa: đăng xuất ngay cả phiên đang mở
        session.clear()
        return
    g.user = user
    if user["role"] == "student":
        g.student = query("SELECT s.*, c.code AS class_code, c.major, c.cohort, c.advisor_id "
                          "FROM students s JOIN classes c ON c.id = s.class_id "
                          "WHERE s.user_id = ?", (uid,), one=True)
    elif user["role"] == "teacher":
        g.teacher = query("SELECT * FROM teachers WHERE user_id = ?", (uid,), one=True)


def home_url(user=None):
    user = user or g.user
    return url_for(ROLE_HOME[user["role"]])


def guard_request():
    """Chạy trước mọi request: buộc đổi mật khẩu, chặn tài khoản thiếu hồ sơ."""
    ep = request.endpoint or ""
    if g.user is None or ep == "static":
        return None
    if g.user["must_change"] and ep not in FORCE_CHANGE_OK:
        return redirect(url_for("auth.change_password"))
    return None


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.user is None:
            return redirect(url_for("auth.login", next=request.path))
        return view(*args, **kwargs)
    return wrapped


def role_guard(role):
    """Dùng trong before_request của blueprint: chỉ vai trò `role` được vào."""
    def check():
        if g.user is None:
            if request.method == "GET":
                return redirect(url_for("auth.login", next=request.path))
            abort(401)
        if g.user["role"] != role:
            if request.method == "GET":
                return redirect(home_url())
            abort(403)
        if role == "student" and g.student is None:
            abort(403, "Tài khoản chưa được gắn với hồ sơ sinh viên.")
        if role == "teacher" and g.teacher is None:
            abort(403, "Tài khoản chưa được gắn với hồ sơ giảng viên.")
        return None
    return check


def is_safe_next(url):
    return bool(url) and url.startswith("/") and not url.startswith("//") and "\\" not in url


# ----------------------------------------------------------------------------
# Chống dò mật khẩu: khóa tạm sau nhiều lần sai (bộ nhớ tiến trình)
# ----------------------------------------------------------------------------
FAILED = {}
MAX_FAILS, LOCK_SECONDS = 5, 300


def is_locked(key):
    rec = FAILED.get(key)
    if not rec:
        return False
    if time.time() - rec[1] > LOCK_SECONDS:
        FAILED.pop(key, None)
        return False
    return rec[0] >= MAX_FAILS


def register_fail(key):
    now = time.time()
    rec = FAILED.get(key)
    if not rec or now - rec[1] > LOCK_SECONDS:
        FAILED[key] = [1, now]
    else:
        rec[0] += 1


def clear_fails(key):
    FAILED.pop(key, None)


ALPHABET = "abcdefghijkmnpqrstuvwxyzABCDEFGHJKLMNPQRSTUVWXYZ23456789"


def gen_password(n=10):
    return "".join(secrets.choice(ALPHABET) for _ in range(n))
