"""Cổng sinh viên: chỉ xem dữ liệu của chính mình."""
from datetime import date, timedelta

from flask import Blueprint, abort, flash, g, jsonify, redirect, render_template, request, url_for

from ai import assistant, predictor
from core import attendance as att_mod
from core import exams as exam_mod
from core import grading
from core import registration as reg
from core import standing as standing_mod
from core.academics import (all_semesters, build_timetable, current_semester, student_insight,
                            student_schedule, today_weekday, visible_announcements)
from core import support as support_mod
from core import timetable as tt_mod
from core.db import audit, commit, execute, get_db, query, scalar
from core.security import role_guard

from .common import chat_history

bp = Blueprint("student", __name__, url_prefix="/me")
bp.before_request(role_guard("student"))


@bp.route("/")
def dashboard():
    sid = g.student["id"]
    ins = student_insight(sid)
    cur = current_semester()
    d = date.today()
    sessions = tt_mod.student_sessions(sid, d, d + timedelta(days=1))
    wd = today_weekday()
    tomorrow = wd + 1 if wd < 8 else 2
    alerts = query("SELECT a.*, c.name AS course_name FROM alerts a LEFT JOIN sections se ON se.id = a.section_id "
                   "LEFT JOIN courses c ON c.id = se.course_id WHERE a.student_id = ? AND a.status != 'resolved' "
                   "ORDER BY a.created_at DESC", (sid,))
    reg_sem = reg.registration_semester()
    reg_info = None
    if reg_sem and reg.window(reg_sem) == "open":
        reg_info = {"sem": reg_sem, "credits": sum(m["credits"] for m in reg.registered(sid, reg_sem["id"]))}
    return render_template("student/dashboard.html", ins=ins, cur=cur, alerts=alerts, reg_info=reg_info,
                           today_classes=[e for e in sessions if e["date"] == d],
                           tomorrow_classes=[e for e in sessions if e["date"] == d + timedelta(days=1)],
                           today_wd=wd, tomorrow_wd=tomorrow,
                           news=visible_announcements(g.user, student=g.student, limit=4))


@bp.route("/results")
def results():
    sid = g.student["id"]
    ins = student_insight(sid, with_ai=False)
    standings = standing_mod.standings(get_db(), "a.student_id = ?", (sid,))
    standings.sort(key=lambda r: r["semester_id"], reverse=True)
    return render_template("student/results.html", ins=ins, standings=standings)


@bp.route("/predictions", methods=["GET", "POST"])
def predictions():
    sid = g.student["id"]
    ins = student_insight(sid)
    ai = None
    if request.method == "POST":
        sched = student_schedule(sid, current_semester()["id"])
        ai = assistant.explain_for_student(ins, sched)
        commit()
    weights = {"att": grading.W_ATT, "mid": grading.W_MID, "fin": grading.W_FIN}
    rows, _ = predictor.pending_predictions(" AND s.id = ?", (sid,))
    fc = standing_mod.forecast(get_db(), rows)
    return render_template("student/predictions.html", ins=ins, ai=ai, weights=weights,
                           llm=assistant.llm_status(), scale=grading.SCALE,
                           standing_fc=fc[0] if fc else None, last_standing=standing_mod.last_standing(get_db(), sid))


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
    sessions = tt_mod.student_sessions(g.student["id"], week["start"], week["end"]) if week else []
    return render_template("student/schedule.html", sessions=sessions, tt=tt_mod.build_week(sessions, week),
                           sems=sems, sem_id=sem["id"], weeks=weeks, week=week, today_wd=today_weekday(),
                           week_changes=tt_mod.week_changes(sessions), nav_args={"semester": sem["id"]})


@bp.route("/assistant", endpoint="assistant")
def assistant_page():
    return render_template("shared/assistant.html", history=chat_history(g.user["id"]),
                           llm=assistant.llm_status(),
                           suggestions=["Môn nào có nguy cơ rớt?", "Gợi ý kế hoạch ôn tập tuần này",
                                        "Dự đoán GPA học kỳ này", "Hôm nay mình học gì?",
                                        "Vì sao mô hình dự đoán như vậy?"])



# ----------------------------------------------------------------------------
# BÓNG CHAT: trao đổi trực tiếp với Phòng đào tạo (người với người, không qua AI)
# ----------------------------------------------------------------------------
@bp.route("/support/messages")
def support_messages():
    t = support_mod.thread_for_student(g.student["id"])
    if t is None:
        return jsonify(messages=[], status="none", unread=0, seen=False)
    if request.args.get("count") == "1":           # khung chat đang thu nhỏ: chỉ cần số tin chưa đọc
        return jsonify(messages=[], status=t["status"], unread=support_mod.unread_for_student(g.student["id"]))
    if request.args.get("read") == "1":
        support_mod.mark_read(t["id"], staff_messages=True)
    after = request.args.get("after", 0, type=int)
    msgs = [support_mod.serialize(m, viewer_is_staff=False) for m in support_mod.messages(t["id"], after)]
    seen = scalar("SELECT read_at IS NOT NULL FROM support_messages WHERE thread_id = ? AND from_staff = 0 "
                  "ORDER BY id DESC LIMIT 1", (t["id"],))
    return jsonify(messages=msgs, status=t["status"], unread=support_mod.unread_for_student(g.student["id"]),
                   seen=bool(seen))


