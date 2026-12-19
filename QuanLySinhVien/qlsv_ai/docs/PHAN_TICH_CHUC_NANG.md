# Phân tích chức năng: Quản lý sinh viên và dự đoán kết quả học tập bằng AI

## 1. Mục tiêu đề tài

Xây dựng website giúp nhà trường quản lý hồ sơ, lớp học phần, lịch học, điểm của sinh viên, và **dự đoán sớm kết quả học tập** của các môn đang học để cảnh báo, hỗ trợ sinh viên trước khi thi cuối kỳ.

Bốn câu hỏi hệ thống phải trả lời được:

1. Sinh viên đang học thế nào (điểm, chuyên cần, GPA, tín chỉ, lịch học, lịch thi)?
2. Môn nào của sinh viên nào có nguy cơ rớt trong học kỳ này, và vì sao?
3. Sinh viên nào có nguy cơ bị **cảnh báo học tập theo quy chế** cuối kỳ này, và nếu đăng ký học kỳ tới thì nên học bao nhiêu, môn nào?
4. Ai sẽ xử lý cảnh báo đó, đã xử lý tới đâu?

Hai phần của tên đề tài được gắn với nhau: phần **quản lý sinh viên** (hồ sơ, đăng ký học phần, điểm danh, điểm, lịch thi, phúc khảo, xét học vụ) tạo ra dữ liệu; phần **dự đoán bằng AI** dùng chính dữ liệu đó để cảnh báo sớm ở đúng những điểm ra quyết định của nghiệp vụ: lúc đăng ký học phần, trong học kỳ (sau mỗi lần nhập điểm, điểm danh) và trước khi xét học vụ.

## 2. Tác nhân

| Tác nhân | Vai trò trong hệ thống | Tài khoản mẫu |
|---|---|---|
| **Phòng đào tạo** (admin) | Quản trị dữ liệu đào tạo, mở lớp học phần, xếp lịch, duyệt và khóa bảng điểm, theo dõi cảnh báo toàn trường, quản lý mô hình AI, tài khoản, giao diện | `admin` / `admin123` |
| **Giảng viên** | Nhập điểm lớp mình dạy, xem dự báo của lớp, gửi cảnh báo sớm. Nếu được phân công **cố vấn học tập** thì theo dõi và xử lý cảnh báo của sinh viên lớp mình | `gv01` / `gv123456` (cố vấn lớp khóa trước) |
| **Sinh viên** (user) | Xem kết quả, lịch học, dự báo của chính mình; hỏi trợ lý học tập | `sv240001`, `sv240005` / `sv123456` |

"Cố vấn học tập" không phải là tài khoản riêng: đó là một giảng viên được gán cho lớp sinh hoạt (`classes.advisor_id`), nên tự động có thêm quyền ở mục *Cố vấn học tập*.

## 3. Chức năng theo vai trò

### 3.1. Phòng đào tạo (24 chức năng)

