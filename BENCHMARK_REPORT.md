# Benchmark & Observability Report — Day 14

> Mọi con số lấy từ file report đã nộp: `reports/*.json` (load test, eval), `benchmark-results/*.csv` (Locust), output Prometheus/Jaeger và screenshot trong `screenshots/`.

**Họ tên:** Vũ Duy Khánh — 2A202603865
**Ngày chạy:** 2026-11-26
**Môi trường:** MacBook Apple M2, 16 GB RAM, macOS · Docker Desktop 29.9.3 (VM 8 CPU / 7.7 GB) · Python 3.11.15 · agent develop chạy trực tiếp bằng Python, load generator chạy cùng máy

---

## 1. SLO của agent

| SLI | SLO | Lý do chọn ngưỡng này |
|---|---|---|
| p95 latency `/ask` | < **500 ms** | Ở tải bình thường p95 đo được 220–242 ms (c=1…50, `MOCK_SLOW_RATE=0.03`), phần lớn là latency của LLM (~150–200 ms). 500 ms cho khoảng dư ~2× mà người dùng vẫn thấy nhanh. Đặt theo p95 thay vì avg (xem 2.2). Alert `AgentHighLatencyP95` đặt lỏng hơn (p95 > 1 s trong 2 phút) để tránh báo động vì spike ngắn. |
| Error rate `/ask` | < **2 %** | Mock LLM có ~1% lỗi upstream (`MOCK_ERROR_RATE=0.01`); mọi lần đo error rate 0.67–1.33%. Error budget 2% chịu được mức nền này, còn sự cố thật (vd 20% lỗi) thì vượt ngay. Alert `AgentHighErrorRate` firing khi > 5% trong 1 phút. |
| Accuracy trên golden dataset | ≥ **85 %** và **không regression** | Ngưỡng quality gate trong CI (`--min-accuracy 0.85` + `--baseline`). v2 sau khi sửa KB đạt 100% nên 85% là sàn an toàn; điều kiện "không regression" chặn trường hợp accuracy tổng vẫn cao nhưng có câu trước đúng nay sai. |

---

## 2. Benchmark hiệu năng (develop, `load_test.py`)

### 2.1 Concurrency vs latency (agent v2, 300 request mỗi mức, `MOCK_SLOW_RATE=0.03` mặc định)

| Concurrency | RPS | p50 (ms) | p95 (ms) | p99 (ms) | Error rate | SLO (p95 ≤ 500 ms, err ≤ 2%) | File |
|---|---|---|---|---|---|---|---|
| 1 | 3.87 | 194.8 | 227.8 | 1718.4 | 1.33% (4 × 503) | ✅ PASS | `reports/load_v2_c1.json` |
| 10 | 35.68 | 189.3 | 221.7 | 1702.5 | 0.67% (2 × 503) | ✅ PASS | `reports/load_v2_c10.json` |
| 50 | 118.53 | 197.6 | 242.2 | 1706.4 | 0.67% (2 × 503) | ✅ PASS | `reports/load_v2_c50.json` |
| 100 | 67.68 | 381.4 | 3777.4 | 4040.2 | 1.00% (3 × 503) | ❌ FAIL (p95) | `reports/load_v2_c100.json` |

**Nhận xét:** RPS gần tuyến tính từ 1 → 10 (3.87 → 35.68, ×9.2), vì mỗi request chủ yếu *chờ* LLM (I/O, `asyncio.sleep`) nên một event loop phục vụ được nhiều request song song (RPS ≈ concurrency / latency). Từ 10 → 50 RPS chỉ tăng ×3.3 (118.53): mỗi worker chỉ gửi 6 request nên tổng thời gian 2.53 s bị kéo dài bởi worker trúng request chậm 1.7 s. Ở c=100 RPS **giảm** (67.68) và p95 vọt lên 3777 ms, vi phạm SLO: không còn tuyến tính vì hệ thống đo (agent một process + load generator Python chạy cùng máy) đã bão hoà, request phải xếp hàng nên latency tăng mà throughput không tăng.

