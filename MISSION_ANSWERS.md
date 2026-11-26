# Day 14 Lab — Mission Answers

> **Môi trường chạy:** MacBook Apple M2, 16 GB RAM, macOS · Docker Desktop 29.9.3 (VM 8 CPU / 7.7 GB) · Docker Compose v5.7.0 · Python 3.11.15 (venv tạo bằng `uv`, vì Python mặc định của máy là 3.14 không có wheel cho `pydantic==2.9.0`) · Ngày chạy: 2026-11-26.
>
> Mọi output dưới đây được copy từ lệnh đã chạy thật trên máy này (token/key đã che).
>
> **Sự cố môi trường:** Docker Hub trả `429 Too Many Requests` khi pull ẩn danh (`failed to resolve source metadata for docker.io/library/python:3.11-slim ... 429`). Cách xử lý: pull cùng image từ mirror chính thức của Google (`mirror.gcr.io/library/python:3.11-slim`, ...) rồi `docker tag` về đúng tên gốc. Không sửa dòng `FROM` nào, nên Dockerfile vẫn build được ở mọi nơi khác.

---

## Part 1: Localhost vs Production

### Exercise 1.1: Anti-patterns trong `01-localhost-vs-production/develop/app.py`

| # | Anti-pattern | Dòng | Vì sao nguy hiểm |
|---|---|---|---|
| 1 | Hardcode secret: `OPENAI_API_KEY = "sk-hardcoded-fake-key-never-do-this"` và `DATABASE_URL = "postgresql://admin:password123@..."` | 17–18 | Push lên GitHub là lộ key/mật khẩu (bot quét repo public trong vài phút). Muốn đổi key phải sửa code và deploy lại. Xoá file sau đó cũng không đủ vì key vẫn nằm trong lịch sử git. |
| 2 | Ghi secret ra log: `print(f"[DEBUG] Using key: {OPENAI_API_KEY}")` | 34 | Thấy tận mắt trong log server: `[DEBUG] Using key: sk-hardcoded-fake-key-never-do-this`. Ai đọc được log (log aggregator, người support) là có key. |
| 3 | `print()` thay cho logging, in nguyên câu hỏi và câu trả lời | 33, 38, 48 | Không có level, không có timestamp, không parse được bằng máy; còn lộ nội dung người dùng (PII) ra log. |
| 4 | Không có health check | — | `GET /health` trả **404** (đã thử). Platform không biết agent treo để restart, load balancer không biết khi nào route traffic. |
| 5 | `host="localhost"` | 51 | Trong container, `localhost` là chính container. Bind vào loopback thì từ ngoài không gọi vào được. Phải dùng `0.0.0.0`. |
| 6 | Port cố định `port=8000` | 52 | Railway/Render/Cloud Run cấp port qua biến `PORT`. Port cứng thì health check của platform fail. |
| 7 | `reload=True`, `DEBUG = True` cứng | 21, 53 | Reload là tính năng dev: sinh thêm reloader process, theo dõi file system, tốn CPU, có thể restart giữa chừng. Debug bật trong production làm lộ thông tin lỗi. |
| 8 | Config hardcode (`MAX_TOKENS = 500`, `DEBUG`) | 21–22 | Muốn đổi giữa dev/staging/prod phải sửa code → vi phạm 12-Factor (config phải nằm trong môi trường). |
| 9 | Không xử lý shutdown / lifecycle | — | Không có lifespan, không có readiness. Khi platform gửi SIGTERM lúc deploy, không có cơ chế ngừng nhận traffic mới. |
| 10 | `question` nhận qua query string, không giới hạn độ dài | 31 | Câu hỏi nằm trong URL nên bị ghi vào access log của uvicorn/proxy (`POST /ask?question=Hello`), dễ chạm giới hạn độ dài URL, không có validation. |

### Exercise 1.2: Chạy bản develop

```text
$ curl -i -X POST "http://localhost:8000/ask?question=Hello"
HTTP/1.1 200 OK
server: uvicorn
content-type: application/json

{"answer":"Tôi là AI agent được deploy lên cloud. Câu hỏi của bạn đã được nhận."}

$ curl -s -o /dev/null -w "%{http_code}" http://localhost:8000/health
404

$ curl -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d '{"question":"Hello"}'
{"detail":[{"type":"missing","loc":["query","question"],"msg":"Field required","input":null}]} [422]
```

Log server (trích):

```text
INFO:     Uvicorn running on http://localhost:8000 (Press CTRL+C to quit)
INFO:     Started reloader process [66642] using WatchFiles
[DEBUG] Got question: Hello
[DEBUG] Using key: sk-hardcoded-fake-key-never-do-this
INFO:     127.0.0.1:59025 - "GET /health HTTP/1.1" 404 Not Found
```

**Quan sát:** Chạy được, nhưng chưa sẵn sàng cho production: không có `/health`, chỉ nghe trên `localhost`, in secret ra log, có reloader process.

### Exercise 1.3: So sánh với bản production

Chạy `ENVIRONMENT=staging PORT=8000 python app.py` trong `production/`:

