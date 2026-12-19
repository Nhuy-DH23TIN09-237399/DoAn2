"""Giảng viên: lớp học phần mình dạy, nhập điểm, dự báo AI của lớp, cố vấn học tập."""
from flask import Blueprint, abort, flash, g, redirect, render_template, request, url_for

from ai import assistant, predictor
from core.academics import (SECTION_SQL, all_semesters, apply_grade, build_timetable, current_semester, get_section,
                            is_advisor_of, section_roster, student_insight, student_schedule,
                            teacher_can_view_student, teacher_schedule, today_weekday,
                            visible_announcements)
from datetime import date

from core import timetable as tt_mod
from core import attendance as att_mod
from core import exams as exam_mod
from core import standing as standing_mod
from core.db import audit, commit, execute, get_db, query
from core.security import role_guard

from .common import chat_history
from .shared import (RISK_HIGH, gradesheet_export, gradesheet_import, gradesheet_save,
                     teacher_overview)

bp = Blueprint("teacher", __name__, url_prefix="/teacher")
bp.before_request(role_guard("teacher"))


def _my_section(section_id):
    s = get_section(section_id)
    if s is None:
        abort(404)
    if s["teacher_id"] != g.teacher["id"]:
        abort(403)
    return s


@bp.route("/")
def dashboard():
    tid = g.teacher["id"]
    sections, risky, advised, engine = teacher_overview(tid)
    cur = current_semester()
    wd = today_weekday()
    d = date.today()
    today = tt_mod.teacher_sessions(tid, d, d)
    upcoming = tt_mod.changes("(se.teacher_id = ? OR ch.substitute_id = ?) AND (ch.original_date >= ? "
                              "OR ch.makeup_date >= ?)", (tid, tid, d.isoformat(), d.isoformat()))
    top = [r for r in risky if r["pred"]["risk"] in RISK_HIGH][:8]
    return render_template("teacher/dashboard.html", sections=sections, top=top, advised=advised,
                           engine=engine, cur=cur, today=today, today_wd=wd, upcoming=upcoming,
                           n_risk=sum(1 for r in risky if r["pred"]["risk"] in RISK_HIGH),
                           n_students=len({r["student_id"] for r in risky}),
                           news=visible_announcements(g.user, teacher=g.teacher, limit=4))


@bp.route("/sections")
def sections():
    sems = all_semesters()
    cur = current_semester()
    try:
        sem_id = int(request.args.get("semester", cur["id"]))
    except ValueError:
        sem_id = cur["id"]
    rows = query(SECTION_SQL + " WHERE se.teacher_id = ? AND se.semester_id = ? ORDER BY c.name, se.code",
                 (g.teacher["id"], sem_id))
    return render_template("teacher/sections.html", rows=rows, sems=sems, sem_id=sem_id)


@bp.route("/sections/<int:section_id>", methods=["GET", "POST"])
def section(section_id):
    s = _my_section(section_id)
    values = None
    if request.method == "POST":
        if s["grade_status"] != "open":
            flash("Bảng điểm đã nộp hoặc đã khóa nên không thể sửa. Liên hệ Phòng đào tạo nếu cần mở lại.", "error")
            return redirect(url_for("teacher.section", section_id=section_id))
        ok, res, values = gradesheet_save(s, request.form)
        if ok:
            flash(f"Đã lưu điểm ({res} sinh viên thay đổi). Dự báo AI đã được cập nhật theo điểm mới.", "success")
            return redirect(url_for("teacher.section", section_id=section_id))
        for e in res[:12]:
            flash(e, "error")
    return render_template("shared/gradesheet.html", s=s, roster=section_roster(section_id), values=values,
                           absence=att_mod.section_summary(s)[0],
                           editable=s["grade_status"] == "open", base="teacher")


