# Task 12 – Attachment API: upload screenshot vào Odoo CRM Deal

Addon `crm_deal_attachment_api` (Odoo 19) mở một endpoint REST. Ứng dụng ngoài gửi ảnh dạng base64, Odoo kiểm tra ảnh, resize/nén rồi tạo `ir.attachment` gắn vào CRM Deal (`crm.lead`), đồng thời ghi một note kèm ảnh vào chatter của Deal.

```
crm_deal_attachment_api/        addon
├── controllers/main.py          HTTP: xác thực, giới hạn body, parse JSON, map lỗi -> HTTP status
├── models/deal_attachment_service.py   nghiệp vụ: validate, tìm Deal, tạo attachment, post chatter
├── lib/image_utils.py           hàm thuần Python: base64, MIME sniffing, resize/nén, đặt tên file
├── data/ir_config_parameter.xml tham số cấu hình (giới hạn dung lượng, kích thước, chất lượng)
└── tests/                       29 test (unit + service + HTTP)
demo/
├── demo_client.py               client mô phỏng app ngoài (chỉ dùng thư viện chuẩn của Python)
├── setup_demo.py                tạo Deal demo + API key (chạy bằng odoo shell)
├── curl_examples.sh             gọi API bằng curl
└── payloads/*.json              payload mẫu: 3 hợp lệ, 5 lỗi
docker-compose.yml               Odoo 19 + PostgreSQL 16 để chạy local
```

## API

`POST /api/crm/deal/attachment`

| Header | Giá trị |
|---|---|
| `Authorization` | `Bearer <Odoo API key>` |
| `Content-Type` | `application/json` |

Body:

```json
{
  "image_base64": "iVBORw0KGgo...",
  "filename": "Lỗi đăng nhập.png",
  "mimetype": "image/png",
  "lead_id": 42
}
```

- `image_base64`: nhận base64 thường, data URI (`data:image/png;base64,...`), base64 URL-safe hoặc có xuống dòng.
- `lead_id`: số nguyên dương, hoặc chuỗi số như `"42"`.

Thành công trả về **201**:

```json
{
  "success": true,
  "data": {
    "attachment_id": 25, "lead_id": 42,
    "name": "DEAL-000042_20261222-072419_dashboard-4k.png",
    "mimetype": "image/png",
    "file_size": 22246, "original_size": 35365,
    "width": 1920, "height": 1080, "original_width": 3840, "original_height": 2160,
    "resized": true, "compressed": true,
    "url": "/web/content/25?download=true"
  }
}
```

Khi lỗi, body luôn có dạng `{"success": false, "error": {"code": "...", "message": "..."}}`:

| HTTP | code | Khi nào |
|---|---|---|
| 400 | `INVALID_JSON`, `INVALID_PAYLOAD` | Body không phải JSON object |
| 400 | `MISSING_FIELD` | Thiếu `image_base64` / `filename` / `mimetype` / `lead_id` |
| 400 | `INVALID_LEAD_ID` | `lead_id` không phải số nguyên dương |
| 400 | `INVALID_BASE64` | Có ký tự lạ, sai padding, hoặc rỗng |
| 400 | `INVALID_IMAGE` | Đúng định dạng nhưng file bị hỏng hoặc bị cắt cụt |
| 401 | `UNAUTHORIZED` | Thiếu API key hoặc key sai/hết hạn |
| 403 | `ACCESS_DENIED` | User của API key không có quyền ghi vào Deal |
| 404 | `DEAL_NOT_FOUND` | Deal không tồn tại |
| 413 | `FILE_TOO_LARGE`, `IMAGE_TOO_LARGE` | Vượt giới hạn dung lượng hoặc số pixel |
| 415 | `UNSUPPORTED_MIMETYPE`, `MIMETYPE_MISMATCH`, `INVALID_CONTENT_TYPE` | MIME không được phép, MIME khai báo khác nội dung thật, hoặc request không phải JSON |
| 500 | `INTERNAL_ERROR` | Lỗi không lường trước (rollback, có log trên server) |

## Các bước kiểm tra (theo thứ tự)

Các kiểm tra rẻ chạy trước, kiểm tra tốn tài nguyên chạy sau:

