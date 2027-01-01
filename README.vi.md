# Smart TV Sources

Thêm kênh truyền hình và app vào danh sách nguồn (source) của TV trong Home Assistant. Chọn VTV1 hay YouTube ngay trong ô TV, kể cả trên app Nhà của iPhone.

[English](README.md)

> **Về dự án này:** Mình là dân tay ngang, không biết code. Mình chỉ nêu ý tưởng từ nhu cầu ở nhà, còn toàn bộ code do [Claude](https://claude.ai) (AI của Anthropic) viết. Bạn dùng thì lưu ý điều này giúp mình. Rất mong được mọi người báo lỗi, góp ý và sửa code.

> **Bản thử nghiệm:** đã qua test tự động, chưa chạy lâu dài với TV thật.

## Tính năng

- Tạo một TV ảo; bật/tắt, âm lượng và phát/dừng chuyển thẳng tới TV thật
- Gắn **kênh** bằng số kênh, tên phím, hoặc chọn từ danh sách TV tìm thấy
- Gắn **app** bằng mã app hoặc chọn từ danh sách TV tìm thấy
- TV đang tắt vẫn chọn được: tự bật TV, chờ, rồi mới mở kênh
- Chọn kênh khác hoặc tắt TV giữa chừng thì bỏ lượt đang chạy
- Giữ được các đầu vào HDMI sẵn có
- Dùng được với **TV thường, không thông minh** nhờ ổ cắm đo điện và Broadlink
- App Nhà của iPhone hiện nguồn đúng thứ tự bạn khai báo

Danh sách tự tìm hoạt động với TV Sony (tích hợp Sony Bravia TV). TV khác vẫn dùng được bằng cách gõ tay, nếu tích hợp của TV hỗ trợ mở app bằng `play_media`.

## Hình ảnh

<table>
<tr><th>Bước 1: chọn TV</th><th>Bước 2: kênh và app</th></tr>
<tr>
<td valign="top"><img src="https://raw.githubusercontent.com/haigaru/ha-smart-tv-sources/main/images/setup-1-tv.png" alt="Bước 1: chọn TV" width="320"></td>
<td valign="top"><img src="https://raw.githubusercontent.com/haigaru/ha-smart-tv-sources/main/images/setup-2-sources.png" alt="Bước 2: kênh và app" width="320"></td>
</tr>
</table>

## Yêu cầu

Home Assistant 2026.10 trở lên, và TV đã có sẵn thực thể `media_player`. Kênh bấm bằng phím số cần thêm thực thể `remote`.

## Cài đặt

**HACS:** ⋮ → Custom repositories → thêm `https://github.com/haigaru/ha-smart-tv-sources`, loại **Integration** → tải về → khởi động lại Home Assistant.

**Thủ công:** chép `custom_components/smart_tv_sources` vào thư mục `custom_components` của Home Assistant rồi khởi động lại.

Bật TV, rồi vào **Cài đặt → Thiết bị & dịch vụ → Thêm tích hợp → Smart TV Sources**.

## Cách ghi danh sách

Mỗi dòng một mục, `Tên = giá trị`:

```
VTV1 = 1
VTV12 = 12
```

Số kênh là số trong app xem truyền hình. Mặc định component mở **TiviMate** trên TV Sony rồi bấm số; dùng app khác thì đổi mã ở mục **Nâng cao**.

App truyền hình đã mở qua TV ảo thì lần sau chỉ bấm số, không mở lại. TV không báo đang mở app nào, nên nếu bạn chuyển sang app khác bằng điều khiển thì chọn lại app truyền hình trong danh sách một lần.

## TV thường (không thông minh)

Dành cho TV bật/tắt bằng điều khiển hồng ngoại, có cắm Android box và không có HDMI-CEC. Cần một **ổ cắm đo điện** cho TV và một cục **Broadlink** chiếu tới được TV.

1. Chỉ cắm riêng TV vào ổ đo điện. Component chỉ đọc số đo, không ngắt điện.
2. Chọn Android box ở ô TV thật, rồi mở mục **TV thường**.
3. Chọn cảm biến công suất và Broadlink, bật **Học mã nút nguồn** rồi bấm Gửi, sau đó bấm nút nguồn trên điều khiển TV.

TV và box sẽ bật/tắt theo nhau, dùng điều khiển nào cũng được. Mã chỉ được phát khi hai bên lệch nhau nên TV không bị ngược, và được phát lại một lần nếu công suất không đổi.

- Nên chọn ổ cắm báo thay đổi trong vài giây, và đặt thời gian chờ dài hơn mức đó.
- Bật TV để box bật theo chỉ được khi Home Assistant còn kết nối với box lúc ngủ. Có box rớt mạng khi ngủ; với loại này hãy bật **Chỉ tắt TV, để box chạy**: khi tắt bằng điều khiển TV hoặc từ Home Assistant, box chỉ tạm dừng.
- Xem TV hết bao nhiêu W lúc chờ (có TV gần 20 W) rồi đặt ngưỡng cao hơn hẳn mức đó.

## Dùng với HomeKit

Khai báo TV ảo thay cho TV thật, ở chế độ `accessory`. HomeKit nhận tối đa khoảng 90 nguồn. Đổi danh sách mà app Nhà không cập nhật thì xóa TV khỏi app Nhà rồi thêm lại.

## Giới hạn

Phần lớn TV không báo đang mở app hay kênh nào. Đổi kênh bằng điều khiển thì TV ảo vẫn hiện kênh chọn lần cuối.

Nếu TV có thêm thực thể Google Cast trong Home Assistant, bạn chọn nó ở phần cấu hình. Khi đó, app có hỗ trợ Cast như YouTube sẽ hiện đúng kể cả khi mở bằng điều khiển, và số kênh chỉ được bấm sau khi app cũ đã đóng. Cast không biết app truyền hình đang ở kênh nào.