```text
$ curl http://localhost:8000/health
{"status":"ok","uptime_seconds":0.4,"version":"1.0.0","environment":"staging","timestamp":"2026-11-26T08:01:45.215890+00:00"} [200]
$ curl http://localhost:8000/ready
{"ready":true} [200]
$ curl -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d '{"question":"Hello"}'
{"question":"Hello","answer":"Đây là câu trả lời từ AI agent (mock). ...","model":"gpt-4o-mini"} [200]
$ kill -TERM 66683
INFO:     Shutting down
INFO:     Waiting for application shutdown.
INFO:     Application shutdown complete.
```

| Feature | Develop | Production | Tại sao quan trọng? |
|---|---|---|---|
| Config | Hardcode trong code (dòng 17–22) | Đọc env qua `config.py` (`os.getenv("PORT")`, `os.getenv("AGENT_API_KEY")`...) | Cùng một image chạy ở dev/staging/prod, chỉ đổi biến môi trường. Đổi config không cần build lại. |
| Secrets | `"sk-hardcoded-..."` trong code, còn in ra log | `os.getenv("OPENAI_API_KEY", "")`, không log secret; thiếu `AGENT_API_KEY` khi `ENVIRONMENT=production` thì `validate()` raise lỗi (fail fast) | Secret không vào git, rotate được bằng cách đổi env. Fail fast tốt hơn chạy production không có auth. |
| Host / Port | `localhost:8000` cố định | `HOST=0.0.0.0`, `PORT` từ env (`config.py` dòng 17–18) | Container nhận được kết nối từ ngoài, platform cấp port nào cũng chạy. |
| Health check | Không có (404) | `GET /health` (liveness) + `GET /ready` (readiness, 503 khi chưa sẵn sàng) | Platform restart khi process treo; load balancer chỉ gửi traffic khi instance sẵn sàng. |
| Logging | `print()` | `logging` với format JSON | Log aggregator (Loki, Datadog...) parse, lọc, đếm được theo field. |
| Shutdown | Đột ngột | `lifespan` (startup/shutdown) + handler SIGTERM; uvicorn chờ request đang chạy xong | Deploy/scale down không cắt ngang request của người dùng. |
| Reload / Debug | `reload=True` luôn bật | `reload=settings.debug`, mặc định `DEBUG=false` | Production không chạy reloader và không bật chế độ debug. |
| CORS | Không cấu hình | `ALLOWED_ORIGINS` từ env | Chỉ frontend được phép mới gọi được từ trình duyệt. |

**Tự kiểm (CP1):** anti-pattern #1 (`develop/app.py:17` `OPENAI_API_KEY = "sk-..."`) được bản production sửa ở `production/config.py:27` `openai_api_key: str = field(default_factory=lambda: os.getenv("OPENAI_API_KEY", ""))`.

---

## Part 2: Docker

### Exercise 2.1: Dockerfile cơ bản (`02-docker/develop/Dockerfile`)

1. **Base image:** `python:3.11`, bản Debian đầy đủ (có gcc, header, công cụ build). Đo được image cuối là 1.67 GB.
2. **Working directory:** `/app` (`WORKDIR /app`). Các lệnh `COPY`, `RUN`, `CMD` sau đó đều chạy với thư mục này làm gốc.
3. **Vì sao `COPY requirements.txt` trước:** Docker cache từng layer theo nội dung. Copy `requirements.txt` rồi `pip install` trước khi copy code thì khi chỉ sửa `app.py`, layer cài dependencies vẫn dùng lại cache (`CACHED`), build lại chỉ mất vài giây. Nếu `COPY . .` trước thì sửa một dòng code cũng làm mất cache của `pip install`.
4. **CMD vs ENTRYPOINT:** `CMD` là lệnh/tham số **mặc định**, bị thay thế khi chạy `docker run image <lệnh khác>`. `ENTRYPOINT` là executable **cố định** của container; tham số của `docker run` được nối vào sau nó (chỉ đổi được bằng `--entrypoint`). Hay dùng kết hợp: `ENTRYPOINT ["uvicorn"]` + `CMD ["app:app", "--port", "8000"]`. Dù dùng cái nào cũng nên viết dạng exec (`["..."]`) để process là PID 1 và nhận được SIGTERM.

### Exercise 2.2: Build và chạy

```text
$ docker build -f 02-docker/develop/Dockerfile -t my-agent:develop .    # 54s
$ docker run -d -p 8000:8000 my-agent:develop
$ curl -X POST "http://localhost:8000/ask?question=What%20is%20Docker%3F"
{"answer":"Container là cách đóng gói app để chạy ở mọi nơi. Build once, run anywhere!"} [200]
$ curl http://localhost:8000/health
{"status":"ok","uptime_seconds":0.6,"container":true} [200]
$ docker exec k5-p2-develop sh -c "whoami; python --version; ls /app"
root
Python 3.11.18
__pycache__  app.py  requirements.txt  utils
```

Container develop chạy bằng **root**.

### Exercise 2.3: Multi-stage build (`02-docker/production/Dockerfile`)

