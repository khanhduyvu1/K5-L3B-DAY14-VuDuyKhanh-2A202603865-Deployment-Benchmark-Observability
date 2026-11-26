"""
API Key authentication (tiêu chí 6).

  • Client gửi header  X-API-Key: <key>
  • Key phải trùng biến môi trường AGENT_API_KEY
  • Thiếu hoặc sai key → HTTP 401 (không phải 403 hay 422)

auto_error=False: khi thiếu header, FastAPI không tự trả 403/422 mà để hàm này trả 401.
"""
import hashlib
import secrets

from fastapi import HTTPException, Security
from fastapi.security.api_key import APIKeyHeader

from app.config import settings

api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)

_UNAUTHORIZED = HTTPException(
    status_code=401,
    detail="Missing or invalid API key. Send header: X-API-Key: <your-key>",
    headers={"WWW-Authenticate": "ApiKey"},
)


def verify_api_key(api_key: str | None = Security(api_key_header)) -> str:
    """Dependency cho FastAPI — dùng trong /ask: Depends(verify_api_key). Trả về key hợp lệ."""
    expected = settings.agent_api_key
    # Server chưa cấu hình key → từ chối tất cả (fail closed), không bao giờ "mở cửa" mặc định.
    if not expected or not api_key:
        raise _UNAUTHORIZED
    # So sánh thời gian hằng số để không lộ key qua timing attack.
    if not secrets.compare_digest(api_key.encode(), expected.encode()):
        raise _UNAUTHORIZED
    return api_key


def key_fingerprint(api_key: str) -> str:
    """Định danh ngắn của API key để làm Redis key / ghi log — không lưu key thật."""
    return hashlib.sha256(api_key.encode()).hexdigest()[:16]