| Mã | Chức năng | Mô tả ngắn |
|---|---|---|
| PDT-01 | Tổng quan đào tạo | Số sinh viên có môn rủi ro cao, cảnh báo mới, tỉ lệ qua môn, phân bố mức rủi ro, rủi ro theo lớp, danh sách ưu tiên can thiệp, phân bố điểm chữ, môn tỉ lệ rớt cao, GPA toàn trường theo học kỳ |
| PDT-02 | Quản lý sinh viên | Thêm, sửa, xóa, tìm kiếm, lọc theo lớp và tình trạng; nhập từ CSV, xuất CSV; xem hồ sơ kèm bảng điểm và dự báo |
| PDT-03 | Quản lý giảng viên | Thêm giảng viên (tự tạo tài khoản, mật khẩu tạm hiện một lần), sửa, xóa |
| PDT-04 | Quản lý lớp sinh hoạt | Mã lớp, ngành, khóa, **phân công cố vấn học tập** |
| PDT-05 | Quản lý môn học | Mã, tên, tín chỉ, nhóm môn; thống kê điểm TB và tỉ lệ rớt của từng môn |
| PDT-06 | Quản lý học kỳ | Thêm học kỳ, đặt học kỳ hiện tại (quyết định môn nào được dự báo) |
| PDT-07 | Mở lớp học phần | Chọn môn, học kỳ, giảng viên, lớp sinh hoạt, sĩ số; mã lớp tự sinh |
| PDT-08 | Ghi danh | Thêm cả lớp sinh hoạt hoặc từng sinh viên (học lại, học ghép); rút sinh viên chưa có điểm |
| PDT-09 | Xếp thời khóa biểu | Thêm, sửa (đổi thứ/tiết/phòng cho cả học kỳ), xóa buổi học cố định; **tự kiểm tra trùng** phòng, giảng viên, lớp (kể cả giao nhau một phần) |
| PDT-10 | Xem thời khóa biểu theo tuần | Theo lớp hoặc theo giảng viên, có ngày cụ thể; hiển thị buổi nghỉ, dạy bù, dạy thay |
| PDT-19 | Hỗ trợ sinh viên (hộp thư bóng chat) | Danh sách cuộc trao đổi (chưa đọc lên đầu, lọc đang mở/đã giải quyết, tìm theo tên/mã), trả lời trực tiếp, câu trả lời mẫu, xem nhanh GPA/cảnh báo/cố vấn của sinh viên, đánh dấu đã giải quyết; số tin chưa đọc hiện ở menu và nút nổi |
| PDT-18 | Xử lý giảng viên vắng | Chọn giảng viên và khoảng ngày vắng → danh sách buổi bị ảnh hưởng → mỗi buổi: **dạy thay** (chỉ gợi ý giảng viên rảnh, ưu tiên cùng bộ môn), **nghỉ và dạy bù** (kiểm tra trùng phòng/giảng viên/lớp vào ngày bù) hoặc **nghỉ, xếp bù sau**; tự gửi thông báo cho sinh viên; xem và hủy các thay đổi |
| PDT-11 | Duyệt bảng điểm | Xem/sửa điểm, **khóa** bảng điểm đã nộp, mở lại cho giảng viên sửa |
| PDT-12 | Cảnh báo học tập | Quét dự báo AI để tạo cảnh báo, lọc theo trạng thái/nguồn/lớp, cập nhật xử lý |
| PDT-13 | Mô hình AI | Xem chỉ số đánh giá, so sánh với ước lượng đơn giản, mức đóng góp từng yếu tố, biểu đồ dự đoán so với thực tế; huấn luyện lại; chọn phiên bản; bật/tắt Claude; hạn mức câu hỏi; thống kê sử dụng AI |
| PDT-14 | Thông báo | Đăng cho tất cả, theo vai trò hoặc theo lớp; ghim, xóa |
| PDT-15 | Tài khoản | Tạo tài khoản sinh viên hàng loạt, tạo tài khoản Phòng đào tạo, đặt lại mật khẩu, khóa/mở, xóa |
| PDT-16 | Giao diện theo mùa lễ | Tự động theo lịch, ép một theme, tắt hiệu ứng, đổi tên trường, xem thử, xem lịch đổi giao diện |
| PDT-17 | Nhật ký hệ thống | Ai đã thay đổi gì: điểm, hồ sơ, tài khoản, cảnh báo, lịch, điểm danh, phúc khảo, xét học vụ, mô hình |
| PDT-20 | Đăng ký học phần | Đặt đợt đăng ký (ngày mở, ngày đóng) cho từng học kỳ; xem sĩ số từng lớp học phần; danh sách sinh viên chưa đăng ký hoặc chưa đủ khối lượng tối thiểu để cố vấn nhắc |
| PDT-21 | Lịch thi | **Tự xếp** lịch thi trong 2 tuần cuối học kỳ (không SV nào thi 2 môn cùng ca, hạn chế 2 môn/ngày, không trùng phòng); sửa từng ca có kiểm tra trùng; danh sách SV không đủ điều kiện dự thi |
| PDT-22 | Phúc khảo | Mở đợt nhận đơn cho một học kỳ; xử lý đơn: nhập điểm cuối kỳ sau chấm lại (tổng kết, điểm chữ tính lại) hoặc giữ nguyên, trả lời sinh viên; ghi nhật ký |
| PDT-23 | Xét học vụ | Xét cảnh báo học tập và đề nghị buộc thôi học cho học kỳ đã đủ điểm theo Điều 11 Quy chế (TT 08/2021); xét lại tự cập nhật các học kỳ sau; **dự báo bằng AI** danh sách có nguy cơ bị cảnh báo cuối kỳ này |
| PDT-24 | Quy định đào tạo | Cấu hình tỉ lệ vắng tối đa để được dự thi, khối lượng đăng ký tối thiểu/tối đa (và mức cho SV bị cảnh báo), số lần cảnh báo liên tiếp thì đề nghị thôi học, khối lượng chuẩn một năm |

