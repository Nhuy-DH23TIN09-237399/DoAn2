"""Trang dùng chung cho mọi vai trò: thông báo, hồ sơ, giới thiệu AI, API trợ lý AI."""
import re

from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, url_for

from ai import assistant, predictor
from core.academics import (current_semester, student_insight, student_schedule, visible_announcements)
from core.db import audit, commit, execute, query
from core.security import login_required

from .shared import teacher_overview

bp = Blueprint("common", __name__)
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^(0|\+84)\d{8,10}$")


@bp.route("/notifications")
@login_required
def notifications():
    items = visible_announcements(g.user, student=g.student, teacher=g.teacher, limit=50)
    alerts = []
    if g.student:
        alerts = query("SELECT a.*, c.name AS course_name FROM alerts a LEFT JOIN sections se ON se.id = a.section_id "
                       "LEFT JOIN courses c ON c.id = se.course_id WHERE a.student_id = ? "
                       "ORDER BY a.status = 'resolved', a.created_at DESC", (g.student["id"],))
    return render_template("shared/notifications.html", items=items, alerts=alerts)


@bp.route("/about-ai")
@login_required
def about_ai():
    run = predictor.active_run()
    return render_template("shared/about_ai.html", run=run, llm=assistant.llm_status(),
                           features=predictor.FEATURES, sklearn=predictor.sklearn_available())


@bp.route("/profile", methods=["GET", "POST"])
@login_required
def profile():
    if request.method == "POST" and g.user["role"] in ("student", "teacher"):
        email = request.form.get("email", "").strip()
        phone = request.form.get("phone", "").strip()
        address = request.form.get("address", "").strip()
        errors = []
        if email and not EMAIL_RE.match(email):
            errors.append("Email không hợp lệ.")
        if phone and not PHONE_RE.match(phone):
            errors.append("Số điện thoại không hợp lệ (ví dụ 0912345678).")
        if errors:
            for e in errors:
                flash(e, "error")
        else:
            if g.student:
                execute("UPDATE students SET email = ?, phone = ?, address = ? WHERE id = ?",
                        (email, phone, address, g.student["id"]))
            else:
                execute("UPDATE teachers SET email = ?, phone = ? WHERE id = ?", (email, phone, g.teacher["id"]))
            audit("Cập nhật hồ sơ cá nhân")
            commit()
            flash("Đã lưu thông tin liên hệ.", "success")
            return redirect(url_for("common.profile"))
    person = None
    if g.student:
        from core.academics import student_profile
        person = student_profile(g.student["id"])
    elif g.teacher:
        person = query("SELECT * FROM teachers WHERE id = ?", (g.teacher["id"],), one=True)
    return render_template("shared/profile.html", person=person)


# ----------------------------------------------------------------------------
# TRỢ LÝ AI (chat giới hạn phạm vi)
# ----------------------------------------------------------------------------
@bp.route("/api/chat", methods=["POST"])
@login_required
def api_chat():
    msg = request.form.get("message", "")
    role = g.user["role"]
    if role == "student":
        sid = g.student["id"]
        ins = student_insight(sid)
        from datetime import date, timedelta
        from core import timetable as tt_mod
        sched = tt_mod.student_sessions(sid, date.today(), date.today() + timedelta(days=6))
        res = assistant.chat(g.user, msg,
                             lambda: (assistant.student_context(ins, sched), {}),
                             lambda m: assistant.rule_student(m, ins, sched),
                             assistant.STUDENT_SYSTEM)
    elif role == "teacher":
        sections, risky, advised, _ = teacher_overview(g.teacher["id"])
        res = assistant.chat(g.user, msg,
                             lambda: assistant.teacher_context(g.teacher, sections, risky, advised),
                             lambda m: assistant.rule_teacher(m, sections, risky, advised),
                             assistant.TEACHER_SYSTEM)
    else:
        abort(403)
    commit()
    return jsonify(res)


@bp.route("/chat/clear", methods=["POST"])
@login_required
def chat_clear():
    execute("DELETE FROM chat_messages WHERE user_id = ?", (g.user["id"],))
    commit()
    flash("Đã xóa lịch sử trò chuyện.", "success")
    return redirect(request.referrer or url_for("auth.index"))


def chat_history(user_id, limit=30):
    rows = query("SELECT * FROM chat_messages WHERE user_id = ? ORDER BY id DESC LIMIT ?", (user_id, limit))
    return list(reversed(rows))