- **Stage 1 (`builder`):** từ `python:3.11-slim`, `apt-get install gcc libpq-dev` (để build được package có phần C), rồi `pip install --user -r requirements.txt` vào `/root/.local`. Stage này không được deploy.
- **Stage 2 (`runtime`):** bắt đầu lại từ `python:3.11-slim` sạch, tạo user non-root `appuser`, chỉ `COPY --from=builder /root/.local` (layer 41.2 MB theo `docker history`) cùng `main.py` và `utils/mock_llm.py`. Có `HEALTHCHECK`, `USER appuser`, `CMD` dạng exec.
- **Vì sao nhỏ hơn:** (1) base `slim` không có compiler, header, docs như `python:3.11`; (2) gcc, apt cache, pip cache nằm ở stage builder và bị bỏ đi, image cuối chỉ có site-packages đã cài; (3) chỉ copy đúng file cần chạy.

```text
$ docker images my-agent
IMAGE               ID             DISK USAGE   CONTENT SIZE
my-agent:advanced   3ab6ed3ff294        265MB         57.5MB
my-agent:develop    c78aba2fa477       1.67GB          415MB

$ docker image inspect -f '{{.RepoTags}} {{.Size}}' my-agent:develop my-agent:advanced
[my-agent:develop] 1672165741
[my-agent:advanced] 265493250

$ docker exec k5-p2-adv whoami
appuser
```

- **Develop:** 1672 MB (1.67 GB)
- **Production (advanced):** 265 MB
- **Chênh lệch:** (1672 − 265) / 1672 = **giảm 84.1%** (tính theo content size đã nén: 415 → 57.5 MB, giảm 86.1%)
- Image của Part 6 (`06-lab-complete`, venv trong multi-stage): 297 MB theo đo của `check_production_ready.py`.

### Exercise 2.4: Docker Compose stack (`02-docker/production/docker-compose.yml`)

```text
                         host :80 / :443
                               │
                      ┌────────▼────────┐
  Client ──HTTP──────▶│  nginx:alpine   │  reverse proxy + LB, limit_req 10 r/s/IP,
                      │                 │  security headers, /health không rate limit
                      └────────┬────────┘
                               │ proxy_pass http://agent_backend  (agent:8000)
                      ┌────────▼────────┐
                      │  agent (FastAPI)│  build multi-stage (target runtime), healthcheck,
                      │  uvicorn x2     │  env: REDIS_URL, QDRANT_URL, env_file .env.local
                      └───┬─────────┬───┘
            redis:6379    │         │   qdrant:6333
                 ┌────────▼──┐   ┌──▼───────────┐
                 │ redis:7   │   │ qdrant v1.9  │
                 │ (session, │   │ (vector DB   │
                 │  rate lim)│   │  cho RAG)    │
                 └─────┬─────┘   └──────┬───────┘
                 volume redis_data   volume qdrant_data
        (tất cả trong network bridge "internal"; chỉ nginx publish port ra host)
```

- **Service được start:** `redis` và `qdrant` trước (có healthcheck), `agent` chỉ start khi cả hai `service_healthy` (`depends_on.condition`), cuối cùng `nginx`.
- **Giao tiếp:** cùng network bridge `internal`, gọi nhau bằng tên service qua Docker DNS (`agent:8000`, `redis:6379`, `qdrant:6333`). Agent không publish port, chỉ đi vào được qua Nginx.

```text
$ docker compose -p k5-day14-docker ps
SERVICE   IMAGE                   STATUS                    PORTS
agent     k5-day14-docker-agent   Up 8 seconds (healthy)    8000/tcp
nginx     nginx:alpine            Up 8 seconds              0.0.0.0:80->80/tcp, 0.0.0.0:443->443/tcp
qdrant    qdrant/qdrant:v1.9.0    Up 19 seconds (healthy)   6333-6334/tcp
redis     redis:7-alpine          Up 19 seconds (healthy)   6379/tcp

$ curl -i http://localhost/health
HTTP/1.1 200 OK
Server: nginx
X-Frame-Options: DENY
X-Content-Type-Options: nosniff
X-XSS-Protection: 1; mode=block

{"status":"ok","uptime_seconds":8.3,"version":"2.0.0","timestamp":"2026-11-26T08:04:29.077915"}

$ curl -i -X POST http://localhost/ask -H "Content-Type: application/json" -d '{"question":"Explain microservices"}'
HTTP/1.1 200 OK
Server: nginx
{"answer":"Agent đang hoạt động tốt! (mock response) Hỏi thêm câu hỏi đi nhé."}

```

**Ghi chú:** ngay sau `up`, request đầu qua Nginx trả **502** vì agent chưa xong startup (`health: starting`); chờ healthcheck chuyển `healthy` thì trả 200.

---

## Part 3: Cloud Deployment

> Theo CHECKPOINTS (CP6), lớp K5 deploy **chính agent Part 6** (`06-lab-complete/`) chứ không deploy app mẫu.

### Exercise 3.1 / 3.2: Deploy

