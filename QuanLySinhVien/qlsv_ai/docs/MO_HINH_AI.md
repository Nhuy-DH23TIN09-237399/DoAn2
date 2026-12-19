# Chương mô hình AI: dự đoán kết quả học tập

Tài liệu này mô tả phần "dự đoán kết quả học tập bằng AI" của đề tài theo trình tự của một báo cáo học máy: bài toán, dữ liệu, đặc trưng, thuật toán, cách đánh giá, kết quả, cách đưa vào nghiệp vụ và giới hạn. Mã nguồn tương ứng: `ai/predictor.py` (mô hình), `core/standing.py` (dự báo xét học vụ), `core/registration.py` (dự báo khi đăng ký), `experiments/thuc_nghiem_uci.py` (thực nghiệm dữ liệu công khai).

## 1. Bài toán

Với mỗi lượt sinh viên học một môn (một dòng `enrollments`) chưa có điểm tổng kết, dự đoán:

1. **Điểm tổng kết** hệ 10: bài toán hồi quy.
2. **Khả năng rớt môn** (tổng kết dưới 4,0): bài toán phân loại nhị phân, đầu ra là xác suất.

Dự đoán phải dùng được ở ba thời điểm của nghiệp vụ, vì đó là lúc cần ra quyết định:

| Thời điểm | Dữ liệu đã có | Ai dùng kết quả |
|---|---|---|
| Trước khi học (lúc đăng ký học phần) | Lịch sử học tập, khối lượng đăng ký | Sinh viên chọn môn, chọn khối lượng |
| Trong học kỳ | Thêm điểm danh, chuyên cần, giữa kỳ | Giảng viên, cố vấn gửi cảnh báo sớm; sinh viên lập kế hoạch ôn tập |
| Trước khi xét học vụ | Toàn bộ điểm thành phần | Phòng đào tạo, cố vấn can thiệp với sinh viên có nguy cơ bị cảnh báo học tập |

## 2. Dữ liệu

- **Nguồn**: các lượt học đã có điểm tổng kết trong CSDL của hệ thống. Bản demo dùng dữ liệu mô phỏng (`core/seed.py`): 90 sinh viên, 4 học kỳ đã có điểm, 1.500 lượt điểm, khoảng 31.000 bản ghi điểm danh. Điểm được sinh từ năng lực tiềm ẩn của sinh viên, độ khó của môn và mức chuyên cần, nên có quy luật thật để học, nhưng **không phải dữ liệu thật**.
- **Ba thời điểm cho mỗi bản ghi**: mỗi lượt học được nhân thành 3 dòng bằng cách ẩn bớt cột (đầu kỳ: ẩn chuyên cần, giữa kỳ, tỉ lệ vắng; có chuyên cần: ẩn giữa kỳ; có giữa kỳ: đủ). Một mô hình duy nhất học được cả ba tình huống; 1.500 lượt thành 4.500 dòng.
- **Chống rò rỉ thông tin**: đặc trưng lịch sử chỉ lấy từ các học kỳ **trước** học kỳ của bản ghi; điểm trung bình lịch sử của môn loại chính bản ghi đó ra (leave-one-out).

## 3. Đặc trưng

| Đặc trưng | Ý nghĩa | Có ở thời điểm |
|---|---|---|
| Điểm chuyên cần | Do giảng viên nhập (có thể chép từ điểm danh) | Từ giữa học kỳ |
| Điểm giữa kỳ | | Sau khi thi giữa kỳ |
| Tỉ lệ buổi vắng | (vắng + vắng có phép) / số buổi đã điểm danh | Từ buổi điểm danh đầu tiên |
| Số tín chỉ học kỳ này | Tổng tín chỉ sinh viên đăng ký trong học kỳ | Ngay lúc đăng ký |
| GPA tích lũy trước học kỳ | Hệ 4 | Luôn có (trừ học kỳ đầu) |
| GPA học kỳ gần nhất | | |
| Điểm TB các môn đã học | Hệ 10 | |
| Điểm TB nhóm môn cùng loại | Cùng tiền tố mã môn (INT, MAT...) | |
| Số môn từng rớt | | |
| Điểm TB lịch sử của môn | Độ khó của môn, tính từ các khóa trước | Khi môn đã có ít nhất 3 lượt điểm |

**Không dùng**: giới tính, ngày sinh, quê quán, thông tin liên hệ hay bất kỳ dữ liệu cá nhân nào. Giá trị thiếu được để trống (NaN): HistGB xử lý trực tiếp, các thuật toán khác dùng điền trung vị kèm cột đánh dấu "bị thiếu".

