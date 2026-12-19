# QLSV-AI: Quản lý sinh viên và dự đoán kết quả học tập bằng AI

Website quản lý đào tạo cho 3 vai trò (Phòng đào tạo, Giảng viên, Sinh viên): hồ sơ, **đăng ký học phần, điểm danh, thời khóa biểu, lịch thi, điểm, phúc khảo, xét học vụ theo quy chế**. Phần AI là **mô hình học máy dự đoán điểm và nguy cơ rớt môn** (so sánh 5 thuật toán, tự chọn mô hình tốt nhất), dùng ở ba điểm ra quyết định: lúc đăng ký học phần, trong học kỳ (cảnh báo sớm) và trước khi xét học vụ. Kèm trợ lý AI giới hạn trong phạm vi học tập và **giao diện tự đổi theo các dịp lễ lớn** (Tết Dương lịch, Tết Nguyên đán, 30/4–1/5, 2/9, Trung thu, 20/11, Giáng sinh).

Công nghệ: Python 3.10+, Flask, SQLite, scikit-learn. Claude (Anthropic) là tùy chọn: không có khóa API hệ thống vẫn chạy đầy đủ.

## Chạy

```bash
pip install -r requirements.txt
python app.py
```

Mở http://127.0.0.1:5000. Lần chạy đầu hệ thống tự tạo `instance/qlsv_ai.db` với dữ liệu mẫu (10 giảng viên, 3 lớp, 90 sinh viên, 30 môn, 4 học kỳ đã có điểm, học kỳ hiện tại có điểm danh và lịch thi, học kỳ tới đang mở đăng ký học phần, một đợt phúc khảo đang mở), **huấn luyện và so sánh các mô hình** (khoảng 10–20 giây) rồi quét cảnh báo.

Đã có CSDL từ bản trước: hệ thống tự thêm bảng và cột mới khi khởi động, nhưng dữ liệu cũ không có điểm danh, lịch thi, đợt đăng ký. Muốn xem đủ dữ liệu mẫu thì xóa thư mục `instance/` rồi chạy lại. Học kỳ mẫu được tính theo ngày chạy nên demo luôn có "học kỳ hiện tại".

| Tài khoản | Mật khẩu | Vai trò |
|---|---|---|
| `admin` | `admin123` | Phòng đào tạo |
| `gv01` … `gv10` | `gv123456` | Giảng viên (`gv01` cố vấn lớp khóa trước, `gv02` lớp KHMT, `gv03` lớp khóa sau) |
| `sv240001` | `sv123456` | Sinh viên học tốt |
| `sv240005` | `sv123456` | Sinh viên có nguy cơ (để xem cảnh báo, dự báo) |

Mã sinh viên mẫu phụ thuộc năm chạy (ví dụ chạy năm 2027 sẽ là `sv250001`); xem trang *Tài khoản* nếu cần. Đổi mật khẩu mặc định khi triển khai thật.

Tạo lại dữ liệu mẫu: xóa thư mục `instance/` rồi chạy lại. Huấn luyện lại mô hình: nút *Huấn luyện lại* ở trang *Mô hình AI*, hoặc `flask --app app train`.

## Khi giảng viên vắng

Đăng nhập `admin` → **Thời khóa biểu** → **Giảng viên vắng**: chọn giảng viên và khoảng ngày, bấm *Xử lý buổi này* cho từng buổi rồi chọn:
- **Dạy thay**: danh sách chỉ cho chọn giảng viên rảnh giờ đó (cùng bộ môn xếp trước).
- **Nghỉ và dạy bù**: chọn ngày, tiết, phòng; hệ thống chặn nếu trùng phòng, trùng lịch giảng viên hoặc lớp.
- **Nghỉ, xếp bù sau**: báo nghỉ trước, xếp bù sau ở trang *Các thay đổi*.

Sinh viên lớp đó nhận thông báo; lịch tuần, lịch hôm nay và trợ lý học tập của sinh viên/giảng viên tự cập nhật. Đổi lịch cố định cả học kỳ: vào *Lớp học phần* → chọn lớp → *Đổi lịch cố định*. Dữ liệu mẫu có sẵn một ví dụ (GV02 đi công tác) ở tuần kế tiếp.

## Bóng chat với Phòng đào tạo