- **Nền tảng chính:** _(điền: Railway hoặc Render)_
- **URL public:** _(điền URL sau khi deploy, ví dụ `https://<tên-service>.up.railway.app`)_
- **Kết quả 4 lệnh tự kiểm ở CP6:** xem [DEPLOYMENT.md](DEPLOYMENT.md), ảnh `screenshots/test.png`.
- Ảnh: [dashboard](screenshots/dashboard.png) · [running](screenshots/running.png) · [test](screenshots/test.png)

### So sánh `railway.toml` với `render.yaml` (của `06-lab-complete/`)

| | `railway.toml` | `render.yaml` |
|---|---|---|
| Định dạng | TOML, chỉ mô tả **một service** (build + deploy) | YAML Blueprint, mô tả **nhiều tài nguyên** (web service + Key Value/Redis) trong một file |
| Build | `builder = "DOCKERFILE"`, `dockerfilePath = "Dockerfile"` (tính từ thư mục chạy `railway up`) | `runtime: docker`, `dockerfilePath: ./06-lab-complete/Dockerfile`, `dockerContext: ./06-lab-complete` (tính từ gốc repo vì Blueprint đọc cả repo) |
| Health check | `healthcheckPath = "/health"`, `healthcheckTimeout = 60` | `healthCheckPath: /health` |
| Restart | `restartPolicyType = "ON_FAILURE"`, tối đa 3 lần | Render tự restart, không cấu hình trong file |
| Biến môi trường / secret | **Không** khai báo trong file. Đặt bằng `railway variables` hoặc dashboard; `REDIS_URL = ${{Redis.REDIS_URL}}` tham chiếu service Redis tạo riêng | Khai báo ngay trong file: giá trị thường (`ENVIRONMENT`, `RATE_LIMIT_PER_MINUTE`...), secret dùng `generateValue: true` (Render tự sinh `AGENT_API_KEY`), `REDIS_URL` lấy bằng `fromService.property: connectionString` |
| Redis | Thêm service Redis riêng trên dashboard (`+ New → Database → Redis`) | Khai báo `type: keyvalue` trong cùng Blueprint (`ipAllowList: []`, `maxmemoryPolicy: noeviction`) |
| Deploy | Đẩy code từ CLI (`railway up`) hoặc nối GitHub | GitOps: nối repo GitHub, `autoDeploy: true`, `buildFilter` chỉ build lại khi `06-lab-complete/**` đổi |
| Port | Railway cấp `PORT`, CMD trong Dockerfile đọc `${PORT:-8000}` | Giống Railway |

**Vì sao khác:** Railway coi file config là phần build/deploy của *một* service, còn hạ tầng và secret nằm trên dashboard/CLI. Render Blueprint là Infrastructure as Code cho *cả hệ thống*: file mô tả mọi tài nguyên và quan hệ giữa chúng, nên phải có cú pháp riêng cho secret (`generateValue`, `sync: false`) để không ghi giá trị thật vào git.

### Exercise 3.3: Pipeline CI/CD Cloud Run (`cloudbuild.yaml` + `service.yaml`)

1. **Trigger:** push lên `main` thì Cloud Build chạy `cloudbuild.yaml`. Step `test` dùng `python:3.11-slim` cài requirements và chạy `pytest tests/`; test fail thì pipeline dừng, không build.
2. **Build → Push:** step `build` (`waitFor: [test]`) build image với 2 tag `gcr.io/$PROJECT_ID/ai-agent:$COMMIT_SHA` và `:latest`, dùng `--cache-from :latest` để tái sử dụng layer; step `push` đẩy mọi tag lên Container Registry.
3. **Deploy:** step `deploy` chạy `gcloud run deploy ai-agent --image ...:$COMMIT_SHA` ở `asia-southeast1` (min 1 / max 10 instance, 512Mi, 1 CPU, timeout 60s). Secret lấy từ Secret Manager (`--set-secrets=OPENAI_API_KEY=openai-key:latest`), không nằm trong code.
4. **`service.yaml`** mô tả cùng service theo kiểu khai báo (Knative): `minScale: 1` để tránh cold start, `maxScale: 10`, `containerConcurrency: 80`, `livenessProbe` gọi `/health`, `startupProbe` gọi `/ready`, `AGENT_API_KEY`/`OPENAI_API_KEY` lấy bằng `secretKeyRef`. Áp dụng bằng `gcloud run services replace service.yaml`.
5. Deploy theo `$COMMIT_SHA` (không theo `latest`) nên mỗi revision gắn với đúng một commit, rollback bằng cách chuyển traffic về revision cũ.

---

## Part 4: API Security

### Exercise 4.1: API Key authentication (`04-api-gateway/develop/app.py`)