### 2.2 Tail latency (agent v2, `--requests 300 --concurrency 20`)

| `MOCK_SLOW_RATE` | avg (ms) | p50 (ms) | p95 (ms) | p99 (ms) | File |
|---|---|---|---|---|---|
| 0 | 190.9 | 192.6 | 220.2 | 226.4 | `reports/load_v2_slow_0.json` |
| 0.03 (mặc định) | 254.7 | 190.2 | 232.9 | 1694.1 | `reports/load_v2_slow_0.03.json` |
| 0.1 | 316.4 | 193.1 | 1691.2 | 1711.6 | `reports/load_v2_slow_0.1.json` |

**Nhận xét:** p50 gần như không đổi (190–193 ms). **avg** chỉ tăng +64 ms (0 → 0.03) rồi +126 ms (0.03 → 0.1), vì 3–10% request chậm thêm 1.5 s chia đều cho mọi request. **p99** nhạy nhất: 226 → 1694 ms (×7.5) ngay khi chỉ 3% request chậm, vì percentile 99 rơi đúng vào nhóm chậm đó. Khi tỉ lệ chậm vượt 5% (0.1), **p95** cũng nhảy từ 233 → 1691 ms và SLO p95 ≤ 500 ms bị vi phạm, trong khi avg 316 ms vẫn "trông ổn". SLO không nên đặt theo average vì average che giấu nhóm người dùng bị chậm: với `MOCK_SLOW_RATE=0.1`, cứ 10 người thì 1 người chờ ~1.7 s mà avg vẫn dưới 500 ms. Percentile cho biết trực tiếp "X% người dùng nhận được trải nghiệm tệ hơn ngưỡng này".

---

## 3. Benchmark chất lượng (develop, `eval/run_eval.py`, 23 câu)

| Chỉ số | Agent v1 | Agent v2 | Agent v2 (sau khi sửa KB) |
|---|---|---|---|
| Accuracy | 4.3% (1/23) | 91.3% (21/23) | **100% (23/23)** |
| Avg tokens / câu | 56.9 | 108.7 | 117.7 |
| Tổng cost (USD) | 0.000402 | 0.000756 | 0.000825 |
| Cost / câu đúng (USD) | 0.00040155 | 0.00003599 | 0.00003586 |
| Latency p50 / p95 (ms) | 154.5 / 190.3 | 183.9 / 1543.5 | 186.8 / 227.1 |
| Quality gate | FAIL (ngưỡng 80%) | PASS (≥ 80%, 0 regression so với v1) | PASS (≥ 100%, 0 regression so với v2) |
| File | `reports/eval_v1.json` | `reports/eval_v2.json` | `reports/eval_v2_fixed.json` |

**Những câu v2 trả lời sai ban đầu và cách sửa:**

| ID | Keyword bị thiếu | Bạn đã sửa gì |
|---|---|---|
| `scaling-03` "Kubernetes HPA scale dựa trên những chỉ số nào?" | `cpu`, `memory`, `custom metrics` | Nguyên nhân: `retrieve_context()` trả `[]` (không entry nào chứa từ khoá khớp) nên agent rơi về câu trả lời chung chung. Thêm entry `(["hpa", "autoscal", "kubernetes"], "Kubernetes HPA ... dựa trên CPU, memory hoặc custom metrics như RPS hay độ dài hàng đợi ...")` vào `KNOWLEDGE_BASE`. |
| `security-02` "JWT khác gì API key trong xác thực?" | `token`, `hết hạn`, `chữ ký` | Cùng nguyên nhân. Thêm entry `(["jwt", "json web token", "api key"], "API key là chuỗi bí mật cố định, không tự hết hạn ... JWT là token có chữ ký số ... thời điểm hết hạn (exp) ...")`. |