## 4. Thuật toán được so sánh

Mỗi lần Phòng đào tạo bấm *Huấn luyện lại*, hệ thống huấn luyện và đánh giá tất cả:

| Hồi quy (điểm) | Phân loại (rớt) |
|---|---|
| Hồi quy tuyến tính Ridge | Hồi quy logistic |
| k láng giềng gần nhất (k = 25, trọng số theo khoảng cách) | Cây quyết định (độ sâu 6) |
| Cây quyết định (độ sâu 6) | Rừng ngẫu nhiên (120 cây) |
| Rừng ngẫu nhiên (120 cây) | Gradient Boosting (HistGB) |
| Gradient Boosting (HistGB) | |

Mốc so sánh không dùng học máy ("ước lượng đơn giản"): coi phần điểm còn thiếu bằng trung bình các cột đã có, hoặc điểm TB các môn trước, hoặc 6,0.

## 5. Cách đánh giá

- **Kiểm định chéo 5 phần chia theo sinh viên** (`GroupKFold`): mọi bản ghi của một sinh viên nằm cùng một phần, nên khi đánh giá, mô hình chưa từng thấy sinh viên đó. Đây là tình huống thật: dự đoán cho sinh viên mới hoặc học kỳ mới.
- **Chỉ số hồi quy**: MAE (sai số tuyệt đối trung bình, đơn vị điểm), độ lệch MAE giữa các phần, RMSE, R², MAE riêng từng thời điểm.
- **Chỉ số phân loại**: AUC; F1, recall (tỉ lệ sinh viên rớt thật được cảnh báo), precision (tỉ lệ cảnh báo đúng) ở ngưỡng xác suất 35%, là ngưỡng hệ thống dùng để tạo cảnh báo.
- **Chọn mô hình**: hồi quy có MAE nhỏ nhất và phân loại có F1 cao nhất ở ngưỡng cảnh báo (đo ở thời điểm có giữa kỳ). Chọn theo F1 thay vì AUC vì cảnh báo được bật ở một ngưỡng cố định: cần cân bằng giữa bỏ sót sinh viên rớt và cảnh báo nhầm. Sau đó huấn luyện lại mô hình đã chọn trên toàn bộ dữ liệu.
- **Mức đóng góp của đặc trưng**: permutation importance trên một nhóm sinh viên tách riêng.

## 6. Kết quả trên dữ liệu demo

Số liệu của lần chạy khi viết tài liệu. Dữ liệu demo sinh lại theo ngày chạy nên số liệu có thể lệch nhẹ; trang *Mô hình AI* luôn hiện số của phiên bản đang dùng.

**Dự đoán điểm** (đo khi đã có giữa kỳ; mốc so sánh đơn giản: MAE 0,814):

| Thuật toán | MAE | ± | RMSE | R² | MAE đầu kỳ |
|---|---:|---:|---:|---:|---:|
| **Gradient Boosting (HistGB)**, được chọn | **0,500** | 0,031 | 0,668 | 0,817 | 0,726 |
| Rừng ngẫu nhiên | 0,558 | 0,021 | 0,735 | 0,779 | 0,745 |
| kNN | 0,693 | 0,046 | 0,878 | 0,685 | 0,865 |
| Ridge | 0,709 | 0,032 | 0,898 | 0,670 | 1,104 |
| Cây quyết định | 0,724 | 0,047 | 0,942 | 0,637 | 1,105 |

**Dự đoán rớt** (tỉ lệ rớt thực tế 4,5%):

| Thuật toán | AUC | F1 | Recall | Precision |
|---|---:|---:|---:|---:|
| **Gradient Boosting (HistGB)**, được chọn | 0,961 | **0,730** | 63% | 88% |
| Rừng ngẫu nhiên | 0,968 | 0,621 | 54% | 74% |
| Cây quyết định | 0,909 | 0,603 | 61% | 59% |
| Hồi quy logistic | 0,936 | 0,437 | 39% | 50% |

**Sai số theo thời điểm** (mô hình được chọn so với mốc đơn giản): đầu kỳ 0,726 so với 1,189; có chuyên cần 0,678 so với 1,856; có giữa kỳ 0,500 so với 0,814. Có thêm điểm thành phần thì dự đoán sát hơn; đây là căn cứ để hệ thống nhắc giảng viên nhập giữa kỳ sớm.