- **Key được check ở đâu:** dependency `verify_api_key()` đọc header `X-API-Key` qua `APIKeyHeader(name="X-API-Key", auto_error=False)` (dòng 36), được gắn vào endpoint bằng `_key: str = Depends(verify_api_key)` (dòng 70). Key đúng lấy từ `os.getenv("AGENT_API_KEY", ...)` (dòng 35).
- **Sai key thì sao:** thiếu header → **401** "Missing API key"; có header nhưng sai → **403** "Invalid API key" (dòng 46, 51). (Part 6 yêu cầu cả hai trường hợp đều 401, và bản Part 6 của mình làm đúng như vậy.)
- **Rotate key:** đổi biến môi trường `AGENT_API_KEY` trên platform rồi restart/redeploy, không cần sửa code. Muốn không bị gián đoạn thì cho phép 2 key cùng lúc trong thời gian chuyển (vd `AGENT_API_KEYS=old,new`), báo client đổi sang key mới, rồi gỡ key cũ.

Chạy `AGENT_API_KEY=secret-key-123 python app.py`:

```text
# Không có key
$ curl -i http://localhost:8000/ask -X POST -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 401 Unauthorized
{"detail":"Missing API key. Include header: X-API-Key: <your-key>"}

# Sai key
$ curl -i http://localhost:8000/ask -X POST -H "X-API-Key: wrong-key" -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 403 Forbidden
{"detail":"Invalid API key."}

# Có key đúng
$ curl -i http://localhost:8000/ask -X POST -H "X-API-Key: secret-key-123" -H "Content-Type: application/json" -d '{"question": "Hello"}'
HTTP/1.1 200 OK
{"question":"Hello","answer":"Đây là câu trả lời từ AI agent (mock). Trong production, đây sẽ là response từ OpenAI/Anthropic."}
```

### Exercise 4.2: JWT (`04-api-gateway/production/auth.py`)

**Luồng JWT:** `POST /auth/token` kiểm tra username/password → `create_token()` ký payload `{sub, role, iat, exp = now + 60 phút}` bằng HS256 với `JWT_SECRET` → client gửi `Authorization: Bearer <token>` → `verify_token()` gọi `jwt.decode()`: kiểm chữ ký và `exp`, rồi lấy `username`/`role` ra **mà không cần tra database**. Token hết hạn → 401, chữ ký sai → 403.

```text
$ curl -i -X POST http://localhost:8000/auth/token -H "Content-Type: application/json" -d '{"username":"student","password":"demo123"}'
HTTP/1.1 200 OK
x-content-type-options: nosniff
x-frame-options: DENY
{"access_token":"eyJhbGciOi***MASKED***","token_type":"bearer","expires_in_minutes":60,"hint":"Include in header: Authorization: Bearer eyJ***MASKED***"}

# Sai mật khẩu
{"detail":"Invalid credentials"} [401]

# Không có token
$ curl -i -X POST http://localhost:8000/ask -H "Content-Type: application/json" -d '{"question":"Explain JWT"}'
HTTP/1.1 401 Unauthorized
{"detail":"Authentication required. Include: Authorization: Bearer <token>"}

# Token giả
{"detail":"Invalid token."} [403]

# Có token
$ curl -i -X POST http://localhost:8000/ask -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" -d '{"question":"Explain JWT"}'
HTTP/1.1 200 OK
{"question":"Explain JWT","answer":"Tôi là AI agent được deploy lên cloud. ...","usage":{"requests_remaining":9,"budget_remaining_usd":1.9e-05}}
```

### Exercise 4.3: Rate limiting (`rate_limiter.py`)

- **Thuật toán:** sliding window (dạng *sliding log*). Mỗi user có một `deque` timestamp; mỗi request xoá timestamp cũ hơn 60 giây (`popleft`, dòng 40), đếm số còn lại, vượt giới hạn thì 429.
- **Giới hạn:** `student` (role user) **10 request/phút**; `teacher` (role admin) **100 request/phút** (dòng 86–87).
- **Bypass cho admin:** code không bỏ qua hẳn mà chọn limiter khác theo role: `limiter = rate_limiter_admin if role == "admin" else rate_limiter_user` (`app.py` dòng 141). Muốn admin không bị giới hạn thì bỏ qua `limiter.check()` khi `role == "admin"`. Nên giữ một hạn mức cao thay vì bỏ hẳn, để token admin bị lộ cũng không đốt hết tiền.
- **Hạn chế:** state nằm trong RAM của process, nên chạy 2 worker hoặc nhiều instance thì mỗi nơi đếm riêng (giới hạn thật thành N × 10), và restart là reset. Part 6 chuyển sang Redis sorted set.

Vòng lặp 20 request với token `student` (đã dùng 1 request ở 4.2):

```text
Request  1: 200  {"question":"Test 1","answer":"Tôi là AI agent được deploy lên cloud. ...
...
Request  9: 200  {"question":"Test 9","answer":"Agent đang hoạt động tốt! ...
Request 10: 429  {"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60,"retry_after_seconds":59}}
...
Request 20: 429  {"detail":{"error":"Rate limit exceeded","limit":10,"window_seconds":60,"retry_after_seconds":59}}

# Header của response 429
HTTP/1.1 429 Too Many Requests
x-ratelimit-limit: 10
x-ratelimit-remaining: 0
x-ratelimit-reset: 1795680363
retry-after: 59
```