### 3.2. Giảng viên

| Mã | Chức năng | Mô tả ngắn |
|---|---|---|
| GV-01 | Tổng quan | Lớp học phần học kỳ này, tiến độ nhập giữa kỳ, TB giữa kỳ, tỉ lệ qua môn dự kiến, lịch dạy hôm nay, sinh viên cần quan tâm |
| GV-02 | Lớp học phần của tôi | Danh sách theo học kỳ, trạng thái bảng điểm |
| GV-03 | Nhập điểm | Bảng nhập nhanh cả lớp, tự tính tổng kết khi đủ 3 cột, đánh dấu ô đã sửa/ô sai, cảnh báo khi rời trang chưa lưu; nhập/xuất CSV. **Chỉ lớp mình dạy, chỉ khi bảng điểm đang mở** |
| GV-04 | Nộp bảng điểm | Khi cả lớp đủ 3 cột; sau khi nộp không sửa được nữa |
| GV-05 | Dự báo AI của lớp | Phân bố mức rủi ro, tỉ lệ qua môn dự kiến, từng sinh viên với điểm dự đoán, xác suất rớt và yếu tố ảnh hưởng |
| GV-06 | Gửi cảnh báo sớm | Chọn mức (theo dõi / cảnh báo / nghiêm trọng) và ghi lý do; đến cố vấn và sinh viên |
| GV-07 | Lịch giảng dạy | Thời khóa biểu theo tuần, gồm cả buổi được phân công dạy thay; trang chủ có mục *Thay đổi lịch dạy sắp tới* |
| GV-08 | Cố vấn học tập | Danh sách sinh viên lớp cố vấn (xếp sinh viên có rủi ro lên đầu), xử lý cảnh báo, ghi chú tư vấn, **gợi ý biện pháp hỗ trợ** bằng trợ lý AI |
| GV-09 | Trợ lý phân tích lớp học | Chat giới hạn trong dữ liệu các lớp mình phụ trách |
| GV-10 | Thông báo | Gửi cho lớp học phần mình dạy hoặc lớp mình cố vấn |
| GV-11 | Điểm danh | Chọn buổi học (đã trừ buổi nghỉ, có buổi dạy bù), đánh dấu có mặt / đi muộn / vắng có phép / vắng; nhắc buổi chưa điểm danh; tổng hợp số buổi vắng, SV **cấm thi** và **sát ngưỡng**; chép điểm chuyên cần gợi ý vào bảng điểm. Bảng điểm đánh dấu SV cấm thi và chặn nhập điểm cuối kỳ khác 0 |
| GV-12 | Lịch thi | Ca thi, phòng thi các lớp mình dạy, số SV không đủ điều kiện dự thi |
| GV-13 | Dự báo học vụ lớp cố vấn | Trong mục Cố vấn học tập: sinh viên có thể bị cảnh báo học tập cuối kỳ (AI + quy chế) kèm lý do |

### 3.3. Sinh viên

