"""
Dữ liệu mẫu cho demo: 10 giảng viên, 3 lớp sinh hoạt (90 sinh viên), 30 môn, 6 học kỳ
(4 học kỳ đã có điểm và đã xét học vụ + học kỳ hiện tại đang học, có điểm danh và lịch thi + học kỳ tới đang
mở đăng ký học phần), lớp học phần, lịch học, thông báo, đơn phúc khảo.

Điểm được sinh từ "năng lực tiềm ẩn" của sinh viên và "độ khó" của môn để mô hình học máy
có quy luật thật để học. Học kỳ được tính tương đối theo ngày chạy nên demo luôn "đang diễn ra".
"""
import math
import random
from datetime import date, timedelta

from werkzeug.security import generate_password_hash

from . import exams, grading, standing
from .academics import semester_code_for
from .attendance import suggested_score
from .db import DEFAULT_SETTINGS

TEACHERS = [
    ("GV01", "Nguyễn Văn An", "ThS.", "Bộ môn Kỹ thuật phần mềm"),
    ("GV02", "Trần Quốc Bảo", "TS.", "Bộ môn Khoa học máy tính"),
    ("GV03", "Lê Thị Cúc", "ThS.", "Bộ môn Hệ thống thông tin"),
    ("GV04", "Phạm Minh Đức", "ThS.", "Bộ môn Kỹ thuật phần mềm"),
    ("GV05", "Võ Thanh Hà", "TS.", "Bộ môn Toán"),
    ("GV06", "Đặng Hoàng Kiên", "ThS.", "Bộ môn Toán"),
    ("GV07", "Bùi Ngọc Lan", "ThS.", "Khoa Ngoại ngữ"),
    ("GV08", "Huỳnh Gia Minh", "TS.", "Bộ môn Vật lý"),
    ("GV09", "Ngô Thị Phương", "ThS.", "Khoa Lý luận chính trị"),
    ("GV10", "Đỗ Quang Trí", "ThS.", "Bộ môn Mạng máy tính"),
]

# (mã, tên, tín chỉ, nhóm, độ khó, giảng viên) theo học kỳ của chương trình đào tạo
CURRICULUM = [
    [("INT1001", "Nhập môn lập trình", 3, "Cơ sở ngành", 0.1, "GV01"),
     ("MAT1001", "Giải tích 1", 3, "Đại cương", 0.5, "GV05"),
     ("ENG1001", "Tiếng Anh 1", 3, "Đại cương", -0.1, "GV07"),
     ("POL1001", "Triết học Mác – Lênin", 3, "Đại cương", -0.3, "GV09"),
     ("INT1002", "Nhập môn Công nghệ thông tin", 2, "Cơ sở ngành", -0.5, "GV03")],
    [("INT1003", "Kỹ thuật lập trình", 3, "Cơ sở ngành", 0.2, "GV01"),
     ("MAT1002", "Đại số tuyến tính", 3, "Đại cương", 0.4, "GV05"),
     ("ENG1002", "Tiếng Anh 2", 3, "Đại cương", 0.0, "GV07"),
     ("PHY1001", "Vật lý đại cương", 3, "Đại cương", 0.3, "GV08"),
     ("POL1002", "Kinh tế chính trị Mác – Lênin", 2, "Đại cương", -0.3, "GV09")],
    [("INT2001", "Cấu trúc dữ liệu và giải thuật", 4, "Cơ sở ngành", 0.6, "GV02"),
     ("MAT2001", "Toán rời rạc", 3, "Cơ sở ngành", 0.5, "GV05"),
     ("INT2002", "Kiến trúc máy tính", 3, "Cơ sở ngành", 0.2, "GV10"),
     ("MAT2002", "Xác suất thống kê", 3, "Đại cương", 0.3, "GV06"),
     ("INT2003", "Lập trình hướng đối tượng", 3, "Cơ sở ngành", 0.2, "GV04")],
    [("INT2004", "Cơ sở dữ liệu", 3, "Cơ sở ngành", 0.0, "GV03"),
     ("INT2005", "Mạng máy tính", 3, "Cơ sở ngành", 0.1, "GV10"),
     ("INT2006", "Hệ điều hành", 3, "Cơ sở ngành", 0.3, "GV10"),
     ("INT2007", "Phân tích thiết kế hệ thống", 3, "Cơ sở ngành", -0.1, "GV03"),
     ("INT2008", "Lập trình Java", 3, "Cơ sở ngành", 0.1, "GV04")],
    [("INT3001", "Lập trình web", 3, "Chuyên ngành", -0.1, "GV04"),
     ("INT3002", "Trí tuệ nhân tạo", 3, "Chuyên ngành", 0.3, "GV02"),
     ("INT3003", "Công nghệ phần mềm", 3, "Chuyên ngành", -0.2, "GV01"),
     ("INT3004", "An toàn thông tin", 3, "Chuyên ngành", 0.1, "GV10"),
     ("INT3005", "Học máy", 3, "Chuyên ngành", 0.4, "GV02")],
    [("INT3006", "Phát triển ứng dụng di động", 3, "Chuyên ngành", 0.1, "GV04"),
     ("INT3007", "Điện toán đám mây", 3, "Chuyên ngành", 0.2, "GV10"),
     ("INT3008", "Kiểm thử phần mềm", 3, "Chuyên ngành", -0.1, "GV01"),
     ("INT3009", "Khai phá dữ liệu", 3, "Chuyên ngành", 0.3, "GV02"),
     ("INT3010", "Quản trị dự án phần mềm", 2, "Chuyên ngành", -0.2, "GV03")],
]