Đúng 10 request thành công trong 60 giây (1 ở 4.2 + 9 ở đây), request thứ 11 bị chặn.

### Exercise 4.4: Cost guard

**Bản mẫu (`04-api-gateway/production/cost_guard.py`):** mỗi user một `UsageRecord` theo ngày (token in/out × giá gpt-4o-mini). Vượt `$1/ngày/user` → **402**, vượt `$10/ngày` toàn hệ thống → **503**. Cảnh báo khi dùng tới 80%. Toàn bộ nằm trong RAM.

```text
$ curl http://localhost:8000/me/usage -H "Authorization: Bearer $TOKEN"
{"user_id":"student","date":"2026-11-26","requests":10,"input_tokens":40,"output_tokens":304,"cost_usd":0.000188,"budget_usd":1.0,"budget_remaining_usd":0.999812,"budget_used_pct":0.0}
```

**Cách mình làm ở Part 6 (`06-lab-complete/app/cost_guard.py`), lưu trong Redis:**

- Key theo kỳ UTC: `cost:daily:YYYY-MM-DD` (TTL 2 ngày) và `cost:monthly:YYYY-MM` (TTL 32 ngày). Key tự hết hạn nên budget tự reset, không cần cron.
- `check_budget(estimated_cost)` **trước** khi gọi LLM: `MGET` 2 key, nếu `đã tiêu + chi phí ước tính của input` vượt `DAILY_BUDGET_USD` **hoặc** `MONTHLY_BUDGET_USD` → **402** kèm số đã tiêu và ngưỡng.
- `record_cost(input_tokens, output_tokens)` **sau** khi gọi LLM: tính `in/1000 × $0.00015 + out/1000 × $0.0006`, `INCRBYFLOAT` cả 2 key trong một transaction `MULTI/EXEC`, nên 2 worker hoặc nhiều instance cộng dồn đúng.
- Vì nằm trong Redis, budget dùng chung cho mọi worker/instance và vẫn còn sau khi restart.

**Vì sao cần cả rate limit lẫn cost guard:** rate limit bảo vệ **tốc độ** (một client không được spam, chống DoS, chia đều tài nguyên), cost guard bảo vệ **tổng tiền** theo ngày/tháng. Đi qua rate limit vẫn có thể đốt hết tiền: nhiều client hợp lệ, prompt rất dài, hoặc model đắt. Ngược lại, cost guard không chặn được một client spam làm nghẽn hệ thống trước khi chạm ngân sách.

---

## Part 5: Scaling & Reliability

### Exercise 5.1: Health checks (`05-scaling-reliability/develop/app.py`)

```text
$ curl http://localhost:8000/health
{"status":"ok","uptime_seconds":1.1,"version":"1.0.0","environment":"development","timestamp":"2026-11-26T08:05:38.638752+00:00","checks":{"memory":{"status":"ok","used_percent":82.1}}} [200]
$ curl http://localhost:8000/ready
{"ready":true,"in_flight_requests":1} [200]
```

- **Liveness (`/health`):** "process còn sống không?". Fail thì platform **restart** container, nên không được phụ thuộc vào Redis/DB: Redis chết mà restart agent cũng không chữa được, chỉ tạo vòng restart.
- **Readiness (`/ready`):** "instance có nhận traffic được không?". Fail (503) thì load balancer **ngừng gửi traffic** tới instance đó nhưng không restart. Dùng cho lúc đang khởi động, đang tắt, hoặc mất dependency (Redis).
- (`in_flight_requests: 1` là chính request `/ready` đang được đếm.)

### Exercise 5.2: Graceful shutdown

Gửi 2 request `/ask` (mock delay 3 giây) rồi `kill -TERM` sau 0.5 giây:

```text
# Graceful shutdown: server PID=67051
$ curl -X POST "http://localhost:8000/ask?question=hello" &   (x2)
$ sleep 0.5 && kill -SIGTERM $PID
$ curl http://localhost:8000/health   (request MỚI sau SIGTERM)
 [000]   curl exit=28 — không được phục vụ
Request 1: {"answer":"Tôi là AI agent được deploy lên cloud. ..."} [200] total=6.091838s
Request 2: {"answer":"Agent đang hoạt động tốt! ..."} [200] total=6.091606s
Process 67051 đã thoát sau 6.3s kể từ lúc gửi request
```

```text
INFO:     Shutting down
INFO:     127.0.0.1:59174 - "POST /ask?question=hello HTTP/1.1" 200 OK
INFO:     127.0.0.1:59175 - "POST /ask?question=hello HTTP/1.1" 200 OK
INFO:     Waiting for application shutdown.
2026-11-26 15:05:44,897 INFO 🔄 Graceful shutdown initiated...
2026-11-26 15:05:44,897 INFO ✅ Shutdown complete
INFO:     Application shutdown complete.
INFO:     Finished server process [67051]
2026-11-26 15:05:44,898 INFO Received signal 15 — uvicorn will handle graceful shutdown
```