@bp.route("/sections/<int:section_id>/submit", methods=["POST"])
def section_submit(section_id):
    s = _my_section(section_id)
    if s["grade_status"] != "open":
        abort(400, "Bảng điểm không ở trạng thái đang nhập.")
    if s["n_done"] < s["n_students"]:
        flash(f"Còn {s['n_students'] - s['n_done']} sinh viên chưa đủ 3 cột điểm, chưa thể nộp bảng điểm.", "error")
    else:
        execute("UPDATE sections SET grade_status = 'submitted', submitted_at = datetime('now','localtime') "
                "WHERE id = ?", (section_id,))
        audit("Nộp bảng điểm", s["code"])
        commit()
        flash("Đã nộp bảng điểm. Phòng đào tạo sẽ duyệt và khóa.", "success")
    return redirect(url_for("teacher.section", section_id=section_id))


@bp.route("/sections/<int:section_id>/export.csv")
def section_export(section_id):
    return gradesheet_export(_my_section(section_id))


@bp.route("/sections/<int:section_id>/import", methods=["POST"])
def section_import(section_id):
    s = _my_section(section_id)
    if s["grade_status"] != "open":
        abort(400, "Bảng điểm đã nộp hoặc đã khóa.")
    ok, msgs = gradesheet_import(s)
    for m in msgs:
        flash(m, "success" if ok else "error")
    return redirect(url_for("teacher.section", section_id=section_id))


@bp.route("/sections/<int:section_id>/insights")
def section_insights(section_id):
    s = _my_section(section_id)
    rows, engine = predictor.pending_predictions(" AND se.id = ?", (section_id,))
    counts = predictor.risk_summary(rows)
    open_alerts = {r["student_id"] for r in query("SELECT student_id FROM alerts WHERE section_id = ? "
                                                  "AND status != 'resolved'", (section_id,))}
    pass_rate = round(100 * sum(r["pred"]["pass_prob"] for r in rows) / len(rows)) if rows else None
    return render_template("teacher/insights.html", s=s, rows=rows, engine=engine, counts=counts,
                           pass_rate=pass_rate, open_alerts=open_alerts, RISK=predictor.RISK)


@bp.route("/alerts/new", methods=["POST"])
def alert_new():
    try:
        section_id = int(request.form.get("section_id", ""))
        student_id = int(request.form.get("student_id", ""))
    except ValueError:
        abort(400)
    _my_section(section_id)
    if not query("SELECT 1 FROM enrollments WHERE section_id = ? AND student_id = ?",
                 (section_id, student_id), one=True):
        abort(403)
    reason = request.form.get("reason", "").strip()[:400]
    level = request.form.get("level", "Cảnh báo")
    if level not in ("Theo dõi", "Cảnh báo", "Nghiêm trọng"):
        level = "Cảnh báo"
    if not reason:
        flash("Hãy ghi lý do cảnh báo để cố vấn học tập nắm tình hình.", "error")
    else:
        execute("INSERT INTO alerts (student_id, section_id, source, level, reason, created_by) "
                "VALUES (?,?,?,?,?,?)", (student_id, section_id, "teacher", level, reason, g.user["id"]))
        audit("Gửi cảnh báo sớm", f"SV id {student_id}, lớp {section_id}")
        commit()
        flash("Đã gửi cảnh báo sớm đến cố vấn học tập và sinh viên.", "success")
    return redirect(request.referrer or url_for("teacher.section_insights", section_id=section_id))


@bp.route("/schedule")
def schedule():
    sems = all_semesters()
    cur = current_semester()
    try:
        sem_id = int(request.args.get("semester", cur["id"]))
    except ValueError:
        sem_id = cur["id"]
    sem = query("SELECT * FROM semesters WHERE id = ?", (sem_id,), one=True) or cur
    weeks, week = tt_mod.pick_week(sem, request.args.get("week", type=int))
    sessions = tt_mod.teacher_sessions(g.teacher["id"], week["start"], week["end"]) if week else []
    return render_template("teacher/schedule.html", sessions=sessions, tt=tt_mod.build_week(sessions, week),
                           sems=sems, sem_id=sem["id"], weeks=weeks, week=week, today_wd=today_weekday(),
                           week_changes=tt_mod.week_changes(sessions), nav_args={"semester": sem["id"]})