Sinh viên thấy nút **Hỏi Phòng đào tạo** ở góc phải mọi trang: bấm để nhắn tin trực tiếp với cán bộ (không qua AI). Phòng đào tạo trả lời ở mục **Hỗ trợ sinh viên** (số tin chưa đọc hiện ở menu và nút nổi). Tin mới tự cập nhật mỗi vài giây; ngoài giờ hành chính (7:30–17:00, thứ 2–6) sinh viên nhận tin tự động báo thời gian phản hồi. Đổi giờ làm việc, câu trả lời mẫu trong `core/support.py`.

## Bật Claude (tùy chọn)

1. Lấy khóa API tại https://console.anthropic.com (mục **API Keys**). Tài khoản cần có tín dụng (credit) thì mới gọi được.
2. Trong thư mục `qlsv_ai`, sao chép `.env.example` thành `.env` rồi điền khóa:
   ```
   ANTHROPIC_API_KEY=sk-ant-api03-...
   ANTHROPIC_MODEL=claude-sonnet-5-5
   ```
   (Hoặc đặt biến môi trường: Windows PowerShell `$env:ANTHROPIC_API_KEY="sk-ant-..."`, CMD `set ANTHROPIC_API_KEY=sk-ant-...`, macOS/Linux `export ANTHROPIC_API_KEY="sk-ant-..."`.)
3. Tắt server (Ctrl+C) và chạy lại `python app.py`.
4. Đăng nhập `admin`, vào **Mô hình AI**: ô "Cho phép gọi Claude" đang bật, bấm **Kiểm tra kết nối Claude**. Nếu lỗi, thông báo sẽ nói rõ nguyên nhân (sai khóa, hết hạn mức, sai tên model, không có Internet…).

Không commit file `.env` lên Git (đã có trong `.gitignore`).

Claude chỉ **diễn giải** dự báo, lập kế hoạch ôn tập, gợi ý biện pháp cho cố vấn và trả lời chat về dữ liệu học tập của chính người hỏi. Mọi con số đến từ công thức và mô hình học máy. Chi tiết mục đích, quyền riêng tư và chống lạm dụng: trang *Về AI trong hệ thống* trên website và `docs/PHAN_TICH_CHUC_NANG.md` mục 6.

## Các nghiệp vụ đào tạo

| Nghiệp vụ | Phòng đào tạo | Giảng viên | Sinh viên |
|---|---|---|---|
| Đăng ký học phần | Đặt đợt đăng ký, theo dõi sĩ số, SV chưa đủ khối lượng | | Đăng ký/hủy; kiểm tra sĩ số, trùng lịch, môn đã đạt, giới hạn tín chỉ; **dự báo AI cho từng môn trước khi đăng ký** |
| Điểm danh | Danh sách cấm thi | Điểm danh từng buổi, tổng hợp vắng, chép điểm chuyên cần gợi ý | Xem chuyên cần, số buổi còn được vắng |
| Lịch thi | Tự xếp (không trùng ca cho SV, không trùng phòng), sửa từng ca | Xem lịch thi lớp mình | Xem lịch thi và điều kiện dự thi |
| Phúc khảo | Mở đợt, xử lý đơn, cập nhật điểm | | Gửi đơn, xem kết quả |
| Xét học vụ | Xét theo Điều 11 Quy chế đào tạo (TT 08/2021); **dự báo bằng AI** SV có nguy cơ bị cảnh báo cuối kỳ | Cố vấn xem dự báo của lớp | Xem kết quả xét và dự báo của mình |

Các ngưỡng (tỉ lệ vắng tối đa, khối lượng đăng ký, số lần cảnh báo liên tiếp...) chỉnh ở *Cấu hình > Quy định đào tạo*. Chi tiết mô hình AI: `docs/MO_HINH_AI.md`.

## Thực nghiệm trên dữ liệu thật

```bash
python experiments/thuc_nghiem_uci.py
```

Chạy cùng các thuật toán và cách đánh giá trên bộ dữ liệu công khai UCI Student Performance (tự tải, cần Internet; hoặc `--data <file zip>`), ghi bảng kết quả vào `docs/ket_qua_thuc_nghiem_uci.md` để đưa vào báo cáo.

## Kiểm thử

```bash
pip install pytest
python -m pytest -q
```