**Kết quả:** cả 2 request đang chạy đều trả **200**. Server ngừng nhận request mới và chỉ thoát sau khi 2 request xong. Thứ tự của uvicorn: nhận SIGTERM → đóng socket listen → chờ request in-flight → lifespan shutdown → thoát.

Mỗi request mất 6.09s (không phải 3s) vì `ask_agent` là `async def` nhưng gọi `time.sleep(3)` đồng bộ, chặn event loop nên 2 request chạy nối tiếp.

### Exercise 5.3: Stateless design (`05-scaling-reliability/production/app.py`)

- Session/history lưu ở Redis key `session:<id>` với TTL 1 giờ (`setex`, dòng 63). Instance nào cũng đọc được nên load balancer gửi request đi đâu cũng được, và kill một instance không mất dữ liệu.
- Dict trong RAM (anti-pattern) hỏng khi scale: mỗi instance (thậm chí mỗi worker) có memory riêng. Request 2 rơi vào instance khác thì không thấy session; restart hay deploy là mất hết.
### Exercise 5.4: Load balancing

`docker compose -p k5-day14-scaling up -d --build --scale agent=3`:

```text
NAME                       IMAGE                    STATUS                    PORTS
k5-day14-scaling-agent-1   k5-day14-scaling-agent   Up 14 seconds (healthy)   8000/tcp
k5-day14-scaling-agent-2   k5-day14-scaling-agent   Up 14 seconds (healthy)   8000/tcp
k5-day14-scaling-agent-3   k5-day14-scaling-agent   Up 14 seconds (healthy)   8000/tcp
k5-day14-scaling-nginx-1   nginx:alpine             Up 14 seconds             0.0.0.0:8080->80/tcp
k5-day14-scaling-redis-1   redis:7-alpine           Up 25 seconds (healthy)   6379/tcp

$ for i in {1..10}; do curl -s -X POST http://localhost:8080/chat -H "Content-Type: application/json" -d "{\"question\": \"Request $i\"}"; done
  Request  1 → served_by=instance-e74041 storage=redis
  Request  2 → served_by=instance-6b02fa storage=redis
  Request  3 → served_by=instance-e74041 storage=redis
  Request  4 → served_by=instance-6db8bb storage=redis
  Request  5 → served_by=instance-6b02fa storage=redis
  Request  6 → served_by=instance-e74041 storage=redis
  Request  7 → served_by=instance-6db8bb storage=redis
  Request  8 → served_by=instance-6b02fa storage=redis
  Request  9 → served_by=instance-e74041 storage=redis
  Request 10 → served_by=instance-6db8bb storage=redis

$ docker compose -p k5-day14-scaling logs agent | grep "POST /chat"   (đếm theo container, cả phiên)
   6 agent-1
   6 agent-2
   9 agent-3
```

Nginx phân tán request qua cả 3 instance (Docker DNS trả về IP của cả 3 container cho tên `agent`, Nginx round-robin).

### Exercise 5.5: Test stateless

```text
$ python test_stateless.py
Session ID: 52170460-c538-4571-85a6-d184ff22a6d8
Request 1: [instance-6b02fa]   Q: What is Docker?
Request 2: [instance-e74041]   Q: Why do we need containers?
Request 3: [instance-6db8bb]   Q: What is Kubernetes?
Request 4: [instance-6b02fa]   Q: How does load balancing work?
Request 5: [instance-e74041]   Q: What is Redis used for?
------------------------------------------------------------
Total requests: 5
Instances used: {'instance-6db8bb', 'instance-e74041', 'instance-6b02fa'}
✅ All requests served despite different instances!
--- Conversation History ---
Total messages: 10
✅ Session history preserved across all instances via Redis!
```

**Giải thích:** 5 câu trong cùng một session rơi vào 3 instance khác nhau, nhưng history đủ 10 message (5 user + 5 assistant), vì instance nào cũng đọc và ghi cùng key `session:<id>` trên Redis.

---

## Part 6: Final Project — `06-lab-complete/`

Output `python check_production_ready.py` (chạy đầy đủ, có Docker), phần **📋 Checklist Deliverable**:

```text
================================================================
  📋 Checklist Deliverable
     ✅ Dockerfile (multi-stage, < 500 MB)
     ✅ docker-compose.yml (agent + redis)
     ✅ .dockerignore
     ✅ Health check endpoint (GET /health)
     ✅ Readiness endpoint (GET /ready)
     ✅ API Key authentication
     ✅ Rate limiting
     ✅ Cost guard
     ✅ Config từ environment variables
     ✅ Structured logging
     ✅ Graceful shutdown
     ✅ Public URL ready (Railway / Render config)
----------------------------------------------------------------
  Result: 12/12 tiêu chí đạt · 43/43 checks passed
  🎉 PASS 12/12 — PRODUCTION READY! Deploy nào!
================================================================
```

Một số dòng chi tiết từ cùng lần chạy: `Docker: image < 500 MB — 297 MB`, `429 sau 5 request thành công (RATE_LIMIT_PER_MINUTE=5)`, `state nằm trong Redis — restart agent vẫn bị 429`, `SIGTERM lúc đang có request → request vẫn 200, process tự thoát — exit code 0`, `docker stop tắt êm — exit code 0, 0.5s`.

