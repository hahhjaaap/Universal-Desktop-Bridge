# Hướng dẫn cài đặt và kết nối UDB

> Mã nguồn hiện là 0.17.0; bản Windows đã phát hành tại thời điểm rà soát
> là v0.16.0. Xem [trạng thái phiên bản](current-version.md). Các tính năng
> Orbit Desktop chỉ có trên bản cài chứa mã nguồn tương ứng.

## 1. Cài trên Windows x64

Tải đúng bản đã phát hành từ [GitHub Releases](https://github.com/hahhjaaap/Universal-Desktop-Bridge/releases).
Kiểm tra checksum, nguồn gốc build và script cài đặt theo
[hướng dẫn xác minh](release.md) trước khi chạy. Bản EXE hiện chưa có
chữ ký Authenticode của nhà phát hành. Không tắt bảo mật Windows để cài.

Bản managed không cần cài Python, Node.js hoặc Git. Cài bằng tài khoản
Windows của bạn, không cần quyền quản trị. Có thể dùng bản ZIP portable
đã xác minh thay thế. Mở UDB từ Start hoặc mở EXE.

## 2. Kết nối lần đầu

1. Chọn **Connect** (Kết nối) trên UDB hoặc chạy `udb setup`.
2. Đăng nhập trang Cloudflare Access; đối chiếu mã nhận diện/fingerprint
   với máy đang cài UDB rồi phê duyệt đúng thiết bị.
3. UDB lưu credential riêng vào Windows Credential Manager và mở Cloud Agent.
4. Chọn **Copy MCP address** rồi **Open ChatGPT**. Nếu chưa có kết nối UDB,
   thêm custom MCP server trong ChatGPT và xác nhận OAuth trực tiếp.
5. Trong ChatGPT, gọi `bridge_status`. Nếu đã dùng Account Fleet, gọi
   `list_devices` trước, chọn đúng `device_id`.
6. Khi cần điều khiển máy, cấp quyền Windows riêng ngay trên UDB. Quyền
   nền/trình duyệt và quyền sửa source cũng được kiểm soát riêng.

Quy trình trên cần Cloudflare relay đã được quản trị viên cấu hình và cấp
phép enrollment. Hiện chưa xác nhận dịch vụ đăng ký công cộng hoặc App
Directory. Không tự nhập admin key, sao chép token từ máy khác, tắt Access
hoặc dùng URL không do thiết lập UDB xác minh.

## 3. Lần mở máy tiếp theo

Trên ứng viên 0.17, hồ sơ cài mới mặc định mở GUI đầy đủ khi đăng nhập
Windows, có tùy chọn tắt trong wizard/Cài đặt. Hồ sơ cũ giữ lựa chọn đã lưu.
Bật tự kết nối nếu muốn tái sử dụng pairing. Không cần ghép lại khi credential
và OAuth còn hợp lệ. Quyền điều khiển Windows có thời hạn riêng.

## 4. Dùng nhiều máy

Khi Account Fleet đã được triển khai và mỗi máy được liên kết đúng tài khoản,
dùng chung URL `/v1/account/mcp` trong một kết nối ChatGPT. Mỗi lệnh phải
chỉ định thiết bị. Nếu chưa bật Fleet, dùng URL riêng từng máy. Kiểm tra URL
do wizard hoặc `udb mcp-config` cung cấp; không tự đổi đường dẫn.

## 5. Lệnh cần nhớ

| Lệnh | Công dụng |
| --- | --- |
| `udb gui` | Mở ứng dụng |
| `udb setup` | Thiết lập/khôi phục |
| `udb start` / `udb stop` | Bật/tắt phiên nền |
| `udb version --json` | Kiểm tra bản đang chạy |
| `udb status --json` | Xem trạng thái cục bộ |
| `udb doctor --cloud --json` | Chẩn đoán kết nối |
| `udb live` / `udb live --gui` | Xem hoạt động |
| `udb update --check` | Kiểm tra bản phát hành mới |
| `udb help vi` | Trợ giúp tiếng Việt |

Cập nhật hoặc rollback từ terminal có chủ máy trực tiếp, bên ngoài tác vụ
UDB đang chạy. Kiểm tra bản phát hành và sao lưu dữ liệu trước.
`udb update` và `udb rollback` có xác nhận tương tác; đừng dùng --yes
chỉ để bỏ qua kiểm tra.

Nếu lỗi, xem [chẩn đoán](remote-device-troubleshooting.md) và
[checklist ghép nối](pairing-checklist-vi.md). Đừng gửi credential, log riêng
tư hoặc dữ liệu kế toán lên GitHub. Lỗi timeout không có nghĩa thao tác
chưa xảy ra; kiểm tra kết quả trước khi thử lại.
