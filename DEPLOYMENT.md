# Deployment Information

> Agent được deploy là **agent Part 6** trong `06-lab-complete/` (CP6), build từ `06-lab-complete/Dockerfile`.

## Public URL

https://day14-agent-kaw8.onrender.com

## Platform

Render (Blueprint `06-lab-complete/render.yaml`: web service `day14-agent` chạy Docker, gói Free, region Singapore + Key Value `day14-agent-redis`)

## Test Commands

Đặt biến (không dán key vào file này):

```bash
export BASE="https://day14-agent-kaw8.onrender.com"
export AGENT_API_KEY="<key đã đặt trên platform>"
```

### 4 lệnh tự kiểm (CP6) — chỉ in mã HTTP, chụp ảnh không lộ key

```bash
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/health"     # 200
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/ready"      # 200
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" -H 'Content-Type: application/json' -d '{"question":"Hello"}'   # 401
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" -H 'Content-Type: application/json' -H "X-API-Key: $AGENT_API_KEY" -d '{"question":"Hello"}'   # 200
```

Kết quả:

```text
200
200
401
200
```

### Health check

```bash
curl "$BASE/health"
# {"status":"ok","environment":"production"}
```

### API test (có API key)

```bash
curl -X POST "$BASE/ask" \
  -H "X-API-Key: $AGENT_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{"user_id": "test", "question": "Hello"}'
# {"question":"Hello","answer":"...","usage":{...}}
```

## Environment Variables Set

Đặt trên dashboard/CLI của platform, **không** ghi trong code hay trong file config:

| Biến | Giá trị | Ghi chú |
|---|---|---|
| `AGENT_API_KEY` | secret ngẫu nhiên (`python -c "import secrets; print(secrets.token_urlsafe(32))"`) | Render: `generateValue: true` tự sinh |
| `REDIS_URL` | Railway: `${{Redis.REDIS_URL}}` · Render: `fromService` → `connectionString` | Trỏ tới Redis tạo trên cùng platform |
| `ENVIRONMENT` | `production` | |
| `RATE_LIMIT_PER_MINUTE` | `10` | |
| `DAILY_BUDGET_USD` | `1.0` | |
| `MONTHLY_BUDGET_USD` | `10.0` | |
| `PORT` | do platform tự cấp | CMD đọc `${PORT:-8000}` |

## Screenshots

- [Deployment dashboard](screenshots/dashboard.png)
- [Service running](screenshots/running.png)
- [Test results](screenshots/test.png)

---

## Cách deploy

### Railway (`06-lab-complete/railway.toml`)

```bash
npm i -g @railway/cli
railway login
cd 06-lab-complete
railway init                       # tạo project mới
railway up                         # build Dockerfile theo railway.toml, tạo service agent
railway add --database redis       # thêm Redis vào project
# Dashboard → service agent → Variables (hoặc railway variables --set "KEY=value"):
#   AGENT_API_KEY=<secret>   REDIS_URL=${{Redis.REDIS_URL}}   ENVIRONMENT=production
#   RATE_LIMIT_PER_MINUTE=10 DAILY_BUDGET_USD=1.0 MONTHLY_BUDGET_USD=10.0
railway up                         # deploy lại để nhận biến
railway domain                     # tạo public URL
```

Railway chạy health check `/health` (`healthcheckPath`) trước khi chuyển traffic sang bản mới. Kiểm tra `/ready` trả 200 (Redis đã nối) trước khi chụp ảnh.

### Render (`06-lab-complete/render.yaml`)

Push repo lên GitHub → Render Dashboard → **New → Blueprint** → chọn repo → **Blueprint Path** = `06-lab-complete/render.yaml` → Apply. Render tạo web service `day14-agent` (Docker) và Key Value `day14-agent-redis`, tự sinh `AGENT_API_KEY` (xem giá trị ở tab Environment của service).