Sửa trong `develop/utils/mock_llm.py` và chép sang `production/utils/mock_llm.py`; không đụng `golden_dataset.jsonl`. Trước khi chạy lại, mình kiểm offline: so retrieval của 23 câu với KB cũ và KB mới, **chỉ `security-02` và `scaling-03` đổi tài liệu**, nên không thể có regression. Chạy lại: `--min-accuracy 1.0 --baseline reports/eval_v2.json` → `Câu được cải thiện: 2`, `Câu bị regression: 0`, `Quality gate ... ✅ PASS`.

**Quality gate trong CI** ([.github/workflows/eval.yml](.github/workflows/eval.yml)): mỗi PR đụng tới `06-lab-complete/benchmark-observability/**`, job bật agent v2 (`MOCK_ERROR_RATE=0` để không fail vì lỗi ngẫu nhiên), chờ `/health`, rồi chạy `python eval/run_eval.py --min-accuracy 0.85 --baseline reports/eval_v2_fixed.json`. `run_eval.py` thoát với **exit code 1** khi accuracy < ngưỡng hoặc có câu regression, nên step fail → job fail → bật branch protection "Require status checks to pass" thì PR không merge được. Mô phỏng job ở local: agent v2 → exit **0**; agent v1 (giả lập PR làm hỏng retrieval) → exit **1** (22 regression). Bài tập Bước 1 #4: `run_eval.py --url <v1> --baseline reports/eval_v2.json` → exit code **1** (accuracy 4.3%, 20 câu regression).

**Trade-off chất lượng / chi phí / latency giữa v1 và v2:** v2 thêm bước retrieval nên prompt dài hơn: **×1.91 token mỗi câu** (56.9 → 108.7) và tổng cost ×1.88. Đổi lại accuracy tăng từ 4.3% lên 91.3%, nên **cost / câu đúng rẻ hơn ~11×** ($0.00040155 → $0.00003599). Latency chỉ thêm khoảng retrieval ~20 ms (p50 154.5 → 183.9 ms). p95 1543.5 ms của eval v2 là do 2 trong 23 câu trúng request chậm 1.7 s, minh hoạ cho việc 23 mẫu không đủ để kết luận về latency (eval v2_fixed có p95 227 ms). Sau khi sửa KB, cost / câu đúng còn giảm nhẹ vì có thêm 2 câu đúng. So hai phiên bản bằng "cost / câu" sẽ kết luận sai (v1 rẻ hơn) vì bỏ qua việc v1 gần như không trả lời đúng câu nào.

---

## 4. Observability stack (production)

Stack: `docker compose -p k5-day14-observability up -d --build` trong `06-lab-complete/benchmark-observability/production/` (agent ×2 + Nginx + Prometheus + Grafana + Jaeger + Locust). Tải nền Locust headless **30 user** (`-u 30 -r 5`) chạy suốt bài 7.4–7.6, trừ thí nghiệm C (xem 4.2).

**Sửa lỗi trước khi chạy được:** container agent crash liên tục với `ModuleNotFoundError: No module named 'uvicorn'`. `Dockerfile` của stack cài package bằng `pip install --user` vào `/root/.local` rồi copy sang `/home/agent/.local`, trong khi user `agent` được tạo với home `/app`, nên Python tìm user site-packages ở `/app/.local`. Đã thêm `ENV PYTHONUSERBASE=/home/agent/.local` (giống Dockerfile của Part 5).

**Unit test alert rules:** `docker run --rm -v "$PWD/prometheus:/p" --entrypoint promtool prom/prometheus:v3.16.0 test rules /p/alert_rules_test.yml` → `SUCCESS`.

### 4.1 Screenshot

- [x] Dashboard Grafana khi đang có tải: [`screenshots/grafana-dashboard.png`](screenshots/grafana-dashboard.png) (15 phút gồm 3 đợt benchmark 100 user, sau đó tải nền 30 user: 18.4 req/s, error 0.99%, p95 293 ms, 2 instance)
- [x] Một trace chậm trong Jaeger: [`screenshots/jaeger-slow-trace.png`](screenshots/jaeger-slow-trace.png)
- [x] Một trace lỗi trong Jaeger có event `exception`: [`screenshots/jaeger-error-trace.png`](screenshots/jaeger-error-trace.png)
- [x] Trang Alerts của Prometheus, **3 alert cùng firing** (`AgentHighErrorRate`, `AgentInstanceDown`, `LLMCostBurnRateHigh`): [`screenshots/prometheus-alert-firing.png`](screenshots/prometheus-alert-firing.png)