| Mã | Chức năng | Mô tả ngắn |
|---|---|---|
| SV-01 | Tổng quan | Lời chào theo mùa lễ, GPA, xếp loại, tín chỉ, GPA học kỳ dự kiến, cảnh báo đang mở, môn đang học xếp theo rủi ro, lịch hôm nay và ngày mai, thông báo, biểu đồ GPA |
| SV-02 | Kết quả học tập | Bảng điểm theo học kỳ, GPA học kỳ và tích lũy (lấy lần học cao nhất), môn cần học lại, in bảng điểm |
| SV-03 | Dự báo học tập | Mỗi môn: điểm dự đoán, xác suất rớt, mức rủi ro, yếu tố ảnh hưởng, điểm cần đạt cho D/C/B/A, thanh **"thử tính"**; GPA dự kiến; mục tiêu GPA tích lũy |
| SV-04 | Giải thích và lập kế hoạch ôn tập | Nút bấm: Claude (hoặc luật cố định) diễn giải dự báo và chia giờ tự học |
| SV-05 | Trợ lý học tập | Chat về điểm, dự báo, điểm cần đạt, lịch học, kế hoạch ôn tập của chính mình |
| SV-06 | Lịch học | Thời khóa biểu theo tuần; buổi nghỉ, dạy bù, dạy thay được đánh dấu; lịch hôm nay/ngày mai và trợ lý học tập cũng báo đúng buổi nghỉ |
| SV-07 | Thông báo và cảnh báo | Bảng tin và cảnh báo học tập của mình cùng ghi chú xử lý |
| SV-09 | Bóng chat với Phòng đào tạo | Nút nổi ở mọi trang: nhắn tin trực tiếp cho cán bộ, chọn chủ đề nhanh, tin mới tự hiện, số tin chưa đọc, trạng thái "đã xem"; ngoài giờ hành chính có tin tự động báo thời gian phản hồi. Không qua AI |
| SV-08 | Hồ sơ | Xem thông tin học vụ, cố vấn; sửa email, số điện thoại, địa chỉ |
| SV-10 | Đăng ký học phần | Trong đợt đăng ký: đăng ký/hủy lớp học phần, kiểm tra sĩ số, trùng lịch, môn đã đạt, giới hạn tín chỉ (thấp hơn khi đang bị cảnh báo). **Mỗi môn có dự báo "nếu đăng ký"** (điểm, xác suất rớt) và GPA học kỳ dự kiến của các môn đã chọn |
| SV-11 | Chuyên cần | Số buổi vắng / tổng số buổi từng môn, số buổi còn được vắng, điểm chuyên cần tạm tính, lịch sử điểm danh |
| SV-12 | Lịch thi | Ngày, ca, phòng thi và điều kiện dự thi từng môn |
| SV-13 | Phúc khảo | Gửi đơn phúc khảo trong đợt mở (mỗi môn một đơn), theo dõi kết quả |
| SV-14 | Kết quả xét học vụ và dự báo | Lịch sử xét học vụ các học kỳ (trang Kết quả học tập); dự báo có bị cảnh báo cuối kỳ này không và vì sao (trang Dự báo học tập) |

### 3.4. Chức năng chung

Đăng nhập, đăng xuất, đổi mật khẩu (bắt buộc ở lần đầu), xem trang *Về AI trong hệ thống*, bật/tắt hiệu ứng mùa lễ trên máy mình.

## 4. Ma trận phân quyền