@bp.route("/advising")
def advising():
    classes = query("SELECT * FROM classes WHERE advisor_id = ? ORDER BY cohort DESC", (g.teacher["id"],))
    data = []
    for cl in classes:
        rows, _ = predictor.pending_predictions(" AND cl.id = ?", (cl["id"],))
        risk_by = {}
        for r in rows:
            if r["pred"]["risk"] in RISK_HIGH:
                risk_by.setdefault(r["student_id"], []).append(r)
        students = query(
            "SELECT s.*, ROUND(SUM(CASE WHEN e.total IS NOT NULL THEN e.gpa4 * c.credits END) * 1.0 / "
            "NULLIF(SUM(CASE WHEN e.total IS NOT NULL THEN c.credits END), 0), 2) AS gpa, "
            "SUM(CASE WHEN e.total >= 4 THEN c.credits ELSE 0 END) AS credits, "
            "(SELECT COUNT(*) FROM alerts a WHERE a.student_id = s.id AND a.status != 'resolved') AS n_alerts "
            "FROM students s LEFT JOIN enrollments e ON e.student_id = s.id "
            "LEFT JOIN sections se ON se.id = e.section_id LEFT JOIN courses c ON c.id = se.course_id "
            "WHERE s.class_id = ? GROUP BY s.id ORDER BY s.full_name", (cl["id"],))
        students = sorted([dict(s, risky=risk_by.get(s["id"], [])) for s in students],
                          key=lambda s: (-len(s["risky"]), -(s["n_alerts"] or 0), s["gpa"] or 0))
        alerts = query("SELECT a.*, s.full_name, s.student_code, s.id AS sid, c.name AS course_name, "
                       "u.full_name AS creator FROM alerts a JOIN students s ON s.id = a.student_id "
                       "LEFT JOIN sections se ON se.id = a.section_id LEFT JOIN courses c ON c.id = se.course_id "
                       "LEFT JOIN users u ON u.id = a.created_by "
                       "WHERE s.class_id = ? AND a.status != 'resolved' ORDER BY a.created_at DESC", (cl["id"],))
        standing_fc = [f for f in standing_mod.forecast(get_db(), rows) if f["result"] != "normal"]
        data.append({"cls": cl, "students": students, "alerts": alerts, "standing_fc": standing_fc})
    return render_template("teacher/advising.html", data=data)


@bp.route("/students/<int:student_id>", methods=["GET", "POST"])
def student(student_id):
    tid = g.teacher["id"]
    if not teacher_can_view_student(tid, student_id):
        abort(403)
    advisor = is_advisor_of(tid, student_id)
    ins = student_insight(student_id)
    if ins is None:
        abort(404)
    ai = None
    if request.method == "POST":
        action = request.form.get("action")
        if not advisor:
            abort(403)
        if action == "note":
            content = request.form.get("content", "").strip()[:1000]
            if content:
                execute("INSERT INTO advising_notes (student_id, author_id, content) VALUES (?,?,?)",
                        (student_id, g.user["id"], content))
                commit()
                flash("Đã lưu ghi chú tư vấn.", "success")
            return redirect(url_for("teacher.student", student_id=student_id))
        if action == "advise":
            ai = assistant.advise_for_advisor(ins, student_schedule(student_id, current_semester()["id"]))
            commit()
    notes = query("SELECT n.*, u.full_name AS author FROM advising_notes n LEFT JOIN users u ON u.id = n.author_id "
                  "WHERE n.student_id = ? ORDER BY n.created_at DESC", (student_id,)) if advisor else []
    alerts = query("SELECT a.*, c.name AS course_name, u.full_name AS creator FROM alerts a "
                   "LEFT JOIN sections se ON se.id = a.section_id LEFT JOIN courses c ON c.id = se.course_id "
                   "LEFT JOIN users u ON u.id = a.created_by WHERE a.student_id = ? "
                   "ORDER BY a.status = 'resolved', a.created_at DESC", (student_id,))
    return render_template("shared/student_detail.html", ins=ins, s=ins["student"], notes=notes,
                           alerts=alerts, ai=ai, advisor=advisor, base="teacher", llm=assistant.llm_status())


