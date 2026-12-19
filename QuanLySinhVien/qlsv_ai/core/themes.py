"""
Giao diện theo mùa lễ: tự đổi khi gần đến các dịp lớn trong năm.

Mỗi theme có một "cửa sổ" ngày hiển thị (bắt đầu trước ngày lễ vài ngày/tuần).
Tết Nguyên đán và Trung thu tính theo âm lịch nên ngày dương thay đổi mỗi năm.
Phòng đào tạo có thể để tự động, ép một theme cố định, hoặc tắt theme lễ.
"""
from datetime import date

from .lunar import lunar_to_solar, year_name

THEMES = {
    "default": {
        "name": "Học kỳ (mặc định)", "effect": None,
        "greeting": "Chúc một ngày học tập hiệu quả",
        "message": "Theo dõi kết quả, lịch học và dự báo học tập ở cùng một nơi.",
    },
    "tet_nguyen_dan": {
        "name": "Tết Nguyên đán", "effect": "petals",
        "greeting": "Xuân {can_chi}, vạn sự như ý",
        "message": "Nghỉ Tết vui vẻ! Học kỳ mới sắp bắt đầu, xem lại kết quả học kỳ vừa qua để lên kế hoạch.",
    },
    "tet_duong": {
        "name": "Tết Dương lịch", "effect": "fireworks",
        "greeting": "Chào năm mới {year}",
        "message": "Một năm mới, một mục tiêu GPA mới. Chúc bạn bứt phá!",
    },
    "noel": {
        "name": "Giáng sinh", "effect": "snow",
        "greeting": "Mùa Giáng sinh an lành",
        "message": "Mùa lễ cũng là mùa thi cuối kỳ: xem dự báo để biết môn nào cần ưu tiên ôn tập.",
    },
    "giai_phong": {
        "name": "30/4 – 1/5", "effect": "stars",
        "greeting": "Mừng Giải phóng miền Nam 30/4 và Quốc tế Lao động 1/5",
        "message": "Nghỉ lễ trọn vẹn, trở lại học tập đầy năng lượng.",
    },
    "quoc_khanh": {
        "name": "Quốc khánh 2/9", "effect": "stars",
        "greeting": "Mừng Quốc khánh 2/9",
        "message": "Chào mừng ngày Tết Độc lập và năm học mới.",
    },
    "trung_thu": {
        "name": "Tết Trung thu", "effect": "lanterns",
        "greeting": "Trung thu đoàn viên",
        "message": "Trăng tròn, điểm cũng tròn: chúc bạn một mùa trăng thật vui.",
    },
    "nha_giao": {
        "name": "Ngày Nhà giáo Việt Nam 20/11", "effect": "flowers",
        "greeting": "Tri ân thầy cô nhân ngày 20/11",
        "message": "Gửi lời cảm ơn đến những người đã dẫn đường trên hành trình học tập.",
    },
}

# Khi hai cửa sổ trùng nhau, theme đứng trước được ưu tiên
PRIORITY = ["tet_nguyen_dan", "tet_duong", "noel", "giai_phong", "quoc_khanh", "trung_thu", "nha_giao"]


def _lunar(d, m, y, leap=0):
    r = lunar_to_solar(d, m, y, leap)
    return date(r[2], r[1], r[0])


def holiday_windows(year):
    """Danh sách cửa sổ hiển thị của các dịp lễ có ngày chính thuộc năm dương `year`."""
    return [
        {"key": "tet_nguyen_dan", "start": _lunar(15, 12, year - 1),
         "end": _lunar(10, 1, year), "main": _lunar(1, 1, year), "lunar_year": year},
        {"key": "tet_duong", "start": date(year - 1, 12, 27), "end": date(year, 1, 3),
         "main": date(year, 1, 1)},
        {"key": "giai_phong", "start": date(year, 4, 20), "end": date(year, 5, 2),
         "main": date(year, 4, 30)},
        {"key": "quoc_khanh", "start": date(year, 8, 25), "end": date(year, 9, 3),
         "main": date(year, 9, 2)},
        {"key": "trung_thu", "start": _lunar(1, 8, year), "end": _lunar(16, 8, year),
         "main": _lunar(15, 8, year)},
        {"key": "nha_giao", "start": date(year, 11, 10), "end": date(year, 11, 21),
         "main": date(year, 11, 20)},
        {"key": "noel", "start": date(year, 12, 1), "end": date(year, 12, 26),
         "main": date(year, 12, 24)},
    ]


def _all_windows(today):
    out = []
    for y in (today.year - 1, today.year, today.year + 1):
        out.extend(holiday_windows(y))
    return out


def active_holiday(today=None):
    today = today or date.today()
    hits = [w for w in _all_windows(today) if w["start"] <= today <= w["end"]]
    if not hits:
        return None
    hits.sort(key=lambda w: PRIORITY.index(w["key"]))
    return hits[0]


def upcoming_holiday(today=None):
    """Dịp lễ gần nhất chưa tới (theo ngày chính)."""
    today = today or date.today()
    future = [w for w in _all_windows(today) if w["main"] > today]
    future.sort(key=lambda w: w["main"])
    if not future:
        return None
    w = future[0]
    return {"key": w["key"], "name": THEMES[w["key"]]["name"], "date": w["main"],
            "days": (w["main"] - today).days}


def resolve_theme(mode="auto", today=None, preview=None):
    """Theme hiển thị: preview (xem thử) > cấu hình của Phòng đào tạo > tự động theo ngày."""
    today = today or date.today()
    window = None
    if preview in THEMES:
        key = preview
    elif mode in THEMES and mode != "auto":
        key = mode
    else:
        window = active_holiday(today)
        key = window["key"] if window else "default"
    t = dict(THEMES[key])
    t["key"] = key
    lunar_year = window["lunar_year"] if window and "lunar_year" in window else (
        today.year + (1 if today.month >= 11 else 0))
    year = today.year + (1 if today.month == 12 else 0)
    t["greeting"] = t["greeting"].format(year=year, can_chi=year_name(lunar_year))
    t["is_holiday"] = key != "default"
    return t


def year_calendar(year):
    """Các dịp lễ trong năm (dùng cho trang cấu hình giao diện)."""
    rows = [dict(w, name=THEMES[w["key"]]["name"]) for w in holiday_windows(year)]
    rows.sort(key=lambda w: w["start"])
    return rows


def days_text(n):
    if n == 0:
        return "hôm nay"
    if n == 1:
        return "ngày mai"
    return f"còn {n} ngày"