@bp.route("/support/send", methods=["POST"])
def support_send():
    body, err = support_mod.check_limits(g.user["id"], request.form.get("message"))
    if err:
        return jsonify(error=err), 400
    support_mod.student_send(g.student, g.user, body, request.form.get("topic"))
    return jsonify(ok=True)


# ----------------------------------------------------------------------------
# ĐĂNG KÝ HỌC PHẦN (có dự báo AI trước khi đăng ký)
# ----------------------------------------------------------------------------
@bp.route("/registration", methods=["GET", "POST"])
def registration():
    sid = g.student["id"]
    sem = reg.registration_semester()
    if sem is None:
        return render_template("student/registration.html", sem=None)
    state = reg.window(sem)
    offers = reg.offerings(sem["id"])
    by_id = {o["id"]: o for o in offers}
    lim, best = reg.limits(sid), reg.history(sid)
    if request.method == "POST":
        if state != "open":
            abort(400, "Đợt đăng ký học phần không mở.")
        section_id = request.form.get("section_id", type=int)
        offer = by_id.get(section_id)
        if offer is None:
            abort(404)
        if request.form.get("action") == "drop":
            if reg.drop(sid, section_id):
                audit("Hủy đăng ký học phần", offer["code"])
                commit()
                flash(f"Đã hủy đăng ký {offer['course_name']} ({offer['code']}).", "success")
            else:
                flash("Không hủy được lớp học phần này.", "error")
        else:
            errs = reg.check(sid, offer, by_id, reg.registered(sid, sem["id"]), lim, best)
            if errs:
                for e in errs:
                    flash(e, "error")
            else:
                reg.register(sid, section_id)
                audit("Đăng ký học phần", offer["code"])
                commit()
                flash(f"Đã đăng ký {offer['course_name']} ({offer['code']}).", "success")
        return redirect(url_for("student.registration"))

    mine = reg.registered(sid, sem["id"])
    mine_ids = {m["id"] for m in mine}
    credits = sum(m["credits"] for m in mine)
    for o in offers:
        o["mine"] = o["id"] in mine_ids
        o["errors"] = [] if o["mine"] else reg.check(sid, o, by_id, mine, lim, best)
        o["retake"] = o["course_id"] in best and best[o["course_id"]] < grading.PASS_SCORE
        o["passed"] = best.get(o["course_id"], -1) >= grading.PASS_SCORE
        o["group"] = ("plan" if o["class_id"] == g.student["class_id"] else
                      "retake" if o["class_id"] is None else "other")
    # Dự báo: môn đã đăng ký (cả học kỳ) + từng môn nếu đăng ký thêm
    preds, engine = predictor.predict_for_ids([m["enrollment_id"] for m in mine])
    for m in mine:
        m["pred"] = preds.get(m["enrollment_id"])
    todo = {o["course_id"]: {"id": o["course_id"], "code": o["course_code"], "credits": o["credits"]}
            for o in offers if not o["mine"] and not o["passed"] and o["course_id"] not in {m["course_id"] for m in mine}}
    hyp, engine2 = predictor.predict_hypothetical(sid, list(todo.values()), sem["start_date"])
    known = {r["course_id"] for r in query("SELECT se.course_id FROM enrollments e JOIN sections se ON se.id = e.section_id "
                                           "WHERE e.total IS NOT NULL GROUP BY se.course_id HAVING COUNT(*) >= 3")}
    for o in offers:
        o["new_course"] = o["course_id"] not in known
    for o in offers:
        o["pred"] = hyp.get(o["course_id"]) if not o["mine"] else next(
            (m["pred"] for m in mine if m["id"] == o["id"]), None)
    sem_gpa = grading.weighted_gpa((m["pred"]["pred_gpa4"], m["credits"]) for m in mine if m.get("pred"))
    risky = [m for m in mine if m.get("pred") and m["pred"]["risk"] in ("high", "critical", "impossible")]
    groups = [("plan", "Theo kế hoạch đào tạo của lớp"), ("retake", "Lớp học lại, học cải thiện"),
              ("other", "Lớp học phần của lớp khác")]
    return render_template("student/registration.html", sem=sem, state=state, offers=offers, mine=mine,
                           credits=credits, lim=lim, engine=engine or engine2, sem_gpa=sem_gpa, risky=risky,
                           groups=groups)


