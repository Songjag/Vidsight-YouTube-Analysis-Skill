# Cài Vidsight 0.2 làm MCP server

Hướng dẫn này được soạn từ mã nguồn hiện tại vì repo không có bản
`HUONG-DAN-CAI-MCP.md` được nhắc trong kế hoạch. [docs/en.md](./en.md) là nguồn
chuẩn; bản tiếng Việt có thể cập nhật chậm hơn.

## 1. Cài môi trường

Cần Python 3.11+, uv và ffmpeg trong PATH. Cài ffmpeg bằng trình quản lý gói
của hệ điều hành, rồi kiểm tra:

```sh
python --version
uv --version
ffmpeg -version
git clone https://github.com/Songjag/Vidsight-YouTube-Analysis-Skill.git
cd Vidsight-YouTube-Analysis-Skill
uv sync --locked
cp .env.example .env
```

Chỉ sửa `.env` riêng trên máy. Không ghi key vào JSON cấu hình MCP hoặc gửi key
qua tool arguments. Ví dụ tối thiểu để kiểm tra kết nối mà chưa gọi AI:

```dotenv
LLM_PROVIDER=none
STT_PROVIDER=youtube_subtitles
MCP_MAX_CONCURRENT=1
VIDSIGHT_ANALYZE_TIMEOUT_SEC=900
```

Muốn phân tích bằng AI, thay bằng cấu hình provider đã xác minh, ví dụ:

```dotenv
LLM_PROVIDER=gemini
GEMINI_API_KEY=<key-riêng>
LLM_MODEL=<model-thực-có-quyền-truy-cập>
LLM_ALLOW_CLOUD=true
# Chỉ bật khi đã xác nhận model nhận ảnh.
LLM_SUPPORTS_IMAGES=true
```

Các backend khác, precedence biến cũ/mới và policy local-only được mô tả trong
[English guide](./en.md#configuration). Không có key/model mặc định giả định.

## 2. Kiểm tra trước khi kết nối

```sh
uv run --locked vidsight --version
uv run --locked vidsight --env-file .env doctor
uv run --locked vidsight --env-file .env serve
```

`doctor` mặc định chỉ kiểm tra offline, không xác nhận endpoint/model chạy được.
`serve` đợi JSON-RPC từ stdin; đây là hành vi bình thường. Dừng bằng Ctrl+C trước
khi để client khởi động server. Muốn thử một ảnh tổng hợp 1×1 lên model, dùng
`doctor --probe` tường minh; có thể phát sinh phí và không chứng nhận toàn bộ
khả năng vision.

## 3. Cấu hình MCP client

Dùng đường dẫn tuyệt đối đến executable trong `.venv` và `.env`. Client không
cần chạy từ thư mục repo. Trên Windows dùng `.venv/Scripts/vidsight.exe` và dấu
`/` hoặc `\\` trong chuỗi JSON.

Với client dùng `mcpServers` (ví dụ Claude Desktop), thêm entry này vào cấu hình
MCP của client rồi khởi động lại client:

```json
{
  "mcpServers": {
    "vidsight": {
      "command": "/absolute/path/Vidsight/.venv/bin/vidsight",
      "args": ["--env-file", "/absolute/path/Vidsight/.env", "serve"]
    }
  }
}
```

Với client dùng TOML `mcp_servers`:

```toml
[mcp_servers.vidsight]
command = "/absolute/path/Vidsight/.venv/bin/vidsight"
args = ["--env-file", "/absolute/path/Vidsight/.env", "serve"]
startup_timeout_sec = 30
tool_timeout_sec = 1200
```

Đặt timeout phía client lớn hơn ngân sách analyze và thời gian chờ hàng đợi.
`VIDSIGHT_ANALYZE_TIMEOUT_SEC=900` chỉ tính sau khi lấy được slot. Tăng
`MCP_MAX_CONCURRENT` tăng RAM/CPU và số request có phí đồng thời; mỗi job có thư
mục tạm và tiến trình riêng. Khi hủy, server chờ job hoàn tất hoặc hết ngân sách
để dọn tài nguyên rồi mới nhả slot. Khởi động lại server sau khi sửa `.env`.

## 4. Xác nhận công cụ và bằng chứng

Client phải liệt kê đúng ba công cụ:

| Tool | Tham số |
| --- | --- |
| `watch_video_overview` | `url` |
| `analyze_video_segment` | `url`, `start`, `end`, `question`, `require_vision=false` |
| `ask_video_question` | `url`, `question`, `require_vision=false` |

Dùng một URL YouTube công khai, tối đa một giờ/500 MB. Câu hỏi về hình ảnh cần
`require_vision=true`. Đối chiếu `source`, `warnings`, `frame_timestamps` và
`submitted_frame_timestamps`; `raw-timeline` chỉ là dữ liệu, chưa được AI phân
tích. Khung lấy mẫu không đồng nghĩa xem liên tục toàn bộ video.

## 5. Docker và xử lý lỗi

[Hướng dẫn Docker](./en.md#docker) có lệnh build, volume cache và JSON client.
Luôn dùng `-i`, bỏ `-t`. Container chạy user thường và không chứa key/model.

| Dấu hiệu | Cách kiểm tra |
| --- | --- |
| Không tìm thấy executable | Kiểm tra đường dẫn tuyệt đối và đã chạy `uv sync --locked` |
| Đã thấy tool nhưng gọi lỗi config | Chạy `doctor` với đúng `.env`; sửa biến được báo, không gửi giá trị key |
| `ProviderTimeoutError` | Thu hẹp đoạn hoặc điều chỉnh tổng timeout; tính cả queue ở client |
| Không có ảnh | Xác minh model/handler, capability và `submitted_frame_timestamps` |
| HTTP 400/401/403 | Kiểm tra model, quyền truy cập và loại lỗi đã lọc; server không tự đổi provider |
| JSON-RPC lỗi | stdout chỉ dành cho giao thức; xem stderr của client/server |

`LLM_ALLOW_CLOUD=false` chặn cả LLM/STT từ xa, nhưng tải YouTube vẫn cần mạng.
Cache mặc định ở `~/.cache/vidsight`; dùng `vidsight cache info` hoặc
`vidsight cache clear`. Xem [báo cáo kiểm chứng](./verification-0.2.md) để phân
biệt test offline, smoke thất bại và backend chưa được chạy thật.