| Dữ liệu / thao tác | Phòng đào tạo | Giảng viên | Sinh viên |
|---|---|---|---|
| Hồ sơ sinh viên | Toàn bộ, sửa/xóa | SV lớp mình dạy hoặc cố vấn, chỉ xem | Của mình; sửa thông tin liên hệ |
| Điểm | Toàn bộ; sửa khi chưa khóa; khóa/mở | Lớp mình dạy; sửa khi bảng điểm đang mở | Của mình, chỉ xem |
| Dự báo AI | Toàn trường | Lớp mình dạy, lớp cố vấn | Của mình |
| Cảnh báo | Tạo (quét AI), xử lý tất cả | Gửi cho SV lớp mình dạy; xử lý nếu là cố vấn | Xem của mình |
| Ghi chú tư vấn | Xem | Cố vấn: thêm, xem | Không |
| Lớp HP, lịch, môn, học kỳ | Toàn quyền | Xem lịch của mình | Xem lịch của mình |
| Thay đổi lịch khi GV vắng (dạy thay, nghỉ, dạy bù) | Tạo, hủy | Xem thay đổi của lớp mình và buổi mình dạy thay | Xem thay đổi của lớp mình, nhận thông báo |
| Bóng chat hỗ trợ | Đọc, trả lời mọi cuộc trao đổi, đóng/mở lại | Không | Chỉ cuộc trao đổi của mình |
| Điểm danh | Xem tổng hợp, danh sách cấm thi | Lớp mình dạy: điểm danh, sửa | Của mình, chỉ xem |
| Đăng ký học phần | Đặt đợt đăng ký, xem thống kê | Không | Đăng ký/hủy cho mình trong đợt mở |
| Lịch thi | Xếp tự động, sửa | Xem lớp mình dạy | Xem của mình |
| Phúc khảo | Mở đợt, xử lý đơn, cập nhật điểm | Không | Gửi đơn cho môn của mình |
| Xét học vụ | Xét, xét lại, xem dự báo toàn trường | Cố vấn: xem dự báo lớp mình | Xem kết quả và dự báo của mình |
| Tài khoản, mô hình AI, giao diện, nhật ký | Toàn quyền | Không | Không |

Cài đặt: mỗi vai trò có một blueprint riêng (`/admin`, `/teacher`, `/me`) tự chặn vai trò khác ngay từ `before_request`, nên route mới mặc định bị từ chối. Giảng viên còn bị kiểm tra quyền trên từng lớp học phần và từng sinh viên.

## 5. Quy trình nghiệp vụ chính

**Bảng điểm**: Phòng đào tạo mở lớp học phần → ghi danh → giảng viên nhập chuyên cần, giữa kỳ (dự báo cập nhật ngay) → nhập cuối kỳ → nộp → Phòng đào tạo khóa (hoặc mở lại).

**Cảnh báo sớm**: Mô hình dự đoán các môn đang học → Phòng đào tạo quét và tạo cảnh báo cho môn rủi ro cao, hoặc giảng viên gửi cảnh báo kèm lý do → cố vấn học tập nhận xử lý, ghi chú, dùng trợ lý gợi ý biện pháp → đánh dấu đã xử lý. Sinh viên thấy cảnh báo và ghi chú xử lý của mình.

**Giảng viên vắng**: Giảng viên báo vắng (trực tiếp/điện thoại) → Phòng đào tạo mở *Giảng viên vắng*, chọn giảng viên và khoảng ngày → với từng buổi chọn dạy thay (giảng viên rảnh giờ đó), nghỉ và dạy bù (ngày, tiết, phòng không trùng), hoặc nghỉ và xếp bù sau → hệ thống ghi thay đổi cho đúng ngày, gửi thông báo đến lớp học phần → lịch tuần, lịch hôm nay của sinh viên và giảng viên tự cập nhật. Hủy thay đổi thì buổi học trở lại như lịch cố định và sinh viên được báo lại.

**Hỗ trợ qua bóng chat**: Sinh viên bấm nút nổi "Hỏi Phòng đào tạo", chọn chủ đề hoặc nhập câu hỏi → tin nhắn vào hộp thư *Hỗ trợ sinh viên* (ngoài giờ thì sinh viên nhận tin tự động về thời gian phản hồi) → cán bộ mở cuộc trao đổi (tin được đánh dấu đã xem), xem nhanh tình hình học tập của sinh viên, trả lời (có thể dùng câu mẫu) → sinh viên thấy trả lời và số tin chưa đọc trên nút nổi ở bất kỳ trang nào → cán bộ đánh dấu đã giải quyết; sinh viên nhắn tiếp thì cuộc trao đổi tự mở lại. Nội dung bóng chat không gửi cho AI.

