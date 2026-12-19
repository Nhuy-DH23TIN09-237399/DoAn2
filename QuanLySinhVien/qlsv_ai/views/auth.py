"""Đăng nhập, đăng xuất, đổi mật khẩu."""
from flask import Blueprint, flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

from core.db import audit, commit, execute, query
from core.security import (clear_fails, home_url, is_locked, is_safe_next, login_required,
                           register_fail)

bp = Blueprint("auth", __name__)


@bp.route("/")
def index():
    if g.user:
        return redirect(home_url())
    return redirect(url_for("auth.login"))


@bp.route("/login", methods=["GET", "POST"])
def login():
    if g.user:
        return redirect(home_url())
    if request.method == "POST":
        username = request.form.get("username", "").strip().lower()
        password = request.form.get("password", "")
        key = (request.remote_addr, username)
        if is_locked(key):
            flash("Bạn đã nhập sai quá 5 lần. Hãy thử lại sau 5 phút.", "error")
            return render_template("auth/login.html", username=username), 429
        user = query("SELECT * FROM users WHERE username = ?", (username,), one=True)
        if user and check_password_hash(user["password_hash"], password):
            if not user["active"]:
                flash("Tài khoản đang bị khóa. Liên hệ Phòng đào tạo để mở khóa.", "error")
                return render_template("auth/login.html", username=username)
            clear_fails(key)
            session.clear()
            session["user_id"] = user["id"]
            execute("UPDATE users SET last_login = datetime('now','localtime') WHERE id = ?", (user["id"],))
            commit()
            nxt = request.args.get("next")
            if is_safe_next(nxt) and not nxt.startswith("/login"):
                return redirect(nxt)
            return redirect(home_url(user))
        register_fail(key)
        flash("Tên đăng nhập hoặc mật khẩu không đúng.", "error")
        return render_template("auth/login.html", username=username)
    return render_template("auth/login.html", username="")


@bp.route("/logout", methods=["POST"])
def logout():
    session.clear()
    flash("Bạn đã đăng xuất.", "success")
    return redirect(url_for("auth.login"))


@bp.route("/password", methods=["GET", "POST"])
@login_required
def change_password():
    if request.method == "POST":
        old = request.form.get("old", "")
        new = request.form.get("new", "")
        confirm = request.form.get("confirm", "")
        if not check_password_hash(g.user["password_hash"], old):
            flash("Mật khẩu hiện tại không đúng.", "error")
        elif len(new) < 8:
            flash("Mật khẩu mới cần ít nhất 8 ký tự.", "error")
        elif new == old:
            flash("Mật khẩu mới phải khác mật khẩu hiện tại.", "error")
        elif new != confirm:
            flash("Hai lần nhập mật khẩu mới không khớp.", "error")
        else:
            execute("UPDATE users SET password_hash = ?, must_change = 0 WHERE id = ?",
                    (generate_password_hash(new), g.user["id"]))
            audit("Đổi mật khẩu")
            commit()
            flash("Đã đổi mật khẩu.", "success")
            return redirect(home_url())
    return render_template("auth/change_password.html", forced=bool(g.user["must_change"]))