**Đặc trưng đóng góp nhiều nhất**: điểm giữa kỳ (42%), điểm TB lịch sử của môn (31%), tỉ lệ buổi vắng (7%), điểm TB các môn đã học (6%), điểm chuyên cần (6%), số tín chỉ học kỳ (4%).

**Cách đọc**: các mô hình dạng cây kết hợp (HistGB, rừng ngẫu nhiên) tốt hơn rõ mô hình tuyến tính, vì quan hệ giữa vắng học, điểm thành phần và kết quả không tuyến tính (ví dụ vượt ngưỡng vắng thì bị cấm thi). Với dữ liệu mô phỏng, các con số chỉ minh họa phương pháp; xem mục 7 cho dữ liệu thật.

## 7. Thực nghiệm trên dữ liệu công khai

Để kiểm chứng phương pháp trên dữ liệu thật, `experiments/thuc_nghiem_uci.py` chạy **cùng các thuật toán, cùng cách đánh giá** trên bộ dữ liệu UCI Student Performance (Cortez & Silva, 2008; 395 học sinh môn Toán, 649 học sinh môn tiếng Bồ Đào Nha). Chỉ dùng đặc trưng học tập tương ứng với hệ thống: G1, G2 (điểm kỳ 1, kỳ 2), số lần rớt trước đó, số buổi vắng, thời gian tự học; mục tiêu là G3 quy về thang 10 và rớt (G3 dưới 10/20).

```
python experiments/thuc_nghiem_uci.py            # tự tải dữ liệu từ UCI
python experiments/thuc_nghiem_uci.py --data student.zip
```

Kết quả được ghi vào `docs/ket_qua_thuc_nghiem_uci.md` (bảng MAE/RMSE/R² và AUC/F1/recall/precision theo 3 thời điểm, kèm nhận xét để đưa vào báo cáo). Môi trường dựng bản này không có Internet nên tệp kết quả cần được tạo bằng cách chạy lệnh trên trên máy có mạng.

## 8. Đưa dự đoán vào nghiệp vụ

| Nơi dùng | Cách dùng |
|---|---|
| Đăng ký học phần | Với từng môn chưa đăng ký, tạo một bản ghi giả định (chưa có điểm thành phần, khối lượng = các môn đã chọn + môn đó) rồi dự đoán. Hiện điểm và xác suất rớt "nếu đăng ký", GPA học kỳ dự kiến của lựa chọn hiện tại |
| Trong học kỳ | Dự báo cập nhật ngay khi giảng viên nhập điểm hoặc điểm danh. Môn vượt ngưỡng vắng: điểm cuối kỳ tính là 0, dự báo thành "không thể qua" |
| Cảnh báo sớm | Phòng đào tạo quét: môn có xác suất rớt từ 35% hoặc không thể qua được tạo cảnh báo, chuyển cho cố vấn học tập |
| Xét học vụ | Thay điểm các môn đang học bằng điểm dự đoán rồi áp dụng nguyên văn điều kiện cảnh báo của quy chế (Điều 11, TT 08/2021) để ra danh sách có nguy cơ, trước khi học kỳ kết thúc |

Ràng buộc luôn áp dụng: dự đoán bị kẹp trong khoảng điểm công thức cho phép; môn đã chắc chắn qua có xác suất rớt 0%, môn không thể qua có xác suất 100%.

## 9. Giải thích dự đoán

Với từng dự đoán, hệ thống thay lần lượt mỗi đặc trưng bằng giá trị phổ biến (trung vị) và đo dự đoán thay đổi bao nhiêu điểm; ba yếu tố thay đổi nhiều nhất được hiện kèm chiều tác động (kéo lên hay kéo xuống). Claude (nếu bật) chỉ diễn giải các con số này thành lời và kế hoạch ôn tập, không tự tính hay dự đoán.

## 10. Giới hạn và sử dụng có trách nhiệm

- Dự đoán là thông tin tham khảo để hỗ trợ sớm, **không** dùng để xếp loại, kỷ luật hay quyết định học vụ. Quyết định luôn do con người.
- Môn mới mở chưa có dữ liệu lịch sử: dự đoán chỉ dựa vào kết quả của sinh viên nên các môn này có dự báo gần giống nhau; giao diện ghi rõ "môn mới mở".
- Mô hình học từ dữ liệu quá khứ của chính trường; khi chương trình, cách chấm hoặc đối tượng sinh viên thay đổi, cần huấn luyện lại và xem lại các chỉ số trên trang *Mô hình AI* trước khi dùng để cảnh báo.
- Mỗi phiên bản mô hình được lưu cùng chỉ số; Phòng đào tạo có thể quay lại phiên bản trước.