**Đăng ký học phần**: Phòng đào tạo mở lớp học phần học kỳ tới, xếp lịch, đặt đợt đăng ký → sinh viên xem lớp theo kế hoạch của lớp, lớp học lại, lớp khác; mỗi môn có dự báo nếu đăng ký → đăng ký (kiểm tra sĩ số, trùng lịch, đã đạt, giới hạn tín chỉ) hoặc hủy trong đợt → Phòng đào tạo theo dõi sĩ số và danh sách chưa đủ khối lượng.

**Điểm danh và điều kiện dự thi**: Giảng viên điểm danh từng buổi → hệ thống cập nhật tỉ lệ vắng (cũng là đặc trưng của mô hình dự báo) → chạm ngưỡng: sinh viên thấy cảnh báo trên trang dự báo; vượt ngưỡng: không đủ điều kiện dự thi, dự báo môn đó thành "không thể qua", cảnh báo sớm được tạo khi quét, bảng điểm chặn nhập điểm cuối kỳ khác 0 → cuối kỳ giảng viên chép điểm chuyên cần gợi ý vào bảng điểm.

**Lịch thi**: Phòng đào tạo bấm xếp tự động → sửa tay từng ca nếu cần (hệ thống báo trùng phòng, trùng sinh viên) → sinh viên và giảng viên xem lịch thi kèm điều kiện dự thi.

**Phúc khảo**: Phòng đào tạo mở đợt cho học kỳ vừa có điểm → sinh viên gửi đơn → hội đồng chấm lại → Phòng đào tạo nhập điểm mới hoặc giữ nguyên, trả lời → nếu điểm đổi thì xét lại học vụ học kỳ đó.

**Xét học vụ**: Trong học kỳ, Phòng đào tạo và cố vấn xem **dự báo** (điểm AI dự đoán cho các môn đang học + điều kiện quy chế) để can thiệp sớm → cuối kỳ, khi mọi lớp đã đủ điểm, Phòng đào tạo bấm xét → danh sách cảnh báo học tập và đề nghị buộc thôi học (2 lần cảnh báo liên tiếp) → sinh viên thấy kết quả; học kỳ sau bị giới hạn khối lượng đăng ký.

**Giao diện mùa lễ**: Mỗi lần tải trang, hệ thống xét ngày hiện tại thuộc cửa sổ của dịp lễ nào (âm lịch cho Tết và Trung thu) → chọn theme (hoặc theme do Phòng đào tạo ép) → đổi màu, lời chào, hình minh họa, hiệu ứng.

## 6. AI trong hệ thống: dùng vào việc gì, không dùng vào việc gì

### 6.1. Mục đích (đúng với đề tài)

| Thành phần | Kỹ thuật | Việc làm |
|---|---|---|
| **Dự đoán** | Học máy (scikit-learn): so sánh 5 thuật toán hồi quy và 4 thuật toán phân loại, tự chọn mô hình tốt nhất | Dự đoán điểm tổng kết và xác suất rớt của từng môn đang học, và của môn **dự định đăng ký**; suy ra mức rủi ro, GPA dự kiến, **dự báo xét học vụ** |
| **Giải thích** | Thay từng đặc trưng bằng giá trị phổ biến và đo mức thay đổi dự đoán | Cho biết yếu tố nào kéo dự đoán lên/xuống bao nhiêu điểm |
| **Diễn giải, tư vấn** | Mô hình ngôn ngữ Claude (tùy chọn) | Diễn giải dự báo thành kế hoạch ôn tập; gợi ý biện pháp hỗ trợ cho cố vấn; trả lời câu hỏi về dữ liệu học tập của chính người hỏi |

### 6.2. Không dùng AI để

- Tính điểm, quy đổi điểm, tính điểm cần đạt: đều bằng **công thức** (`core/grading.py`).
- Làm bài tập, giảng nội dung môn học, viết code, viết văn bản, trả lời chuyện ngoài lề.
- Xem hoặc tiết lộ dữ liệu của người khác; sửa điểm; ra quyết định học vụ. Quyết định luôn do con người.