HO = ["Nguyễn", "Trần", "Lê", "Phạm", "Hoàng", "Huỳnh", "Phan", "Vũ", "Võ", "Đặng", "Bùi", "Đỗ",
      "Hồ", "Ngô", "Dương", "Lý"]
DEM_NAM = ["Văn", "Minh", "Quốc", "Gia", "Hoàng", "Đức", "Thành", "Hữu", "Tấn", "Nhật"]
DEM_NU = ["Thị", "Ngọc", "Thu", "Bảo", "Khánh", "Mai", "Thanh", "Phương", "Hồng", "Tú"]
TEN_NAM = ["An", "Bình", "Dũng", "Khoa", "Nam", "Phúc", "Quân", "Huy", "Long", "Tuấn", "Hiếu",
           "Kiên", "Sơn", "Thịnh", "Vinh", "Khang", "Đạt", "Toàn"]
TEN_NU = ["Châu", "Hà", "Lan", "Trang", "Vy", "Linh", "Ngân", "Thảo", "Yến", "Hân", "Nhi",
          "Quyên", "Uyên", "My", "Như", "Tiên"]
TINH = ["An Giang", "Cần Thơ", "TP. Hồ Chí Minh", "Đồng Tháp", "Vĩnh Long", "Cà Mau", "Tây Ninh"]

SLOTS = [(1, 3), (4, 6), (7, 9)]
ROOMS = ["A101", "A102", "A103", "A201", "A202", "B101", "B102", "B203", "C301", "C302"]


def _semester_dates(code):
    term, years = code.split(" ")
    y1 = int(years.split("-")[0])
    if term == "HK1":
        return f"{y1}-09-05", f"{y1 + 1}-01-15"
    return f"{y1 + 1}-02-20", f"{y1 + 1}-06-30"


def _previous(code):
    term, years = code.split(" ")
    y1 = int(years.split("-")[0])
    if term == "HK2":
        return f"HK1 {y1}-{y1 + 1}"
    return f"HK2 {y1 - 1}-{y1}"


def _clip(v, step=0.1):
    v = min(10.0, max(0.0, v))
    return round(round(v / step) * step, 1)


def _next(code):
    term, years = code.split(" ")
    y1 = int(years.split("-")[0])
    if term == "HK1":
        return f"HK2 {y1}-{y1 + 1}"
    return f"HK1 {y1 + 1}-{y1 + 2}"


def _teach_dates(sem_code, weekday, upto=None):
    """Các ngày có buổi học (thứ `weekday`) trong thời gian giảng dạy của học kỳ (trừ 2 tuần thi cuối)."""
    s, e = _semester_dates(sem_code)
    start = date.fromisoformat(s)
    end = date.fromisoformat(e) - timedelta(days=14)
    if upto:
        end = min(end, upto)
    d = start + timedelta(days=(weekday - (start.weekday() + 2)) % 7)
    out = []
    while d <= end:
        out.append(d)
        d += timedelta(days=7)
    return out


def _attendance(rnd, engagement, shock, n, p_extra=0.0):
    """Trạng thái điểm danh n buổi; sinh viên ít chuyên cần vắng nhiều hơn."""
    p_abs = min(0.3, 1 / (1 + math.exp(3.6 + 0.8 * engagement + 0.3 * shock)) + p_extra)
    p_late = max(0.02, 0.06 - 0.02 * engagement)
    out = []
    for _ in range(n):
        u = rnd.random()
        out.append("absent" if u < p_abs else "excused" if u < p_abs + 0.02 else
                   "late" if u < p_abs + 0.02 + p_late else "present")
    return out


