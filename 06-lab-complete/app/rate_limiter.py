"""
Rate limiting (tiêu chí 7) — sliding window 60 giây bằng Redis sorted set.

  • Mỗi API key tối đa RATE_LIMIT_PER_MINUTE request trong 60 giây gần nhất.
  • Vượt giới hạn → HTTP 429 kèm header Retry-After.
  • State nằm trong Redis → mọi worker / instance dùng chung, restart agent vẫn còn.

Thuật toán (một transaction MULTI/EXEC nên không bị race giữa 2 worker):
    ZREMRANGEBYSCORE  xoá request cũ hơn 60 giây
    ZADD              ghi request hiện tại (member duy nhất)
    ZCARD             đếm số request trong cửa sổ
    EXPIRE            key tự hết hạn khi client ngừng gọi
Nếu đếm > giới hạn: xoá lại member vừa ghi (request bị từ chối không chiếm quota) rồi trả 429.
"""
import math
import time
import uuid

from fastapi import HTTPException

from app.config import settings
from app.redis_client import r

WINDOW_SECONDS = 60


def check_rate_limit(key: str) -> int:
    """
    key: định danh client (fingerprint của API key).
    Trả về số request còn lại trong cửa sổ; vượt giới hạn → raise HTTPException(429).
    """
    limit = settings.rate_limit_per_minute
    redis_key = f"ratelimit:{key}"
    now = time.time()
    member = f"{now:.6f}-{uuid.uuid4().hex[:8]}"

    pipe = r.pipeline(transaction=True)
    pipe.zremrangebyscore(redis_key, 0, now - WINDOW_SECONDS)
    pipe.zadd(redis_key, {member: now})
    pipe.zcard(redis_key)
    pipe.expire(redis_key, WINDOW_SECONDS + 1)
    _, _, count, _ = pipe.execute()

    if count > limit:
        r.zrem(redis_key, member)
        oldest = r.zrange(redis_key, 0, 0, withscores=True)
        oldest_ts = oldest[0][1] if oldest else now
        retry_after = max(1, math.ceil(oldest_ts + WINDOW_SECONDS - now))
        raise HTTPException(
            status_code=429,
            detail={
                "error": "rate_limit_exceeded",
                "limit": limit,
                "window_seconds": WINDOW_SECONDS,
                "retry_after_seconds": retry_after,
            },
            headers={
                "Retry-After": str(retry_after),
                "X-RateLimit-Limit": str(limit),
                "X-RateLimit-Remaining": "0",
            },
        )
    return limit - count