### 6.3. Mô hình học máy

Chi tiết (bài toán, dữ liệu, đặc trưng, thuật toán, cách đánh giá, thực nghiệm trên dữ liệu công khai) ở **docs/MO_HINH_AI.md**. Tóm tắt:

- **Đầu vào** (chỉ dữ liệu học tập): điểm chuyên cần, giữa kỳ, **tỉ lệ buổi vắng** (từ điểm danh), **số tín chỉ học kỳ**, GPA tích lũy trước học kỳ, GPA học kỳ gần nhất, điểm TB các môn đã học, điểm TB nhóm môn cùng loại, số môn từng rớt, điểm TB lịch sử của môn. Không dùng giới tính, quê quán hay thông tin cá nhân.
- **Huấn luyện và chọn mô hình**: mỗi lần huấn luyện so sánh Ridge, kNN, cây quyết định, rừng ngẫu nhiên, HistGB (hồi quy) và hồi quy logistic, cây quyết định, rừng ngẫu nhiên, HistGB (phân loại) bằng **kiểm định chéo 5 phần chia theo sinh viên**; chọn hồi quy có MAE nhỏ nhất, phân loại có F1 cao nhất ở ngưỡng cảnh báo; so với ước lượng đơn giản.
- **Ba thời điểm**: mỗi bản ghi được tạo thành 3 dòng (đầu kỳ, có chuyên cần, có giữa kỳ) để dự đoán được ở mọi giai đoạn, kể cả trước khi đăng ký.
- **Ràng buộc**: dự đoán luôn nằm trong khoảng điểm công thức cho phép; môn "không thể qua" (kể cả do cấm thi) có xác suất rớt 100%.
- **Mức rủi ro**: < 15% thấp, 15–35% trung bình, 35–60% cao, từ 60% rất cao.
- **Không có scikit-learn**: tự chuyển sang ước lượng thống kê và ghi rõ trên giao diện.

### 6.4. Chống dùng sai mục đích và bảo vệ dữ liệu

1. Bộ lọc phạm vi chạy trên máy chủ trước khi gọi AI: từ chối làm bài hộ, viết code/văn bản, chuyện ngoài lề, hỏi điểm người khác, xin sửa điểm, cố vượt quy tắc.
2. System prompt buộc Claude trả về `[NGOAI_PHAM_VI]` cho câu hỏi ngoài phạm vi; hệ thống đổi thành lời từ chối thân thiện.
3. Giới hạn 500 ký tự mỗi câu hỏi, 3 giây giữa hai câu, số câu mỗi ngày do Phòng đào tạo cấu hình.
4. Ẩn danh: dữ liệu gửi Claude không có họ tên, mã SV, email, SĐT. Với giảng viên, sinh viên được gửi dưới bí danh `SV-01`…, tên thật chỉ ghép lại trên máy chủ.
5. Nhật ký AI chỉ lưu loại tính năng và kết quả, không lưu nội dung câu hỏi.
6. Không có khóa API hoặc lỗi mạng: trả lời theo luật cố định và ghi rõ "không dùng AI tạo sinh".

Các điểm trên đều có kiểm thử tự động trong `tests/`.

## 7. Giao diện theo mùa lễ

| Dịp | Ngày chính | Hiển thị | Hiệu ứng |
|---|---|---|---|
| Tết Dương lịch | 1/1 | 27/12 – 3/1 | Pháo hoa |
| Tết Nguyên đán | Mùng 1 tháng Giêng (âm lịch) | Rằm tháng Chạp – mùng 10 tháng Giêng | Cánh mai, đào |
| 30/4 – 1/5 | 30/4 | 20/4 – 2/5 | Sao vàng |
| Quốc khánh | 2/9 | 25/8 – 3/9 | Sao vàng |
| Trung thu | Rằm tháng Tám (âm lịch) | Mùng 1 – 16 tháng Tám | Đèn lồng, trăng |
| Nhà giáo Việt Nam | 20/11 | 10/11 – 21/11 | Hoa |
| Giáng sinh | 24/12 | 1/12 – 26/12 | Tuyết |