def _att_stats(statuses):
    return {"taken": len(statuses), "absent": statuses.count("absent"),
            "excused": statuses.count("excused"), "late": statuses.count("late")}


def _place(ex, sections, slots=SLOTS):
    """Xếp lịch tham lam cho các lớp học phần của MỘT học kỳ: không trùng phòng / giảng viên / lớp."""
    used = set()
    for sec in sections:
        placed = False
        for wd in range(2, 8):
            for s, e in sec.get("slots", slots):
                if (wd, s, "class", sec["class"]) in used or (wd, s, "gv", sec["teacher"]) in used:
                    continue
                room = next((r for r in ROOMS if (wd, s, "room", r) not in used), None)
                if room is None:
                    continue
                used.update({(wd, s, "class", sec["class"]), (wd, s, "gv", sec["teacher"]),
                             (wd, s, "room", room)})
                ex("INSERT INTO schedule (section_id, weekday, start_period, end_period, room) "
                   "VALUES (?,?,?,?,?)", (sec["id"], wd, s, e, room))
                sec["weekday"], sec["start"], sec["end"] = wd, s, e
                placed = True
                break
            if placed:
                break
    return used


def seed_demo(conn, today=None):
    today = today or date.today()
    rnd = random.Random(2026)
    pw_admin = generate_password_hash("admin123")
    pw_gv = generate_password_hash("gv123456")
    pw_sv = generate_password_hash("sv123456")
    ex = conn.execute
    max_abs = int(DEFAULT_SETTINGS["max_absence_pct"])

    ex("INSERT INTO users (username, full_name, password_hash, role) VALUES (?,?,?,?)",
       ("admin", "Phòng Đào tạo", pw_admin, "admin"))

    # Giảng viên + tài khoản
    teacher_id, teacher_uid = {}, {}
    for code, name, degree, dept in TEACHERS:
        uid = ex("INSERT INTO users (username, full_name, password_hash, role) VALUES (?,?,?,?)",
                 (code.lower(), name, pw_gv, "teacher")).lastrowid
        teacher_uid[code] = uid
        teacher_id[code] = ex(
            "INSERT INTO teachers (user_id, teacher_code, full_name, degree, department, email, phone) "
            "VALUES (?,?,?,?,?,?,?)",
            (uid, code, name, degree, dept, f"{code.lower()}@example.edu.vn",
             f"09{rnd.randint(10000000, 99999999)}")).lastrowid
    uid_of_teacher = {teacher_id[c]: teacher_uid[c] for c in teacher_id}

    # Môn học
    course_id, course_info, course_credits = {}, {}, {}
    for sem in CURRICULUM:
        for code, name, cr, cat, diff, gv in sem:
            course_id[code] = ex("INSERT INTO courses (code, name, credits, category) VALUES (?,?,?,?)",
                                 (code, name, cr, cat)).lastrowid
            course_info[code] = (diff, gv)
            course_credits[code] = cr

    # Học kỳ: 4 học kỳ trước + học kỳ hiện tại + học kỳ tới (đang mở đăng ký học phần)
    cur = semester_code_for(today)
    codes = [cur]
    for _ in range(4):
        codes.insert(0, _previous(codes[0]))
    nxt = _next(cur)
    sem_id = {}
    for c in codes + [nxt]:
        s, e = _semester_dates(c)
        sem_id[c] = ex("INSERT INTO semesters (code, start_date, end_date, is_current) VALUES (?,?,?,?)",
                       (c, s, e, 1 if c == cur else 0)).lastrowid
    ex("UPDATE semesters SET reg_open = ?, reg_close = ? WHERE id = ?",
       ((today - timedelta(days=4)).isoformat(), (today + timedelta(days=10)).isoformat(), sem_id[nxt]))
    # Đợt phúc khảo đang mở cho học kỳ gần nhất đã có điểm
    ex("UPDATE semesters SET regrade_open = ?, regrade_close = ? WHERE id = ?",
       ((today - timedelta(days=3)).isoformat(), (today + timedelta(days=7)).isoformat(), sem_id[codes[3]]))

    # Lớp sinh hoạt: khóa A bắt đầu 4 học kỳ trước (đang ở HK5), khóa B bắt đầu 2 học kỳ trước (HK3)
    ya = int(codes[0].split(" ")[1][2:4])
    yb = int(codes[2].split(" ")[1][2:4])
    classes = [
        {"code": f"DH{ya}CNTT", "major": "Công nghệ thông tin", "cohort": 2000 + ya, "start": 0,
         "advisor": "GV01", "prefix": f"SV{ya}", "offset": 0},
        {"code": f"DH{ya}KHMT", "major": "Khoa học máy tính", "cohort": 2000 + ya, "start": 0,
         "advisor": "GV02", "prefix": f"SV{ya}", "offset": 30},
        {"code": f"DH{yb}CNTT", "major": "Công nghệ thông tin", "cohort": 2000 + yb, "start": 2,
         "advisor": "GV03", "prefix": f"SV{yb}", "offset": 0},
    ]
    for cl in classes:
        cl["id"] = ex("INSERT INTO classes (code, major, cohort, advisor_id) VALUES (?,?,?,?)",
                      (cl["code"], cl["major"], cl["cohort"], teacher_id[cl["advisor"]])).lastrowid

    # Sinh viên + tài khoản
    students = []
    for cl in classes:
        for i in range(1, 31):
            n = cl["offset"] + i
            code = f"{cl['prefix']}{n:04d}"
            female = rnd.random() < 0.42
            name = (f"{rnd.choice(HO)} {rnd.choice(DEM_NU if female else DEM_NAM)} "
                    f"{rnd.choice(TEN_NU if female else TEN_NAM)}")
            ability = rnd.gauss(0.2, 0.8)
            if rnd.random() < 0.1:
                ability = rnd.gauss(-1.0, 0.3)        # nhóm học yếu để demo cảnh báo
            demo = None
            if cl["offset"] == 0 and cl["start"] == 0 and code.endswith(("0001", "0005")):
                demo = "good" if code.endswith("0001") else "risk"
            if demo == "good":
                ability, name, female = 1.3, "Nguyễn Minh Khoa", False
            elif demo == "risk":
                ability, name, female = 0.05, "Trần Thị Thu Hà", True
            uid = ex("INSERT INTO users (username, full_name, password_hash, role) VALUES (?,?,?,?)",
                     (code.lower(), name, pw_sv, "student")).lastrowid
            sid = ex("INSERT INTO students (user_id, student_code, full_name, dob, gender, email, phone, "
                     "address, class_id) VALUES (?,?,?,?,?,?,?,?,?)",
                     (uid, code, name,
                      f"{cl['cohort'] - 18}-{rnd.randint(1, 12):02d}-{rnd.randint(1, 28):02d}",
                      "Nữ" if female else "Nam", f"{code.lower()}@st.example.edu.vn",
                      f"0{rnd.choice([3, 7, 8, 9])}{rnd.randint(10000000, 99999999)}",
                      rnd.choice(TINH), cl["id"])).lastrowid
            students.append({"id": sid, "code": code, "class": cl, "ability": ability, "demo": demo,
                             "slope": -0.1 if demo == "risk" else rnd.gauss(0, 0.12),
                             "engage": max(-1.5, 0.6 * ability + rnd.gauss(0, 0.7))})

    # Lớp học phần các học kỳ đã qua + hiện tại, xếp lịch từng học kỳ
    seq = {}
    by_sem = {c: [] for c in codes}
    for k, sem_code in enumerate(codes):
        is_cur = sem_code == cur
        tag = sem_code.split(" ")[1][2:4] + sem_code[2]
        for cl in classes:
            j = k - cl["start"]
            if j < 0 or j >= 5:
                continue
            for idx, (ccode, *_rest) in enumerate(CURRICULUM[j]):
                diff, gv = course_info[ccode]
                key = (ccode, sem_code)
                seq[key] = seq.get(key, 0) + 1
                sec_code = f"{ccode}.{tag}.{seq[key]:02d}"
                sec_id = ex("INSERT INTO sections (code, course_id, semester_id, teacher_id, class_id, capacity, "
                            "grade_status) VALUES (?,?,?,?,?,?,?)",
                            (sec_code, course_id[ccode], sem_id[sem_code], teacher_id[gv], cl["id"], 40,
                             "open" if is_cur else "locked")).lastrowid
                by_sem[sem_code].append({"id": sec_id, "teacher": teacher_id[gv], "class": cl["id"], "cl": cl,
                                         "idx": idx, "j": j, "diff": diff, "is_cur": is_cur})
    used_cur = set()
    for sem_code in codes:
        u = _place(ex, by_sem[sem_code])
        if sem_code == cur:
            used_cur = u

    # Điểm danh từng buổi + điểm: chuyên cần tính từ điểm danh, vắng quá 20% số buổi thì cấm thi (0 điểm cuối kỳ)
    yesterday = today - timedelta(days=1)
    for sem_code in codes:
        for sec in by_sem[sem_code]:
            if "weekday" not in sec:
                continue
            planned = _teach_dates(sem_code, sec["weekday"])
            held = _teach_dates(sem_code, sec["weekday"], yesterday) if sec["is_cur"] else planned
            sess_ids = [ex("INSERT INTO attendance_sessions (section_id, session_date, start_period, end_period, "
                           "taken_by, taken_at) VALUES (?,?,?,?,?,?)",
                           (sec["id"], d.isoformat(), sec["start"], sec["end"], uid_of_teacher[sec["teacher"]],
                            f"{d.isoformat()} 09:00:00")).lastrowid for d in held]
            allowed = int(len(planned) * max_abs / 100)
            no_mid_yet = sec["is_cur"] and sec["idx"] == 4      # giảng viên chưa nhập giữa kỳ môn này
            for st in students:
                if st["class"] is not sec["cl"]:
                    continue
                ab = st["ability"] + st["slope"] * sec["j"]
                shock = rnd.gauss(0, 0.9)
                mu = 6.75 + 1.1 * ab - sec["diff"] + shock
                weak_now = sec["is_cur"] and st["ability"] < -0.8 and sec["idx"] in (0, 2) and rnd.random() < 0.7
                statuses = _attendance(rnd, st["engage"], shock, len(held), 0.15 if weak_now else 0.0)
                if sec["is_cur"] and st["demo"] == "risk" and sec["idx"] in (0, 2):
                    statuses = ["present"] * len(held)
                    for p in ([2, 5, 8] if sec["idx"] == 0 else [4, 9]):
                        if p < len(statuses):
                            statuses[p] = "absent"
                    if sec["idx"] == 0 and len(statuses) > 6:
                        statuses[6] = statuses[10 % len(statuses)] = "late"
                stt = _att_stats(statuses)
                missed = stt["absent"] + stt["excused"]
                participation = 7.6 + 1.2 * st["engage"] + 0.6 * shock + rnd.gauss(0, 0.9)
                sugg = suggested_score(stt)
                att = _clip(0.6 * (sugg if sugg is not None else 8) + 0.4 * participation, 0.5)
                mid = _clip(rnd.gauss(mu, 1.1))
                rate = missed / len(statuses) if statuses else 0
                fin = _clip(mu + 0.25 * (mid - mu) + 0.15 * (att - 8.0) - 4.0 * max(0.0, rate - 0.05)
                            + rnd.gauss(0, 1.1))
                if sec["is_cur"]:
                    if st["demo"] == "risk":              # ca minh họa: sa sút ở 2 môn học kỳ này
                        att, mid = {0: (5.0, 2.4), 2: (6.5, 3.6)}.get(sec["idx"], (att, mid))
                    elif weak_now:
                        att, mid = _clip(rnd.uniform(2.5, 5.0), 0.5), _clip(rnd.uniform(0.5, 3.0))
                    eid = ex("INSERT INTO enrollments (section_id, student_id, attendance, midterm) VALUES (?,?,?,?)",
                             (sec["id"], st["id"], att, None if no_mid_yet else mid)).lastrowid
                else:
                    if missed > allowed:
                        fin = 0.0                          # không đủ điều kiện dự thi
                    total = grading.calc_total(att, mid, fin)
                    letter, gpa4 = grading.to_letter(total)
                    eid = ex("INSERT INTO enrollments (section_id, student_id, attendance, midterm, final, total, "
                             "letter, gpa4) VALUES (?,?,?,?,?,?,?,?)",
                             (sec["id"], st["id"], att, mid, fin, total, letter, gpa4)).lastrowid
                conn.executemany("INSERT INTO attendance_records (session_id, enrollment_id, status) VALUES (?,?,?)",
                                 [(sid_, eid, stt_) for sid_, stt_ in zip(sess_ids, statuses)])
    current_sections = by_sem[cur]
    used = used_cur

    # Xét học vụ các học kỳ đã có điểm (theo thứ tự thời gian)
    for sem_code in codes[:-1]:
        standing.run_semester(conn, sem_id[sem_code])

    # Lịch thi học kỳ hiện tại: xếp tự động
    exams.arrange(conn, sem_id[cur])

    # Học kỳ tới: lớp học phần theo kế hoạch đào tạo + lớp học lại, sinh viên đăng ký trước một phần
    tag = nxt.split(" ")[1][2:4] + nxt[2]
    nxt_sections = []
    for cl in classes:
        j = len(codes) - cl["start"]
        for ccode, *_rest in CURRICULUM[j]:
            diff, gv = course_info[ccode]
            key = (ccode, nxt)
            seq[key] = seq.get(key, 0) + 1
            sid_ = ex("INSERT INTO sections (code, course_id, semester_id, teacher_id, class_id, capacity) "
                      "VALUES (?,?,?,?,?,?)", (f"{ccode}.{tag}.{seq[key]:02d}", course_id[ccode], sem_id[nxt],
                                               teacher_id[gv], cl["id"], 35)).lastrowid
            nxt_sections.append({"id": sid_, "teacher": teacher_id[gv], "class": cl["id"], "course": ccode})
    fails = conn.execute(
        "SELECT c.code, COUNT(*) AS n FROM enrollments e JOIN sections se ON se.id = e.section_id "
        "JOIN courses c ON c.id = se.course_id WHERE e.total < ? AND NOT EXISTS (SELECT 1 FROM enrollments e2 "
        "JOIN sections s2 ON s2.id = e2.section_id WHERE e2.student_id = e.student_id AND s2.course_id = c.id "
        "AND e2.total >= ?) GROUP BY c.code ORDER BY n DESC, c.code LIMIT 3",
        (grading.PASS_SCORE, grading.PASS_SCORE)).fetchall()
    retake = []
    for i, f in enumerate(fails):
        diff, gv = course_info[f["code"]]
        key = (f["code"], nxt)
        seq[key] = seq.get(key, 0) + 1
        cap = 3 if i == len(fails) - 1 else 25          # một lớp nhỏ để minh họa "đã đủ sĩ số"
        sid_ = ex("INSERT INTO sections (code, course_id, semester_id, teacher_id, class_id, capacity) "
                  "VALUES (?,?,?,?,NULL,?)", (f"{f['code']}.{tag}.HL", course_id[f["code"]], sem_id[nxt],
                                              teacher_id[gv], cap)).lastrowid
        retake.append({"id": sid_, "teacher": teacher_id[gv], "class": "hoc-lai", "course": f["code"],
                       "cap": cap, "slots": [(10, 12)]})
    _place(ex, nxt_sections + retake)
    taken = {r["id"]: 0 for r in retake}
    for st in students:
        if st["demo"] or rnd.random() > 0.6:
            continue
        last = standing.last_standing(conn, st["id"])
        cap_credits = int(DEFAULT_SETTINGS["credits_max_warned" if last and last["result"] != "normal"
                                           else "credits_max"])
        credits = 0
        for sec in nxt_sections:
            if sec["class"] == st["class"]["id"]:
                ex("INSERT INTO enrollments (section_id, student_id) VALUES (?,?)", (sec["id"], st["id"]))
                credits += course_credits[sec["course"]]
        for sec in retake:
            failed = conn.execute(
                "SELECT MAX(e.total) FROM enrollments e JOIN sections se ON se.id = e.section_id WHERE "
                "e.student_id = ? AND se.course_id = ? AND e.total IS NOT NULL",
                (st["id"], course_id[sec["course"]])).fetchone()[0]
            cr = course_credits[sec["course"]]
            if failed is not None and failed < grading.PASS_SCORE and taken[sec["id"]] < sec["cap"] \
                    and credits + cr <= cap_credits:
                ex("INSERT INTO enrollments (section_id, student_id) VALUES (?,?)", (sec["id"], st["id"]))
                taken[sec["id"]] += 1
                credits += cr

    if retake and taken[retake[-1]["id"]]:
        ex("UPDATE sections SET capacity = ? WHERE id = ?", (taken[retake[-1]["id"]], retake[-1]["id"]))

    # Phúc khảo mẫu cho học kỳ gần nhất đã có điểm
    prev_rows = conn.execute(
        "SELECT e.id, e.final, e.attendance, e.midterm FROM enrollments e JOIN sections se ON se.id = e.section_id "
        "WHERE se.semester_id = ? AND e.final BETWEEN 3.0 AND 4.5 ORDER BY e.id", (sem_id[codes[3]],)).fetchall()
    if len(prev_rows) >= 2:
        a, b = prev_rows[0], prev_rows[1]
        ex("INSERT INTO regrade_requests (enrollment_id, reason, created_at) VALUES (?,?,datetime('now','localtime','-1 days'))",
           (a["id"], "Em đã làm đủ 4 câu nhưng điểm thấp hơn dự kiến, nhờ thầy cô xem lại phần tự luận câu 3."))
        new_final = round(min(10.0, b["final"] + 1.0), 1)
        total = grading.calc_total(b["attendance"], b["midterm"], new_final)
        letter, gpa4 = grading.to_letter(total)
        ex("UPDATE enrollments SET final = ?, total = ?, letter = ?, gpa4 = ? WHERE id = ?",
           (new_final, total, letter, gpa4, b["id"]))
        ex("INSERT INTO regrade_requests (enrollment_id, reason, status, old_final, new_final, response, handled_by, "
           "created_at, handled_at) VALUES (?,?,?,?,?,?,1,datetime('now','localtime','-2 days'),"
           "datetime('now','localtime','-1 days'))",
           (b["id"], "Em nghĩ bài thi bị cộng sót điểm câu 2.", "accepted", b["final"], new_final,
            "Hội đồng chấm phúc khảo phát hiện cộng sót 1,0 điểm câu 2. Đã cập nhật điểm."))
        standing.run_from(conn, sem_id[codes[3]])

    # Ví dụ khi giảng viên vắng: GV02 đi công tác -> 1 buổi dạy thay, 1 buổi nghỉ và dạy bù thứ Bảy
    sem_end = date.fromisoformat(_semester_dates(cur)[1]) - timedelta(days=14)   # hết thời gian giảng dạy
    base = today + timedelta(days=1)

    def next_on(wd, after):
        return after + timedelta(days=(wd - (after.weekday() + 2)) % 7)

    gv02 = teacher_id["GV02"]
    slots = conn.execute("SELECT sc.*, se.class_id, se.code, c.name FROM schedule sc "
                         "JOIN sections se ON se.id = sc.section_id JOIN courses c ON c.id = se.course_id "
                         "WHERE se.teacher_id = ? AND se.semester_id = ? ORDER BY sc.weekday, sc.start_period",
                         (gv02, sem_id[cur])).fetchall()
    demo_changes = []
    if len(slots) >= 2:
        s1, s2 = slots[0], slots[1]
        d1, d2 = next_on(s1["weekday"], base), next_on(s2["weekday"], base)
        sub = next((tid for code, tid in teacher_id.items()
                    if code in ("GV04", "GV01", "GV03") and (s1["weekday"], s1["start_period"], "gv", tid) not in used), None)
        if sub and d1 <= sem_end:
            ex("INSERT INTO schedule_changes (schedule_id, original_date, kind, substitute_id, reason, created_by) "
               "VALUES (?,?,?,?,?,1)", (s1["id"], d1.isoformat(), "substitute", sub, "Giảng viên đi công tác"))
            demo_changes.append((s1, f"dạy thay ngày {d1:%d/%m}",
                                 f"Buổi {s1['name']} ngày {d1:%d/%m} vẫn học bình thường, có giảng viên dạy thay."))
        md = next_on(7, d2 + timedelta(days=1))
        room = next((r for r in ROOMS if (7, 7, "room", r) not in used), "C302")
        if d2 <= sem_end and md <= sem_end and (7, 7, "class", s2["class_id"]) not in used \
                and (7, 7, "gv", gv02) not in used:
            ex("INSERT INTO schedule_changes (schedule_id, original_date, kind, makeup_date, makeup_start, makeup_end, "
               "makeup_room, reason, created_by) VALUES (?,?,?,?,?,?,?,?,1)",
               (s2["id"], d2.isoformat(), "cancel", md.isoformat(), 7, 9, room, "Giảng viên đi công tác"))
            demo_changes.append((s2, f"nghỉ ngày {d2:%d/%m}, dạy bù ngày {md:%d/%m}",
                                 f"Buổi {s2['name']} ngày {d2:%d/%m} nghỉ. Học bù thứ Bảy {md:%d/%m}, tiết 7-9, phòng {room}."))
    for sl, title, body in demo_changes:
        ex("INSERT INTO announcements (title, body, audience, author_id) VALUES (?,?,?,1)",
           (f"Lớp {sl['code']}: {title}", body, f"section:{sl['section_id']}"))

    # Thông báo
    admin_id = 1
    gv01_user = conn.execute("SELECT user_id FROM teachers WHERE teacher_code = 'GV01'").fetchone()[0]
    first_sec = conn.execute("SELECT id, code FROM sections WHERE semester_id = ? AND teacher_id = ? "
                             "ORDER BY id LIMIT 1", (sem_id[cur], teacher_id["GV01"])).fetchone()
    notes = [
        (f"Lịch thi kết thúc học phần {cur}",
         "Lịch thi đã được xếp và công bố tại mục Lịch thi. Sinh viên kiểm tra ngày, ca, phòng thi và điều kiện "
         "dự thi (vắng quá 20% số buổi của học phần thì không được dự thi). Mang thẻ sinh viên khi dự thi.",
         "all", admin_id, 1),
        ("Hạn nhập điểm giữa kỳ",
         "Đề nghị giảng viên hoàn tất nhập điểm chuyên cần và giữa kỳ trước cuối tuần này để hệ thống "
         "cập nhật dự báo học tập và cảnh báo sớm cho sinh viên.", "teacher", admin_id, 0),
        (f"Đăng ký học phần {nxt}",
         f"Đợt đăng ký mở đến hết ngày {today + timedelta(days=10):%d/%m/%Y}. Khối lượng đăng ký từ "
         f"{DEFAULT_SETTINGS['credits_min']} đến {DEFAULT_SETTINGS['credits_max']} tín chỉ; sinh viên đang bị cảnh báo "
         f"học tập tối đa {DEFAULT_SETTINGS['credits_max_warned']} tín chỉ. Hệ thống có dự báo kết quả từng môn "
         "trước khi đăng ký để sinh viên cân nhắc khối lượng phù hợp.", "student", admin_id, 1),
        (f"Phúc khảo bài thi {codes[3]}",
         f"Sinh viên gửi đơn phúc khảo điểm thi cuối kỳ {codes[3]} tại mục Phúc khảo đến hết ngày "
         f"{today + timedelta(days=7):%d/%m/%Y}.", "student", admin_id, 0),
        (f"Lớp {first_sec[1]}: ôn tập cuối kỳ",
         "Tuần cuối cùng lớp sẽ dành cho ôn tập và giải đáp thắc mắc. Các bạn chuẩn bị câu hỏi trước.",
         f"section:{first_sec[0]}", gv01_user, 0),
    ]
    for n in notes:
        ex("INSERT INTO announcements (title, body, audience, author_id, pinned) VALUES (?,?,?,?,?)", n)

    # Một cảnh báo do giảng viên gửi + ghi chú cố vấn (ví dụ)
    weak = conn.execute("SELECT id FROM students WHERE student_code = ?",
                        (f"SV{ya}0005",)).fetchone()[0]
    sec_weak = conn.execute("SELECT e.section_id FROM enrollments e JOIN sections se ON se.id = e.section_id "
                            "WHERE e.student_id = ? AND se.semester_id = ? ORDER BY e.attendance LIMIT 1",
                            (weak, sem_id[cur])).fetchone()[0]
    ex("INSERT INTO alerts (student_id, section_id, source, level, reason, status, created_by) "
       "VALUES (?,?,?,?,?,?,?)",
       (weak, sec_weak, "teacher", "Cảnh báo", "Đã vắng 3 buổi, chạm giới hạn được phép vắng; chưa nộp bài tập giữa kỳ.",
        "in_progress", gv01_user))
    # Trao đổi mẫu qua bóng chat hỗ trợ
    def thread(code, msgs, status="open"):
        sid_ = conn.execute("SELECT id, user_id FROM students WHERE student_code = ?", (code,)).fetchone()
        tid = ex("INSERT INTO support_threads (student_id, topic, status, updated_at) VALUES "
                 "(?,?,?,datetime('now','localtime',?))", (sid_[0], msgs[0][3], status, msgs[-1][2])).lastrowid
        for staff, body, ago, _topic, read in msgs:
            ex("INSERT INTO support_messages (thread_id, sender_id, from_staff, body, read_at, created_at) VALUES "
               "(?,?,?,?,?,datetime('now','localtime',?))",
               (tid, admin_id if staff else sid_[1], 1 if staff else 0, body,
                None if not read else "2000-01-01 00:00:00", ago))
    admin_id = 1
    thread(f"SV{ya}0005", [
        (False, "Em chào Phòng đào tạo. Em vừa nhận cảnh báo học tập môn Lập trình web. Nếu em rớt môn này "
                "thì học kỳ sau đăng ký học lại như thế nào ạ?", "-2 days", "Thủ tục học vụ", True),
        (True, "Chào em. Môn có điểm F em đăng ký học lại trong đợt đăng ký học phần học kỳ tới, chọn lớp học "
               "phần còn chỗ. Trước mắt em nên gặp cố vấn học tập để lên kế hoạch ôn thi cuối kỳ, vẫn còn cơ hội "
               "qua môn nếu điểm cuối kỳ từ 5.0 trở lên.", "-2 days", None, True),
        (False, "Dạ em cảm ơn ạ, em sẽ liên hệ cô Cúc và thầy An.", "-1 days", None, True),
    ])
    thread(f"SV{ya}0012", [
        (False, "Thầy cô cho em hỏi khi nào có lịch thi cuối kỳ môn Trí tuệ nhân tạo ạ? Em cần xin nghỉ "
                "làm thêm cho kịp.", "-3 hours", "Lịch học, lịch thi", False),
    ])

    ex("INSERT INTO advising_notes (student_id, author_id, content) VALUES (?,?,?)",
       (weak, gv01_user, "Đã gặp trao đổi: sinh viên đi làm thêm buổi tối. Thống nhất giảm giờ làm "
                         "trong 4 tuần cuối và tham gia nhóm học tập của lớp."))
    conn.commit()