### 4.2 Thí nghiệm "phá hệ thống"

Cách đo: T0 = lúc `docker compose up -d agent` với `.env` mới chạy xong (container đã tạo lại), hoặc lúc `docker pause` với D. Một script poll `GET /api/v1/alerts` mỗi 2 giây, ghi thời điểm thấy `pending` và `firing` (Prometheus scrape và evaluate mỗi 5 s, nên sai số khoảng ±5 s).

| # | Thay đổi | Alert nào firing | Thời gian từ lúc đổi → firing | Panel nào phản ánh rõ nhất |
|---|---|---|---|---|
| A | `MOCK_ERROR_RATE=0.2` | `AgentHighErrorRate` (critical) | pending **+28 s**, firing **+88 s** (`for: 1m`), error rate lúc firing 18.3% | *Error rate* (0.99% → ~20%, đỏ), *Requests/s theo status code* (503 tăng), *LLM calls theo kết quả* (error) |
| B | `MOCK_SLOW_RATE=0.3` | `AgentHighLatencyP95` (warning) | pending **+18 s**, firing **+139 s** (`for: 2m`), p95 = 1.915 s | *Latency /ask p50/p95/p99*: p95 293 ms → 1915 ms, avg chỉ lên 637 ms, p50 vẫn 228 ms; *LLM latency p95* tăng y hệt, nên chậm ở LLM |
| C | `LLM_MODEL=mock-llm-large` | `LLMCostBurnRateHigh` (warning) | pending **+54 s**, firing **+175 s** (`for: 2m` + thời gian để trung bình `[5m]` vượt $2) — **đo ở 8 user**, xem ghi chú | *Cost burn rate (USD/giờ)*: ~$1.0 → $5.37/giờ (cửa sổ 5m), $9.37/giờ (cửa sổ 1m); *Phiên bản đang chạy* → `mock-llm-large`; p95 lên 722 ms (latency ×2.5) |
| D | `docker pause k5-day14-observability-agent-1` | `AgentInstanceDown` (critical, `instance="172.18.0.6:8000"`) | pending **+12 s**, firing **+42 s** (`for: 30s`) | *Instances up* 2 → 1, *Requests/s theo instance* (traffic dồn sang instance còn lại) |
| E | `AGENT_VERSION=v1` | **Không có** (theo dõi 3 phút; alert latency còn sót từ B tự hết trong 60 s đầu) | — | *Phiên bản đang chạy* → `v1`, *Tokens/s* giảm một nửa (input 1473 → 692/s), *Cost burn rate* giảm còn $1.42/giờ, p95 còn 198 ms: mọi thứ trông **tốt hơn** |

**Ghi chú về thí nghiệm C và alert chi phí:** ở tải nền 30 user với model nhỏ, `LLMCostBurnRateHigh` **đã firing sẵn**: burn rate đo được **$2.48/giờ** khi cửa sổ 5 phút chỉ còn tải 30 user (18.6 req/s × ~$0.00004/request). Không thể đo "thời gian tới firing" từ một alert đang firing, nên mình giảm tải nền xuống 8 user (5.0 req/s, ~$1.0/giờ, không có alert) rồi mới đổi model. Đây cũng là một phát hiện: **ngưỡng $2/giờ cố định đang sai so với lưu lượng bình thường** → alert kêu liên tục, dễ thành alert fatigue. Ngưỡng chi phí nên tính từ ngân sách (vd burn rate so với `DAILY_BUDGET_USD / 24`) hoặc từ chi phí mỗi request, thay vì một con số USD/giờ tuyệt đối. Ngược lại, ở thí nghiệm B alert chi phí **tự hết** vì user chờ lâu hơn nên RPS giảm (18.6 → 14.9 req/s): giảm chi phí vì hệ thống chậm đi, không phải vì hệ thống tốt lên.

