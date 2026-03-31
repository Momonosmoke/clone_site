# Clone Site Tool (Hostinger + WordPress)

Bộ tool này giúp clone 1 backup `.wpress` sang nhiều website WordPress trên Hostinger bằng giao diện UI, phù hợp cho user không rành kỹ thuật.

## Chế độ tự động hoàn toàn (khuyến nghị)

UI đã có `Quick Setup` để giảm nhập tay gần như toàn bộ:

1. Dán SSH command từ Hostinger (ví dụ: `ssh -p 65002 user@host`).
2. Bấm `1-Click Auto Setup`.
3. UI sẽ tự:
   - Parse host/port/user.
   - Tự chọn SSH key phổ biến trên máy (`~/.ssh/id_ed25519`, ...).
   - Tự tìm file `.wpress` mới nhất trong `~/Downloads`.
   - Tự đoán `source_url` từ tên backup (nếu có thể).
   - Tự quét toàn bộ WordPress sites trên Hostinger qua SSH và điền danh sách domain.
4. Bấm `Kiểm tra (Doctor)` rồi `Clone thật`.

## 1) Cài đặt nhanh

1. Cài Python 3 (khuyến nghị 3.10+).
2. Clone repo này:

```bash
git clone https://github.com/Momonosmoke/clone_site.git
cd clone_site
```

3. Mở UI:

```bash
python3 tools/hostinger_clone_gui.py
```

Trên macOS có thể mở bằng double-click:

`tools/run_hostinger_clone_ui.command`

## 2) Bạn cần chuẩn bị trước

1. SSH Hostinger đã bật.
2. Mỗi domain đã được tạo thành website WordPress riêng trong Hostinger.
3. File backup `.wpress` có sẵn trên máy local.
4. Đã thêm SSH public key vào Hostinger (nếu dùng `identity_file`).
5. Biết đúng đường dẫn docroot theo domain (mặc định tool dùng `domains/{domain}/public_html`).

## 3) Ý nghĩa các ô trong UI

- `Config JSON`: file cấu hình để lưu/đọc thông tin.
- `Quick Setup (Tự Động)`:
  - `SSH command từ Hostinger`: dán nguyên dòng SSH trong hPanel.
  - `Parse SSH`: tự điền Host/Port/User từ SSH command.
  - `Auto Local`: tự tìm SSH key + file `.wpress` mới nhất + điền mặc định.
  - `Auto Discover Sites`: quét server, tự lấy danh sách WordPress domain/path.
  - `1-Click Auto Setup`: chạy cả 3 bước tự động ở trên.
- `SSH Hostinger`:
  - `Host`: IP hoặc hostname SSH.
  - `Port`: cổng SSH.
  - `User`: username SSH.
  - `SSH Key`: private key trên máy local (có thể để trống nếu nhập mật khẩu thủ công).
- `Nguồn Backup`:
  - `File .wpress`: file backup nguồn.
  - `Source URL`: domain gốc trong backup, dùng cho search-replace.
  - `AI1WM package URL`: URL plugin All-in-One WP Migration.
  - `Extension zip`: zip Unlimited Extension (để trống nếu muốn auto-build từ source code).
- `Mặc định`:
  - `Protocol`: `https` hoặc `http`.
  - `WP path template`: mẫu path thư mục web.
  - `WP-CLI command`: thường là `wp`.
  - `Shared remote dir`: thư mục tạm trên server để upload file dùng chung.
- `Chọn Domain`: chọn 1 hoặc nhiều domain để chạy.
- `Thao tác`:
  - `Kiểm tra (Doctor)`: kiểm tra thiếu gì trước khi clone.
  - `Test an toàn (Dry-run)`: in lệnh chạy thử, chưa ghi dữ liệu.
  - `Clone thật`: chạy restore thật.
  - `Dừng`: dừng tiến trình đang chạy.
  - `Xóa log`: xóa phần log trên UI.

## 4) Hướng dẫn chi tiết từng bước trong UI

### Bước 1: Mở UI

Chạy:

```bash
python3 tools/hostinger_clone_gui.py
```

Nếu mở thành công, bạn sẽ thấy 3 khu vực chính:
- `1) File Config`
- `2) Chọn Domain`
- `3) Kết quả / Log`

### Bước 2: Nạp file config

1. Nhấn `Browse` ở khu vực `Config JSON`.
2. Chọn file `tools/hostinger-clone.config.json`.
3. Nhấn `Load`.

Nếu chưa có config phù hợp, chỉnh các ô rồi nhấn `Save`.