@bp.route("/attendance")
def attendance():
    sid = g.student["id"]
    cur = current_semester()
    summary = att_mod.student_summary(sid, cur["id"])
    rows = [dict(r) for r in query(
        "SELECT e.id, c.name AS course_name, c.code AS course_code, se.code AS section_code FROM enrollments e "
        "JOIN sections se ON se.id = e.section_id JOIN courses c ON c.id = se.course_id "
        "WHERE e.student_id = ? AND se.semester_id = ? ORDER BY c.name", (sid, cur["id"]))]
    log = {}
    for r in query("SELECT r.enrollment_id, r.status, s.session_date FROM attendance_records r "
                   "JOIN attendance_sessions s ON s.id = r.session_id JOIN enrollments e ON e.id = r.enrollment_id "
                   "WHERE e.student_id = ? ORDER BY s.session_date", (sid,)):
        log.setdefault(r["enrollment_id"], []).append(r)
    for r in rows:
        r["sum"] = summary.get(r["id"])
        r["log"] = log.get(r["id"], [])
    return render_template("student/attendance.html", rows=rows, cur=cur, STATUS=att_mod.STATUS)


@bp.route("/exams")
def exams():
    sid = g.student["id"]
    cur = current_semester()
    rows = exam_mod.list_exams(get_db(), "se.semester_id = ? AND se.id IN (SELECT section_id FROM enrollments "
                                         "WHERE student_id = ?)", (cur["id"], sid))
    summary = att_mod.student_summary(sid, cur["id"])
    eid = {r["section_id"]: r["id"] for r in query("SELECT e.id, e.section_id FROM enrollments e JOIN sections se "
                                                   "ON se.id = e.section_id WHERE e.student_id = ? AND se.semester_id = ?",
                                                   (sid, cur["id"]))}
    for r in rows:
        r["att"] = summary.get(eid.get(r["section_id"]))
    unscheduled = query("SELECT c.name FROM enrollments e JOIN sections se ON se.id = e.section_id "
                        "JOIN courses c ON c.id = se.course_id WHERE e.student_id = ? AND se.semester_id = ? "
                        "AND se.id NOT IN (SELECT section_id FROM exams)", (sid, cur["id"]))
    return render_template("student/exams.html", rows=rows, cur=cur, unscheduled=unscheduled)


# ----------------------------------------------------------------------------
# PHÚC KHẢO
# ----------------------------------------------------------------------------
def _regrade_semester():
    today = date.today().isoformat()
    return query("SELECT * FROM semesters WHERE regrade_open IS NOT NULL AND regrade_open <= ? "
                 "AND regrade_close >= ? ORDER BY start_date DESC LIMIT 1", (today, today), one=True)


@bp.route("/regrades", methods=["GET", "POST"])
def regrades():
    sid = g.student["id"]
    sem = _regrade_semester()
    if request.method == "POST":
        if sem is None:
            abort(400, "Không trong thời gian nhận đơn phúc khảo.")
        eid = request.form.get("enrollment_id", type=int)
        reason = (request.form.get("reason") or "").strip()
        row = query("SELECT e.id, e.final, c.name FROM enrollments e JOIN sections se ON se.id = e.section_id "
                    "JOIN courses c ON c.id = se.course_id WHERE e.id = ? AND e.student_id = ? AND se.semester_id = ? "
                    "AND e.final IS NOT NULL", (eid, sid, sem["id"]), one=True)
        if row is None:
            abort(404)
        if not 10 <= len(reason) <= 600:
            flash("Lý do phúc khảo cần từ 10 đến 600 ký tự.", "error")
        elif query("SELECT 1 FROM regrade_requests WHERE enrollment_id = ?", (eid,), one=True):
            flash("Môn này đã có đơn phúc khảo.", "error")
        else:
            execute("INSERT INTO regrade_requests (enrollment_id, reason, old_final) VALUES (?,?,?)",
                    (eid, reason, row["final"]))
            audit("Gửi đơn phúc khảo", row["name"])
            commit()
            flash(f"Đã gửi đơn phúc khảo môn {row['name']}. Kết quả sẽ báo tại trang này.", "success")
        return redirect(url_for("student.regrades"))
    courses = []
    if sem:
        courses = query("SELECT e.id, e.final, e.total, e.letter, c.name AS course_name, c.code AS course_code, "
                        "(SELECT status FROM regrade_requests r WHERE r.enrollment_id = e.id) AS req "
                        "FROM enrollments e JOIN sections se ON se.id = e.section_id JOIN courses c ON c.id = se.course_id "
                        "WHERE e.student_id = ? AND se.semester_id = ? AND e.final IS NOT NULL ORDER BY c.name",
                        (sid, sem["id"]))
    mine = query("SELECT r.*, c.name AS course_name, sm.code AS semester, e.final AS cur_final, e.total, e.letter "
                 "FROM regrade_requests r JOIN enrollments e ON e.id = r.enrollment_id JOIN sections se "
                 "ON se.id = e.section_id JOIN courses c ON c.id = se.course_id JOIN semesters sm ON sm.id = se.semester_id "
                 "WHERE e.student_id = ? ORDER BY r.created_at DESC", (sid,))
    return render_template("student/regrades.html", sem=sem, courses=courses, mine=mine)