**Ghi chú về thí nghiệm D (504 không hiện trên dashboard):** trong lúc pause, Nginx ghi **32 lỗi `POST /ask ... 504`** (`proxy_read_timeout 10s`; Nginx không tự thử lại POST sang instance khác vì POST không idempotent), nhưng metric phía agent 2 phút đó chỉ có `{'200': 1572, '503': 419}` (503 là lỗi mock của A), **không có 504 nào**. Request chưa bao giờ được agent xử lý xong thì agent không đếm. Muốn thấy lỗi này cần metric của Nginx/LB hoặc synthetic check từ bên ngoài. `docker pause` (không phải `stop`) mới làm `up == 0`, vì container vẫn còn trong DNS.

**Thí nghiệm E không làm alert nào firing. Phát hiện loại sự cố này trong production bằng cách nào?**

Sự cố chất lượng không làm metric hạ tầng (latency, error, saturation) xấu đi. Ở đây v1 còn nhanh hơn, rẻ hơn, và không lỗi. Cách bắt:
1. **Trước khi deploy:** quality gate trong CI (mục 3): eval golden dataset với `--baseline`. v1 bị chặn với 22 regression, exit 1, nên không bao giờ lên production.
2. **Khi đang chạy:** đưa chất lượng thành metric. (a) Chạy eval định kỳ (synthetic) trên golden dataset vào production và alert khi accuracy < 85%. (b) Lấy mẫu vài % traffic thật để chấm bằng LLM-as-judge, hoặc thu feedback người dùng (👍/👎) thành `agent_answer_quality` và alert theo tỉ lệ. (c) Metric gián tiếp: retrieval hit ratio, tỉ lệ câu trả lời "chung chung", độ dài câu trả lời, token/request; thêm `absent(agent_retrieval_total)` vì v1 không phát ra metric retrieval.
3. **Deployment marker:** alert hoặc annotation Grafana khi `agent_info{version}` đổi, để mọi thay đổi chất lượng có mốc so sánh; deploy kiểu canary và so sánh chất lượng giữa 2 phiên bản trước khi tăng traffic.

Lưu ý: panel *Retrieval hit ratio* vẫn hiện 100% trong suốt E, vì query dùng `rate(...[5m])` mà v1 không phát metric retrieval; trong cửa sổ 5 phút vẫn còn dữ liệu v2 cũ, còn E chỉ kéo dài ~3 phút. Panel dùng cửa sổ dài sẽ phản ứng chậm.

### 4.3 Debug bằng trace

Trace chậm nhất tìm được (Jaeger API v3, lọc `duration ≥ 1.5 s`, sắp xếp giảm dần):

- `trace_id`: `232cc6b2f3f0135f205d8510222864f9`
- Tổng thời gian: **1758.9 ms** (span gốc `POST /ask`, status 200)
- Span chiếm nhiều thời gian nhất: **`chat mock-llm-small` — 1683.1 ms, 95.7%** (`gen_ai.request.model=mock-llm-small`, input 87 / output 49 tokens). `agent.run` 1708.3 ms bao gồm span đó; `agent.retrieve_context` chỉ 25.2 ms (1.4%). Kết luận: chậm do LLM upstream (request rơi vào nhóm `MOCK_SLOW_RATE`), không phải code agent hay bước retrieval.
- Dòng log tương ứng (`docker compose -p k5-day14-observability logs agent | grep 232cc6b2f3f0135f205d8510222864f9`):