1. **API key.** Key lấy từ *Preferences → Account Security → New API Key*. Request chạy với quyền của user sở hữu key, nên record rules của CRM vẫn được áp dụng.
2. **Kích thước body.** `Content-Length` được kiểm tra trước khi đọc body, chặn payload quá lớn sớm.
3. **Field bắt buộc** và **`lead_id`**.
4. **MIME whitelist**: `image/png`, `image/jpeg`, và `image/webp` nếu Pillow trên server hỗ trợ. Nhận các alias như `image/jpg`.
5. **Base64.** Dung lượng được ước tính *trước khi decode*, sau đó decode ở chế độ strict.
6. **Dung lượng sau decode** ≤ `max_size_mb`.
7. **Magic bytes.** Nội dung thật phải khớp với `mimetype` khai báo (và với MIME trong data URI nếu có), nên không thể gửi file `.exe` đội lốt `.png`.
8. **Pillow `verify()`.** Phát hiện ảnh hỏng, và chặn ảnh vượt `max_pixels` (decompression bomb).
9. **Deal tồn tại** và user có quyền `write` trên Deal.

## Resize / nén

- Xoay ảnh theo EXIF, rồi thu nhỏ cạnh dài nhất về `max_dimension` (mặc định 1920px), giữ nguyên tỉ lệ (LANCZOS).
- **Giữ nguyên định dạng gốc.** Screenshot chủ yếu là chữ, đổi PNG sang JPEG sẽ làm nhoè chữ. PNG được nén với `optimize`; JPEG/WEBP dùng `quality` (mặc định 85).
- Nếu nén lại mà file không nhỏ hơn và không cần resize thì giữ nguyên bytes gốc.
- Kết quả demo: PNG 4K 3840×2160 (35 KB) → 1920×1080 (22 KB).

## Quy chuẩn tên file

```
DEAL-<lead_id 6 chữ số>_<YYYYMMDD-HHMMSS UTC>_<slug từ filename gốc>.<ext>
"Lỗi đăng nhập.png"  →  DEAL-000001_20261222-072419_loi-dang-nhap.png
```

- Slug được bỏ dấu tiếng Việt (kể cả `đ`), chỉ giữ `a-z0-9-`, tối đa 50 ký tự. Nếu slug rỗng thì dùng `screenshot`.
- **Phần đuôi file lấy theo nội dung đã kiểm tra**, không lấy từ client. Đường dẫn như `../../` bị loại bỏ.
- Filename gốc được lưu lại trong `description` của attachment.

## Cấu hình

Vào *Settings → Technical → System Parameters*:

| Key | Mặc định | Ý nghĩa |
|---|---|---|
| `crm_deal_attachment_api.max_size_mb` | 5 | Dung lượng tối đa sau decode |
| `crm_deal_attachment_api.max_dimension` | 1920 | Cạnh dài tối đa sau resize (0 = không resize) |
| `crm_deal_attachment_api.quality` | 85 | Chất lượng JPEG/WEBP (1–95) |
| `crm_deal_attachment_api.max_pixels` | 40000000 | Số pixel tối đa (chặn decompression bomb) |

## Chạy local + demo

```bash
docker compose up -d db
docker compose run --rm odoo odoo -d crm_demo -i crm_deal_attachment_api --stop-after-init --without-demo=all
docker compose run --rm -T odoo odoo shell -d crm_demo --no-http < demo/setup_demo.py   # in ra lead_id + api_key
docker compose up -d odoo                                                               # http://localhost:8069  (admin / admin)

python3 demo/demo_client.py --url http://localhost:8069 --key <API_KEY> --lead-id <LEAD_ID>
python3 demo/demo_client.py ... --image ~/Desktop/screenshot.png      # upload một ảnh thật
API_KEY=<API_KEY> demo/curl_examples.sh demo/payloads/valid_png.json
```

Kết quả `demo_client.py`: 9/9 kịch bản trả về đúng HTTP status mong đợi. Mở Deal *[DEMO] Deal nhận screenshot từ app ngoài* sẽ thấy ảnh trong chatter.

## Chạy test

```bash
docker compose run --rm odoo odoo -d crm_test -i crm_deal_attachment_api \
  --test-tags /crm_deal_attachment_api --stop-after-init --log-level=test
# → crm_deal_attachment_api: 29 tests ... 0 failed, 0 error(s)
```

## Lưu ý triển khai

- **Phiên bản Odoo.** Addon viết và test trên Odoo 19. Khi chạy trên Odoo 17 cần đổi `lead.check_access("write")` thành `check_access_rights` + `check_access_rule`, và bỏ tham số `readonly=False` của route.
- **WEBP.** Odoo cố định danh sách plugin Pillow, nên addon tự đăng ký plugin WEBP. Nếu Pillow trên server không có libwebp thì `image/webp` sẽ bị trả về 415.
- **API key.** Nên tạo một user riêng cho tích hợp (chỉ có quyền Sales), và đặt hạn cho key (Odoo 19 bắt buộc có ngày hết hạn).
- **Reverse proxy.** Nếu đặt sau nginx, cần đặt `client_max_body_size` ≥ khoảng 7 MB (tương ứng 5 MB × 4/3 do base64, cộng thêm phần JSON).