@bp.route("/alerts/<int:alert_id>", methods=["POST"])
def alert_update(alert_id):
    a = query("SELECT * FROM alerts WHERE id = ?", (alert_id,), one=True)
    if a is None:
        abort(404)
    if not is_advisor_of(g.teacher["id"], a["student_id"]):
        abort(403)
    status = request.form.get("status")
    if status not in ("new", "in_progress", "resolved"):
        abort(400)
    execute("UPDATE alerts SET status = ?, handled_note = ?, updated_at = datetime('now','localtime') WHERE id = ?",
            (status, request.form.get("note", "").strip()[:500] or a["handled_note"], alert_id))
    audit("Xử lý cảnh báo", f"#{alert_id} -> {status}")
    commit()
    flash("Đã cập nhật cảnh báo.", "success")
    return redirect(request.referrer or url_for("teacher.advising"))


@bp.route("/assistant", endpoint="assistant")
def assistant_page():
    return render_template("shared/assistant.html", history=chat_history(g.user["id"]),
                           llm=assistant.llm_status(),
                           suggestions=["Sinh viên nào cần quan tâm nhất?", "Tiến độ nhập điểm các lớp",
                                        "Tình hình lớp cố vấn của tôi", "Gợi ý cách hỗ trợ nhóm sinh viên rủi ro cao"])


@bp.route("/announcements", methods=["GET", "POST"])
def announcements():
    tid = g.teacher["id"]
    cur = current_semester()
    my_sections = query("SELECT se.id, se.code, c.name FROM sections se JOIN courses c ON c.id = se.course_id "
                        "WHERE se.teacher_id = ? AND se.semester_id = ? ORDER BY se.code", (tid, cur["id"]))
    my_classes = query("SELECT id, code FROM classes WHERE advisor_id = ?", (tid,))
    allowed = {f"section:{s['id']}" for s in my_sections} | {f"class:{c['id']}" for c in my_classes}
    if request.method == "POST":
        title = request.form.get("title", "").strip()[:150]
        body = request.form.get("body", "").strip()[:3000]
        audience = request.form.get("audience", "")
        if audience not in allowed:
            flash("Chỉ gửi được cho lớp học phần mình dạy hoặc lớp mình cố vấn.", "error")
        elif not title or not body:
            flash("Hãy nhập tiêu đề và nội dung.", "error")
        else:
            execute("INSERT INTO announcements (title, body, audience, author_id) VALUES (?,?,?,?)",
                    (title, body, audience, g.user["id"]))
            audit("Đăng thông báo", title)
            commit()
            flash("Đã đăng thông báo.", "success")
            return redirect(url_for("teacher.announcements"))
    return render_template("teacher/announcements.html", my_sections=my_sections, my_classes=my_classes,
                           items=visible_announcements(g.user, teacher=g.teacher, limit=40))


# ----------------------------------------------------------------------------
# ĐIỂM DANH
# ----------------------------------------------------------------------------
@bp.route("/attendance")
def attendance_today():
    """Các lớp học kỳ hiện tại: buổi hôm nay, buổi đã qua chưa điểm danh, số SV cấm thi / sát ngưỡng."""
    rows = []
    d = date.today()
    for s in query(SECTION_SQL + " WHERE se.teacher_id = ? AND sm.is_current = 1 ORDER BY c.name", (g.teacher["id"],)):
        held = att_mod.held_sessions(s)
        summary, planned = att_mod.section_summary(s)
        rows.append({"s": s, "held": len(held), "planned": planned,
                     "missing": [x for x in held if not x["taken"]],
                     "today": next((x for x in held if x["date"] == d), None),
                     "banned": sum(1 for v in summary.values() if v["banned"]),
                     "near": sum(1 for v in summary.values() if v["near"])})
    return render_template("teacher/attendance_list.html", rows=rows)