```json
{"ts": "2026-11-26T08:35:04.637161+00:00", "level": "INFO", "service": "observable-agent", "instance": "67d32affe82f", "event": "llm_call", "trace_id": "232cc6b2f3f0135f205d8510222864f9", "span_id": "95c558146e72b959", "request_id": "fd09a55955b7", "model": "mock-llm-small", "agent_version": "v2", "input_tokens": 87, "output_tokens": 49, "cost_usd": 4.2e-05, "llm_ms": 1683.2}
{"ts": "2026-11-26T08:35:04.637380+00:00", "level": "INFO", "service": "observable-agent", "instance": "67d32affe82f", "event": "http_request", "trace_id": "232cc6b2f3f0135f205d8510222864f9", "span_id": "95c558146e72b959", "request_id": "fd09a55955b7", "method": "POST", "route": "/ask", "status": 200, "ms": 1758.6}
```

Trace lỗi (ảnh `jaeger-error-trace.png`): `trace_id` **`a2e359c740464013629ef8dff3f2ae20`**, `POST /ask` 503 trong 97.5 ms. Span `chat mock-llm-small` (73.4 ms) có `error.type=upstream_unavailable`, status ERROR và event `exception` (`exception.type=utils.mock_llm.LLMError`, `exception.message=Upstream LLM error: 503 Service Unavailable (mock)`, kèm stacktrace tới `utils/mock_llm.py` dòng 209). Log cùng `trace_id`:

```json
{"ts": "2026-11-26T08:38:53.295227+00:00", "level": "INFO", "service": "observable-agent", "instance": "67d32affe82f", "event": "llm_error", "trace_id": "a2e359c740464013629ef8dff3f2ae20", "span_id": "9add5f77cb720134", "request_id": "a0c567915eb8", "error": "Upstream LLM error: 503 Service Unavailable (mock)"}
{"ts": "2026-11-26T08:38:53.296616+00:00", "level": "INFO", "service": "observable-agent", "instance": "67d32affe82f", "event": "http_request", "trace_id": "a2e359c740464013629ef8dff3f2ae20", "span_id": "9add5f77cb720134", "request_id": "a0c567915eb8", "method": "POST", "route": "/ask", "status": 503, "ms": 96.0}
```

(Log ghi `level` là `INFO` cho cả `llm_error`, vì `log_event()` luôn dùng `logger.info`; production nên ghi mức `ERROR` để lọc được theo level.)

---

## 5. Benchmark scaling (production, Locust headless, 100 users, 2 phút)

Lệnh (mỗi lần 2 phút, `-u 100 -r 10`):

```bash
docker compose -p k5-day14-observability up -d --scale agent=1      # rồi =3
docker compose -p k5-day14-observability run --rm --no-deps locust -f /mnt/locust/locustfile.py \
  --host http://nginx --headless -u 100 -r 10 -t 2m --csv /mnt/results/scale_1   # / scale_3
```

| Số instance | RPS (`/ask`) | p50 (ms) | p95 (ms) | p99 (ms) | Failures | File |
|---|---|---|---|---|---|---|
| 1 | 59.70 | 190 | 230 | 1700 | 85 / 7128 (1.19%, đều là 503 của mock LLM) | `benchmark-results/scale_1_stats.csv` |
| 3 | 59.98 | 190 | 230 | 1700 | 83 / 7162 (1.16%, đều là 503 của mock LLM) | `benchmark-results/scale_3_stats.csv` |

(Avg: 232.4 ms vs 236.1 ms. RPS tổng gồm cả `/health`: 66.15 vs 66.09.)

**Lưu ý về cách đo:** lệnh `run` trong CHECKPOINTS (không có `--no-deps`) làm Docker Compose v5.7 khởi động lại service phụ thuộc theo `deploy.replicas: 2`, nên số instance bị đổi trong lúc đo. Vì vậy mình thêm `--no-deps` và kiểm tra số instance trước/sau mỗi lần chạy (1 → 1, 3 → 3).

