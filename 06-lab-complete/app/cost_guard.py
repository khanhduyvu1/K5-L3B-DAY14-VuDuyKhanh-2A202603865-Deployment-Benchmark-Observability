"""
Cost guard (tiêu chí 8).

  • Cộng dồn chi phí LLM (tính theo token) vào Redis, theo ngày và theo tháng (UTC).
  • Tổng chi phí đã tiêu (+ chi phí ước tính của request sắp gọi) vượt
    DAILY_BUDGET_USD hoặc MONTHLY_BUDGET_USD → HTTP 402.
  • Key tự hết hạn (ngày: 2 ngày, tháng: 32 ngày) nên budget tự reset, không cần cron.
"""
from datetime import datetime, timezone

from fastapi import HTTPException

from app.config import settings
from app.redis_client import r

# Giá USD / 1K tokens (tham khảo gpt-4o-mini)
PRICE_INPUT_PER_1K = 0.00015
PRICE_OUTPUT_PER_1K = 0.0006

_DAY_TTL = 2 * 24 * 3600
_MONTH_TTL = 32 * 24 * 3600


def estimate_tokens(text: str) -> int:
    """Ước lượng ~4 ký tự / token (mock — LLM thật trả usage chính xác)."""
    return max(1, len(text) // 4)


def calculate_cost(input_tokens: int, output_tokens: int) -> float:
    return (input_tokens / 1000) * PRICE_INPUT_PER_1K + (output_tokens / 1000) * PRICE_OUTPUT_PER_1K


def _keys(now: datetime | None = None) -> tuple[str, str]:
    now = now or datetime.now(timezone.utc)
    return f"cost:daily:{now:%Y-%m-%d}", f"cost:monthly:{now:%Y-%m}"


def current_spend() -> tuple[float, float]:
    """(chi phí hôm nay, chi phí tháng này) tính bằng USD."""
    daily, monthly = r.mget(*_keys())
    return float(daily or 0.0), float(monthly or 0.0)


def check_budget(estimated_cost: float = 0.0) -> None:
    """Gọi TRƯỚC khi gọi LLM. Hết budget → raise HTTPException(status_code=402)."""
    daily, monthly = current_spend()
    over_daily = daily + estimated_cost > settings.daily_budget_usd
    over_monthly = monthly + estimated_cost > settings.monthly_budget_usd
    if over_daily or over_monthly:
        raise HTTPException(
            status_code=402,
            detail={
                "error": "budget_exceeded",
                "period": "daily" if over_daily else "monthly",
                "spent_today_usd": round(daily, 6),
                "daily_budget_usd": settings.daily_budget_usd,
                "spent_this_month_usd": round(monthly, 6),
                "monthly_budget_usd": settings.monthly_budget_usd,
            },
        )


def record_cost(input_tokens: int, output_tokens: int) -> float:
    """Gọi SAU khi gọi LLM. Cộng chi phí của request vào tổng, trả về chi phí request."""
    cost = calculate_cost(input_tokens, output_tokens)
    daily_key, monthly_key = _keys()
    pipe = r.pipeline(transaction=True)
    pipe.incrbyfloat(daily_key, cost)
    pipe.expire(daily_key, _DAY_TTL)
    pipe.incrbyfloat(monthly_key, cost)
    pipe.expire(monthly_key, _MONTH_TTL)
    pipe.execute()
    return cost