def _pick_session(held, key):
    if key:
        for x in held:
            if f"{x['date'].isoformat()}:{x['start_period']}" == key:
                return x
    d = date.today()
    return (next((x for x in held if x["date"] == d), None)
            or next((x for x in reversed(held) if not x["taken"]), None)
            or (held[-1] if held else None))


@bp.route("/sections/<int:section_id>/attendance", methods=["GET", "POST"])
def attendance(section_id):
    s = _my_section(section_id)
    held = att_mod.held_sessions(s)
    sel = _pick_session(held, request.values.get("session"))
    roster = section_roster(section_id)
    if request.method == "POST":
        if not s["is_current"] or sel is None:
            abort(400, "Chỉ điểm danh được buổi học đã diễn ra của học kỳ hiện tại.")
        statuses = {}
        for e in roster:
            st = request.form.get(f"st_{e['id']}", "present")
            if st not in att_mod.STATUS:
                abort(400, "Trạng thái điểm danh không hợp lệ.")
            statuses[e["id"]] = st
        att_mod.save(s, sel, statuses, g.user["id"])
        absent = sum(1 for v in statuses.values() if v in ("absent", "excused"))
        audit("Điểm danh", f"{s['code']} ngày {sel['date']:%d/%m/%Y}: vắng {absent}/{len(statuses)}")
        commit()
        flash(f"Đã lưu điểm danh buổi {sel['date']:%d/%m/%Y}: {absent} sinh viên vắng.", "success")
        return redirect(url_for("teacher.attendance", section_id=section_id,
                                session=f"{sel['date'].isoformat()}:{sel['start_period']}"))
    summary, planned = att_mod.section_summary(s)
    current = att_mod.records_for(sel["session_id"]) if sel and sel["taken"] else {}
    return render_template("teacher/attendance.html", s=s, held=held, sel=sel, roster=roster, summary=summary,
                           planned=planned, current=current, STATUS=att_mod.STATUS)


@bp.route("/sections/<int:section_id>/attendance/apply", methods=["POST"])
def attendance_apply(section_id):
    """Chép điểm chuyên cần gợi ý (từ điểm danh) vào bảng điểm."""
    s = _my_section(section_id)
    if s["grade_status"] != "open":
        abort(400, "Bảng điểm đã nộp hoặc đã khóa.")
    summary, _ = att_mod.section_summary(s)
    n = 0
    for e in section_roster(section_id):
        sc = summary.get(e["id"], {}).get("score")
        if sc is not None and sc != e["attendance"]:
            total, letter, gpa4 = apply_grade(sc, e["midterm"], e["final"])
            execute("UPDATE enrollments SET attendance = ?, total = ?, letter = ?, gpa4 = ?, "
                    "updated_at = datetime('now','localtime') WHERE id = ?", (sc, total, letter, gpa4, e["id"]))
            n += 1
    audit("Cập nhật chuyên cần từ điểm danh", f"{s['code']}: {n} sinh viên")
    commit()
    flash(f"Đã cập nhật điểm chuyên cần cho {n} sinh viên theo dữ liệu điểm danh.", "success")
    return redirect(url_for("teacher.section", section_id=section_id))


@bp.route("/exams")
def exams():
    cur = current_semester()
    rows = exam_mod.list_exams(get_db(), "se.teacher_id = ? AND se.semester_id = ?", (g.teacher["id"], cur["id"]))
    banned = {}
    for r in rows:
        sec = {"id": r["section_id"], "semester_id": r["semester_id"]}
        summary, _ = att_mod.section_summary(sec)
        banned[r["section_id"]] = sum(1 for v in summary.values() if v["banned"])
    return render_template("teacher/exams.html", rows=rows, banned=banned, cur=cur)