### Bước 3 (Nhanh nhất): Chạy tự động với `Quick Setup`

1. Dán dòng SSH từ Hostinger vào ô `SSH command từ Hostinger`.
2. Nhấn `1-Click Auto Setup`.
3. Chờ log báo đã tìm thấy website WordPress.

Nếu cần chạy từng phần:
1. `Parse SSH`
2. `Auto Local`
3. `Auto Discover Sites`

### Bước 4 (Tuỳ chọn): Kiểm tra tay SSH

Trong khung `SSH Hostinger`:
1. Điền `Host`, `Port`, `User` theo hPanel.
2. Nếu dùng key: chọn `SSH Key` bằng nút `Browse`.
3. Nếu không dùng key: để trống `SSH Key` (SSH có thể hỏi password khi chạy bằng CLI; với UI nên ưu tiên key).

### Bước 5 (Tuỳ chọn): Kiểm tra tay nguồn backup

Trong khung `Nguồn Backup`:
1. Chọn đúng file `.wpress`.
2. Điền `Source URL` của site gốc trong backup.
3. Giữ `AI1WM package URL` mặc định `7.80` để tương thích extension trong repo.
4. `Extension zip`:
   - Để trống nếu dùng extension code trong repo.
   - Hoặc chọn file zip nếu bạn đã có sẵn.

### Bước 6: Kiểm tra phần `Mặc định`

1. `Protocol`: chọn `https` nếu site chạy SSL.
2. `WP path template`: để mặc định nếu Hostinger đang dùng dạng `domains/{domain}/public_html`.
3. `WP-CLI command`: giữ `wp` nếu không có cấu hình đặc biệt.
4. `Shared remote dir`: giữ `tmp/ai1wm-cloner` là đủ.

### Bước 7: Chọn domain cần clone

1. Trong ô `Chọn Domain`, bấm `Chọn tất cả` hoặc chọn từng domain.
2. Lần đầu luôn nên chọn 1 domain để test trước.

### Bước 8: Chạy `Kiểm tra (Doctor)` bắt buộc

1. Nhấn `Kiểm tra (Doctor)`.
2. Xem log:
   - `OK`: đạt.
   - `WARN`: cảnh báo, vẫn có thể chạy.
   - `MISS`: thiếu điều kiện, phải xử lý trước khi clone.

Chỉ chuyển bước tiếp khi không còn `MISS`.

### Bước 9: Chạy `Test an toàn (Dry-run)`

1. Chọn đúng domain test.
2. Nhấn `Test an toàn (Dry-run)`.
3. Kiểm tra log để xác nhận domain/path đúng.

`Dry-run` không restore dữ liệu thật.

### Bước 10: Chạy `Clone thật`

1. Nhấn `Clone thật`.
2. Hộp xác nhận sẽ hiện danh sách domain được chạy.
3. Bấm `Yes` để tiếp tục.
4. Theo dõi log đến khi UI báo `Hoàn tất`.

### Bước 11: Nhân bản hàng loạt

Sau khi 1 domain test thành công:
1. Chọn nhiều domain còn lại.
2. Chạy lại `Kiểm tra (Doctor)`.
3. Nhấn `Clone thật`.

## 5) Cách đọc log khi có lỗi

- Lỗi SSH:
  - Kiểm tra lại host/port/user.
  - Xác nhận key đúng và đã thêm public key vào Hostinger.
- Lỗi `Docroot không tồn tại`:
  - Domain chưa tạo website WordPress hoàn chỉnh hoặc `wp_path_template` sai.
- Lỗi `wp-config.php`:
  - Web chưa cài WordPress xong.
- Lỗi `WP-CLI command not found`:
  - Kiểm tra môi trường server, hoặc đổi `WP-CLI command`.
- Lỗi plugin AI1WM:
  - Dùng URL package tương thích (khuyến nghị bản `7.80` trong config mẫu).

## 6) Các lệnh CLI tương đương (khi cần)

Doctor:

```bash
python3 tools/hostinger_clone.py --config tools/hostinger-clone.config.json --doctor
```

Dry-run:

```bash
python3 tools/hostinger_clone.py --config tools/hostinger-clone.config.json --only your-domain.com --dry-run
```

Clone thật:

```bash
python3 tools/hostinger_clone.py --config tools/hostinger-clone.config.json --only your-domain.com --yes
```

## 7) An toàn dữ liệu

- `Clone thật` sẽ ghi đè dữ liệu site đích.
- Luôn chạy `Doctor` trước.
- Luôn test 1 site trước khi chạy hàng loạt.