**Giải thích kết quả:** scale từ 1 lên 3 instance **không cải thiện** p95 (230 ms cả hai) hay RPS (59.70 vs 59.98).
1. RPS bị giới hạn bởi mô hình tải: mỗi user Locust chờ trả lời (~0.23 s) rồi nghỉ `between(0.5, 2)` (trung bình 1.25 s), nên 100 user ≈ 100 / 1.48 s ≈ 67 req/s (đo được 66.1 req/s tổng). Thêm instance không làm user gửi nhanh hơn, và 1 instance đã xử lý đủ lượng này.
2. Nút thắt latency là **LLM upstream**: mỗi request đều phải chờ mock LLM ~150–200 ms (và 3% request chậm thêm 1.5 s, quyết định p99 = 1700 ms). Thời gian chờ này không phụ thuộc số instance agent.

Scale ngang chỉ có ích khi instance bị bão hoà (CPU, hàng đợi). Muốn giảm latency thì phải xử lý ở LLM: cache, model nhanh hơn, streaming, timeout/retry cho tail.

---

## 6. Kết luận

- 3 điều mình học được về benchmark & observability:
  1. **SLO phải đặt theo percentile.** Chỉ 3% request chậm đã đẩy p99 từ 226 lên 1694 ms trong khi avg chỉ +64 ms; với 10% request chậm thì p95 vượt SLO mà avg vẫn dưới 500 ms.
  2. **Metric hạ tầng không thấy được chất lượng.** Đổi sang v1 làm accuracy từ 100% xuống 4.3% nhưng dashboard xanh hơn (nhanh hơn, rẻ hơn). Chất lượng phải được đo riêng: eval golden dataset làm quality gate trong CI (exit code chặn merge) và tín hiệu chất lượng online. So hai phiên bản bằng *cost / câu đúng* (v2 rẻ hơn ~11×), không bằng *cost / câu*.
  3. **Alert phải được hiệu chỉnh và hiểu giới hạn của nó.** `for:` quyết định độ trễ phát hiện (A 88 s, B 139 s, C 175 s, D 42 s). Ngưỡng cost $2/giờ firing ngay ở tải bình thường nên thành nhiễu. Metric chỉ thấy những gì chính service thấy (504 ở Nginx không có trong metric agent). Trace + `trace_id` trong log giúp đi từ "p95 tăng" tới đúng span chậm (`chat mock-llm-small`, 95.7% thời gian) trong vài giây.
- Nếu đưa agent này lên production thật, mình sẽ thêm:
  - **Tầng ngoài service:** metric của Nginx/LB (5xx, 504, upstream response time) và **synthetic probe** (blackbox exporter) gọi `/health` và `/ask` từ bên ngoài, alert khi probe fail. Bắt được loại lỗi ở thí nghiệm D.
  - **SLO burn-rate alert nhiều cửa sổ** (vd 1h & 5m, 6h & 30m) theo error budget 2% và p95 500 ms, thay cho ngưỡng tức thời, để vừa nhạy vừa ít nhiễu.
  - **Cost:** alert theo % ngân sách ngày đã tiêu và *cost/request* tăng bất thường (bắt đổi model/prompt dài), thay vì $/giờ cố định; dashboard *cost / câu đúng*.
  - **Chất lượng:** chạy eval định kỳ trên production, điểm LLM-as-judge lấy mẫu từ traffic, tỉ lệ feedback 👎, retrieval hit ratio < 80% trong 10 phút, `absent(agent_retrieval_total)`; annotation khi `agent_info{version}` đổi.
  - **Saturation & dependency:** CPU throttling của container, event-loop lag, tỉ lệ 429/503 từ LLM provider, timeout LLM; với agent Part 6 thêm metric 429/402 của rate limit/cost guard và độ trễ, trạng thái của Redis.

---

## Phụ lục — trả lời câu hỏi Exercise 7.1 và 7.4

### Exercise 7.1 — đọc metrics (`develop/`)