96 kiểm thử: công thức điểm, điều kiện xét học vụ theo quy chế, điểm danh và cấm thi, đăng ký học phần (trùng môn, đủ sĩ số, vượt tín chỉ, ngoài đợt), dự báo trước khi đăng ký, lịch thi không trùng ca, phúc khảo, so sánh và chọn mô hình, nâng cấp CSDL cũ, script thực nghiệm, âm lịch (ngày Tết các năm), cửa sổ theme lễ, bộ lọc phạm vi AI, phân quyền theo vai trò, CSRF, nhập điểm, ràng buộc dự đoán, mô hình tốt hơn ước lượng đơn giản, **dữ liệu gửi Claude không chứa họ tên/mã SV/email/SĐT**, xử lý từ chối, phát hiện trùng lịch, xử lý giảng viên vắng (dạy thay, nghỉ và dạy bù, giảng viên dạy thay bị trùng giờ, dạy bù trùng phòng), bóng chat hỗ trợ (gửi/nhận, đã đọc, tin tự động ngoài giờ, phân quyền, chống chèn mã, không gửi cho AI).

## Cấu trúc

```
qlsv_ai/
├── app.py              # Khởi tạo Flask, theme, bộ lọc, lỗi, CLI (init-db, train)
├── core/
│   ├── db.py           # Lược đồ SQLite, truy vấn, cài đặt, nhật ký
│   ├── security.py     # CSRF, đăng nhập, phân quyền theo vai trò, khóa tạm khi sai mật khẩu
│   ├── grading.py      # Công thức điểm, điểm cần đạt, GPA mục tiêu (kế thừa bản v2)
│   ├── academics.py    # Học kỳ, bảng điểm, GPA, lịch cố định, kiểm tra trùng lịch, quyền xem
│   ├── support.py      # Bóng chat sinh viên <-> Phòng đào tạo: hội thoại, đã đọc, tin tự động ngoài giờ
│   ├── timetable.py    # Lịch theo ngày/tuần: dạy thay, nghỉ, dạy bù; trùng lịch theo ngày; GV rảnh
│   ├── attendance.py   # Điểm danh, tỉ lệ vắng, điều kiện dự thi, điểm chuyên cần gợi ý
│   ├── registration.py # Đăng ký học phần: đợt đăng ký, kiểm tra ràng buộc, thống kê
│   ├── exams.py        # Lịch thi: xếp tự động, kiểm tra trùng
│   ├── standing.py     # Xét học vụ theo quy chế và dự báo học vụ từ điểm AI dự đoán
│   ├── lunar.py        # Đổi dương lịch <-> âm lịch Việt Nam
│   ├── themes.py       # Theme theo mùa lễ
│   └── seed.py         # Dữ liệu mẫu
├── ai/
│   ├── predictor.py    # Mô hình học máy: đặc trưng, so sánh thuật toán, kiểm định chéo, dự đoán, giải thích, cảnh báo
│   └── assistant.py    # Claude: bộ lọc phạm vi, ngữ cảnh ẩn danh, chat, trả lời theo luật khi offline
├── views/              # Blueprint: auth, common, admin (/admin), teacher (/teacher), student (/me)
├── templates/          # Giao diện Jinja2 (biểu đồ SVG vẽ phía máy chủ, không cần thư viện ngoài)
├── static/             # CSS, JS (tương tác, hiệu ứng mùa lễ)
├── experiments/        # Thực nghiệm trên dữ liệu công khai UCI Student Performance
├── docs/               # PHAN_TICH_CHUC_NANG.md, MO_HINH_AI.md, ket_qua_thuc_nghiem_uci.md
└── tests/
```

## Bảo mật

Mật khẩu băm (Werkzeug); mật khẩu tạm hiển thị một lần, bắt buộc đổi ở lần đăng nhập đầu; CSRF cho mọi POST; truy vấn có tham số; khóa tạm 5 phút sau 5 lần sai; làm mới phiên khi đăng nhập; chặn open-redirect; từ chối mặc định theo blueprint; giảng viên chỉ thấy lớp mình dạy/cố vấn; không khóa/xóa được Phòng đào tạo cuối cùng; Content-Security-Policy, X-Frame-Options; nhật ký thao tác.

Khi triển khai thật: đặt `SECRET_KEY`, chạy `gunicorn "app:create_app()"` sau HTTPS. Bộ đếm đăng nhập sai và giới hạn chat lưu trong bộ nhớ tiến trình; chạy nhiều worker thì chuyển sang Redis.

## Ghi chú

- Font *Be Vietnam Pro* tải từ Google Fonts; không có Internet thì dùng font hệ thống.
- Dữ liệu mẫu được sinh mô phỏng nên chỉ số mô hình chỉ minh họa cách đánh giá. Dùng dữ liệu thật của trường thì huấn luyện lại và xem chỉ số trước khi dùng cảnh báo.