**Thiết kế chính:**

| Thành phần | Cách làm |
|---|---|
| `config.py` | Dataclass đọc env: `PORT`, `ENVIRONMENT`, `AGENT_API_KEY`, `REDIS_URL`, `RATE_LIMIT_PER_MINUTE`, `DAILY_BUDGET_USD`, `MONTHLY_BUDGET_USD`. `AGENT_API_KEY` mặc định rỗng → mọi `/ask` bị 401, không có secret trong code. |
| `auth.py` | `APIKeyHeader(name="X-API-Key", auto_error=False)`; thiếu hoặc sai key → **401** (so sánh bằng `secrets.compare_digest`). |
| `rate_limiter.py` | Sliding window 60s bằng Redis sorted set: `ZREMRANGEBYSCORE → ZADD → ZCARD → EXPIRE` trong một transaction; vượt giới hạn → **429** kèm `Retry-After`. Key Redis là hash của API key. |
| `cost_guard.py` | Cộng chi phí theo token vào Redis (`cost:daily:<ngày>`, `cost:monthly:<tháng>`, `INCRBYFLOAT` + TTL); vượt `DAILY_BUDGET_USD` hoặc `MONTHLY_BUDGET_USD` → **402**. |
| `redis_client.py` | `redis.from_url()` không kết nối lúc import → container khởi động được khi chưa có Redis; `redis_healthy()` = `PING`. |
| `main.py` | `JsonFormatter` → mỗi dòng log là JSON; `/health` luôn 200; `/ready` 503 khi Redis không ping được; `/ask`: `Depends(verify_api_key)` → `check_rate_limit` → `check_budget` → LLM → `record_cost`. Redis lỗi → 503 (không lộ stack trace). Graceful shutdown: uvicorn xử lý SIGTERM, `lifespan` ghi log và đóng Redis khi tắt. |
| Dockerfile | 2 stage (builder tạo venv, runtime `python:3.11-slim`), user non-root, `HEALTHCHECK /health`, `CMD ["sh","-c","exec uvicorn ... --port ${PORT:-8000} --workers 2"]` (`exec` để uvicorn là PID 1 nhận SIGTERM). |
| Compose | `agent` (build `.`, `REDIS_URL=redis://redis:6379/0`, `depends_on` redis healthy) + `redis:7-alpine` có healthcheck. |

**Vì sao `/health` phải 200 khi Redis chết còn `/ready` phải 503:** liveness fail thì platform restart container, nhưng restart agent không làm Redis sống lại, chỉ gây vòng restart. Readiness fail thì load balancer chỉ tạm ngừng gửi traffic tới instance đó; Redis hồi phục thì `/ready` về 200 và traffic quay lại mà không cần restart.

---

## Part 7: Benchmark & Observability

Xem [BENCHMARK_REPORT.md](BENCHMARK_REPORT.md) (số liệu khớp với `reports/*.json` và `benchmark-results/*.csv`). Job CI quality gate: [.github/workflows/eval.yml](.github/workflows/eval.yml).

---

## AI log

> Theo [RULES.md](RULES.md) mục 1: ghi lại mỗi lần dùng AI cho code Part 6 hoặc cho câu trả lời.

| # | Phần | Hỏi / giao việc gì | Nhận được gì | Tự sửa & tự kiểm thế nào |
|---|---|---|---|---|
| 1 | Toàn bài | Dùng **Claude Code** (agent CLI, model Claude Opus 5.5) trong repo: "đọc toàn bộ project và làm, không commit, không push" | Agent đọc tài liệu và code từng Part, chạy các lệnh trên máy mình | Mọi số liệu là output của lệnh đã chạy trên máy này (lưu trong `reports/`, `benchmark-results/`), không ước lượng |
| 2 | Part 6 code | Viết các TODO trong `06-lab-complete/` | Code như mô tả ở mục Part 6 | `check_production_ready.py` bản đầy đủ → **PASS 12/12** |
| 3 | Part 1–5 | Chạy ví dụ, viết câu trả lời | Output thật + giải thích | Đối chiếu với log/response thật dán ở trên |
| 4 | Part 7 | Load test, eval, sửa `KNOWLEDGE_BASE`, job CI, stack Prometheus/Grafana/Jaeger, thí nghiệm alert, chụp ảnh | Xem `BENCHMARK_REPORT.md`; sửa bug `PYTHONUSERBASE` trong `benchmark-observability/production/Dockerfile` để container chạy được; benchmark scaling dùng `run --no-deps` để giữ đúng số instance | Eval cuối 23/23 PASS; số trong `BENCHMARK_REPORT.md` khớp file JSON/CSV |

<!-- TODO (sinh viên): đọc lại từng phần, tự giải thích được mọi đoạn code trong 06-lab-complete/app/ và mọi con số trong BENCHMARK_REPORT.md (Lab Coach có thể hỏi), bổ sung vào bảng trên những gì bạn tự kiểm tra thêm. -->