1. **Ví dụ từng loại metric** (output `curl -s http://localhost:8002/metrics | grep -v "^#"` sau 1 request):
   - **Counter** (chỉ tăng): `http_requests_total{method="POST",route="/ask",status="200"} 1.0`, `llm_tokens_total{model="mock-llm-small",type="input"} 91.0`, `llm_cost_usd_total{model="mock-llm-small"} 4.665e-05`
   - **Gauge** (lên xuống): `agent_in_flight_requests 0.0`, `agent_info{model="mock-llm-small",version="v2"} 1.0`
   - **Histogram** (bucket + `_sum` + `_count`): `http_request_duration_seconds_bucket{le="0.3",method="POST",route="/ask"} 1.0`, `llm_request_duration_seconds_sum{model="mock-llm-small"} 0.1728`
2. **Nếu dùng URL thật làm label `route`:** mỗi URL khác nhau là một time series mới, nhân với method × status, và với histogram còn nhân thêm 11 bucket + `+Inf` + `_sum` + `_count`. Bot quét hàng nghìn URL (`/wp-admin`, `/.env`, `/a1b2c3`…) tạo ra hàng chục nghìn series: `prometheus_client` giữ chúng mãi trong RAM của agent, `/metrics` phình to, Prometheus tốn RAM/index, query chậm. Tệ hơn, *người ngoài* quyết định được cardinality, tức là có thể DoS hệ thống giám sát. Dùng `route.path` (template) thì mọi URL lạ gom vào một nhãn. Đã thử 4 URL lạ, chỉ ra **một** series: `http_requests_total{method="GET",route="unmatched",status="404"} 4.0`.
3. **Nhiệm vụ:** đã thêm `agent_question_length_chars` (Histogram, buckets 20/50/100/200/500/1000/2000) vào `develop/app.py`, gọi `QUESTION_LENGTH.observe(len(body.question))` ở đầu `/ask`. Kiểm tra: câu 40 ký tự → `agent_question_length_chars_bucket{le="50.0"} 1.0`, `_sum 40.0`. Dùng histogram (bucket cố định) chứ không dùng label `length=...` để tránh cardinality bùng nổ.

### Exercise 7.4 — observability stack (tải 30 user, 2 instance, lúc 08:43:40Z)

1. **p95 ≈ 294 ms, avg ≈ 233 ms** (p50 182 ms, p99 1824 ms; PromQL giống panel, cửa sổ 1m). Khoảng cách avg ↔ p95 nhỏ (~60 ms) nghĩa là ít nhất 95% request nhanh và đều. Đuôi nằm *sau* p95: avg bị kéo lên trên p50 (233 vs 182) bởi ~3% request chậm 1.5–1.8 s, nhóm này lộ ra ở p99. Nếu p95 cách xa avg thì có hơn 5% người dùng bị chậm (như thí nghiệm B: p95 1915 ms vs avg 637 ms). p95 tính từ histogram là giá trị nội suy tuyến tính trong bucket 0.2–0.3 s nên chỉ là xấp xỉ (ở benchmark 100 user mục 5, Locust đo trực tiếp p95 = 230 ms trong khi histogram cho ~293 ms).
2. **Requests/s theo instance:** 9.27 vs 9.31 req/s, Nginx chia **gần như đều 50/50** (round-robin).
3. **Input tokens/s (1473) > output tokens/s (790)**, gấp ~1.87×, vì prompt của v2 = system prompt + **tài liệu retrieve được** + câu hỏi, còn câu trả lời của mock xấp xỉ một tài liệu. Với RAG, input luôn lớn hơn output. Giá output đắt hơn 4× nên output vẫn chiếm phần lớn chi phí.
4. **`curl http://localhost:8080/metrics` → `404 Not Found`** do Nginx chặn (`location = /metrics { return 404; }`). Lý do: metrics lộ thông tin nội bộ (route, lưu lượng, phiên bản, chi phí) và ai cũng gọi được thì tốn tài nguyên. Ngoài ra scrape qua load balancer mỗi lần sẽ trúng một instance ngẫu nhiên, số liệu nhảy lung tung. Prometheus scrape **từng instance trực tiếp** trong mạng nội bộ Docker nhờ `dns_sd_configs` (`agent:8000/metrics`).