Âm lịch được tính bằng thuật toán thiên văn của Hồ Ngọc Đức (múi giờ +7). Hiệu ứng chỉ chạy ở dải chào mừng, dừng khi tab ẩn và tắt khi người dùng bật "giảm chuyển động".

## 8. Tham khảo và điểm khác biệt

| Nguồn tham khảo | Ý tưởng được áp dụng | Khác biệt trong đề tài này |
|---|---|---|
| EAB Navigate (hệ thống hỗ trợ thành công sinh viên) | Mô hình dự đoán học trên dữ liệu lịch sử; dải rủi ro xanh/vàng/đỏ; giảng viên và cố vấn gửi cảnh báo sớm, theo dõi xử lý | Dự đoán ở mức **từng môn trong học kỳ** (không phải khả năng tốt nghiệp); có giải thích yếu tố và điểm cần đạt |
| Moodle Learning Analytics | Mô hình minh bạch, có công cụ đánh giá trên dữ liệu của trường | Đặc trưng từ điểm thay vì hoạt động trên LMS; so sánh trực tiếp với ước lượng đơn giản |
| Phần mềm quản lý đào tạo tín chỉ ở Việt Nam | Quản lý SV/GV, đăng ký học phần, thời khóa biểu, điểm danh, lịch thi, điểm, phúc khảo, xét học vụ, cố vấn học tập | Thêm dự báo ở lúc đăng ký và trong học kỳ, dự báo xét học vụ, cảnh báo sớm, trợ lý giới hạn phạm vi, giao diện theo mùa lễ |
| Quy chế đào tạo trình độ đại học (Thông tư 08/2021/TT-BGDĐT) | Điều kiện cảnh báo học tập, buộc thôi học (Điều 11); giới hạn khối lượng đăng ký | Áp dụng quy chế lên điểm **dự đoán** để cảnh báo trước khi học kỳ kết thúc |
| Bộ dữ liệu UCI Student Performance (Cortez & Silva, 2008) | Bài toán dự đoán điểm cuối kỳ từ điểm thành phần, vắng, số lần rớt | Dùng để kiểm chứng phương pháp trên dữ liệu thật (`experiments/thuc_nghiem_uci.py`) |
| Tài liệu QLSV v2 (bạn gửi) | Công thức điểm, điểm cần đạt, mức rủi ro, bảo mật cơ bản | Viết lại kiến trúc: lớp học phần, giảng viên gắn tài khoản, cố vấn học tập, học kỳ, cảnh báo, mô hình học máy thật, chat có bộ lọc, theme lễ, biểu đồ, kiểm thử |

## 9. Cơ sở dữ liệu

`users`, `teachers`, `classes` (lớp sinh hoạt + cố vấn), `students`, `courses`, `semesters`, `sections` (lớp học phần + trạng thái bảng điểm), `enrollments` (ghi danh + điểm), `schedule` (lịch cố định hằng tuần), `schedule_changes` (thay đổi theo ngày: dạy thay, nghỉ, dạy bù), `announcements`, `support_threads` và `support_messages` (bóng chat sinh viên – Phòng đào tạo), `alerts`, `advising_notes`, `attendance_sessions` và `attendance_records` (điểm danh từng buổi), `exams` (lịch thi), `regrade_requests` (phúc khảo), `academic_standings` (kết quả xét học vụ), `model_runs` (phiên bản mô hình + chỉ số so sánh thuật toán), `ai_logs`, `chat_messages`, `settings` (gồm quy định đào tạo), `audit_log`. Học kỳ có thêm cột đợt đăng ký (`reg_open`, `reg_close`) và đợt phúc khảo (`regrade_open`, `regrade_close`); CSDL cũ được tự bổ sung cột khi khởi động.
