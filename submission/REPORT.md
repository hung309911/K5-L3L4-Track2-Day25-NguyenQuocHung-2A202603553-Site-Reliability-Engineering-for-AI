# Báo cáo Day 25 · SRE cho dịch vụ LLM

Nguyễn Quốc Hưng · MSSV 2A202603553

Máy đo · AMD Ryzen 7 4800H, 8 lõi vật lý, 16 luồng, Windows 11 Home Single Language (build 26300), CPython 3.12.16. Các lượt đo dùng seed 25.

## Phần A · SLI, SLO và baseline

**A1.** SLI khả dụng là tỷ lệ request hợp lệ nhận HTTP 200 trên tổng số request gửi vào gateway. SLO là 99% trong 30 ngày. SLI độ trễ là p95 TTFT của request thành công, với mục tiêu ≤ 800 ms. TTFT đo thời gian từ lúc gateway nhận request tới token đầu, gồm thời gian chờ hàng đợi hoặc retry. TPOT đo thời gian trung bình giữa hai token đầu ra sau token đầu. Giữ riêng hai số giúp phân biệt chậm trước khi bắt đầu trả lời với chậm trong lúc sinh câu trả lời. Theo dõi thêm `good_rate` để thấy tỷ lệ request vừa thành công vừa đạt TTFT, kể cả khi gateway từ chối tải và p95 trên tập thành công vẫn thấp.

**A2.** Có 137 request thành công trên 137 request. Từ [log request](../results/baseline.requests.jsonl), lọc `status == 200`, sắp xếp `ttft_ms` rồi lấy phần tử chỉ số `min(n - 1, int(0.95 * n))` theo quy ước của harness. Phần tử chỉ số 130, đếm từ 0, là 203 ms và khớp [baseline.json](../results/baseline.json). TPOT p95 là 8,58 ms/token. Có 137 span trong [log span](../results/baseline.spans.jsonl). Lượt baseline đạt cả hai mục tiêu trong thời gian đo.

**A3.** Ngân sách lỗi là 1%. Trong 30 ngày có 43.200 phút, tương đương 432 phút mất khả dụng toàn phần nếu lưu lượng đều. Ở 300 request/phút, ngân sách là `43.200 × 300 × 0,01 = 129.600` request lỗi.

## Phần B · Resilience dưới chaos

**B1.** Mỗi ô ghi tỷ lệ thành công / p95 TTFT theo ms / số lượt gọi provider trên một request. Dấu — ở cột độ trễ nghĩa là không có request thành công để tính percentile.

| Thay đổi và số liệu | errors | outage | ratelimit |
|---|---:|---:|---:|
| [Starter](../results/before/chaos.json) | 76,81% / 172 / 1,000 | 0% / — / 1,000 | 85,19% / 187 / 1,000 |
| [Chọn status retry](../results/steps/b1-status/chaos.json) | 76,81% / 171 / 1,000 | 0% / — / 1,000 | 85,19% / 187 / 1,000 |
| [Thêm backoff và full jitter](../results/steps/b2-backoff/chaos.json) | 76,81% / 172 / 1,000 | 0% / — / 1,000 | 85,19% / 188 / 1,000 |
| [Thêm circuit breaker](../results/steps/b3-breaker/chaos.json) | 76,81% / 172 / 1,000 | 0% / — / 0,145 | 85,19% / 188 / 1,000 |
| [Tăng giới hạn lên hai attempt](../results/steps/b4-attempts/chaos.json) | 94,20% / 203 / 1,232 | 0% / — / 0,203 | 85,19% / 172 / 1,000 |
| [Bật fallback](../results/steps/b5-fallback/chaos.json) | 100% / 187 / 1,290 | 100% / 109 / 1,203 | 85,19% / 188 / 1,074 |
| [Policy cuối](../results/chaos.json) | 100% / 188 / 1,290 | 100% / 110 / 1,203 | 85,19% / 188 / 1,074 |

Hai bước đầu vẫn dùng một attempt nên luật retry và full jitter chưa được gọi. Khi mở retry, lần chờ đầu lấy ngẫu nhiên trong 0–25 ms để tản các lần thử lại. Breaker theo từng model mở sau 5 lỗi liên tiếp, chờ 2 giây rồi cho một probe. Riêng breaker giảm amplification của `outage` từ 1,000 xuống 0,145. Bước tăng số attempt đưa tỷ lệ thành công trong `errors` lên 94,20%. Gateway kiểm breaker một lần trước vòng retry của mỗi model. Request đã đi vào vòng lặp vẫn có thể thử lại theo giới hạn của nó. Sau khi bật fallback, [lượt cuối](../results/chaos.json) cho thấy trong `outage`, 69/69 request thành công qua model nhỏ và tổng số lượt gọi provider là 83. Model nhỏ phục hồi khả dụng với đánh đổi về chất lượng câu trả lời.

**B2.** Thử lại `502`, `503` và `504` vì lỗi phản hồi upstream, quá tải tạm thời hoặc timeout có thể hết ở lần kế tiếp. Mỗi model có tối đa hai attempt. Timeout I/O 2 giây giới hạn thời gian socket chờ phản hồi cho một thao tác. Một timeout đã đủ khiến request vượt SLO 800 ms. Với `400`, sửa dữ liệu gửi vào. Với `401`, sửa xác thực. Lặp lại cùng request trong hai trường hợp này chỉ tốn lượt gọi. Khi triển khai cho agent có tool gây tác động, cần khoá idempotency hoặc cơ chế khử trùng lặp trước khi retry một thao tác có thể đã được thực thi.

**B3.** `Retry-After` của mock ít nhất 1 giây, đã vượt SLO TTFT trước khi model bắt đầu trả token. Khi bật thử retry cho `429` trên cùng policy, [lượt đo](../results/steps/b6-retry-429/chaos.json) ghi 90,12% thành công, TTFT p95 1.172 ms, good rate 81,48% và amplification 1,346. Chọn kết thúc retry trong cùng model với `429` để giữ TTFT và good rate. Trong [lượt cuối](../results/chaos.json), 69/81 request thành công, tương đương good rate 85,19%. TTFT p95 giảm còn 188 ms và amplification còn 1,074. Khả dụng ở kịch bản này vẫn thấp hơn SLO 99%. Hai model dùng chung quota input token theo key, nên fallback tức thời có thể lại nhận `429`. Hàm backoff áp dụng header như thời gian chờ tối thiểu nếu bật retry cho mã đó.

## Phần C · Công bằng giữa tenant và load shedding

**C1.** Sáu slot và thời gian phục vụ xấp xỉ 0,403 giây/request cho công suất sơ bộ khoảng 14,9 req/s. Đặt mỗi bucket ở 10 request/giây, burst 12, để một tenant gửi liên tục chỉ sử dụng một phần công suất và để tenant bình thường hấp thụ các cụm request ngắn. Cả ba tenant có thể cùng vượt sức chứa, nên gateway giới hạn khoảng 12 request in-flight, tương ứng khoảng hai lượt sử dụng sáu slot. Gateway frozen đọc và tăng bộ đếm trong hai đoạn lock riêng nên các request đến đồng thời có thể vượt giới hạn trong chốc lát.

**C2.** Trong [starter](../results/before/fairness.json), `shop` có good rate 11,11% và p95 TTFT 10.000 ms. Trong [lượt cuối](../results/fairness.json), các số này là 97,22% và 406 ms. `noisy` tăng good rate từ 5,25% lên 34,43%. [Log lượt cuối](../results/fairness.requests.jsonl) có 194 lượt `noisy` bị chặn sớm bởi bucket với `tenant_rate_limit` và 7 lượt trả 503 với `shed` trên cả hai tenant, gồm 1 lượt của `shop`. Trả 503 sớm giải phóng chỗ cho các request tiếp theo và vẫn được tính là lỗi khả dụng. Số đo thử riêng trước đó cho `shop.good_rate` 94,44% trong [fairness thử](../results/check/fairness.json).

**C3.** Với ba replica, ba bucket cục bộ cho cùng tenant có thể cấp tổng refill tới 30 request/giây và burst tới 36 nếu tải được phân đều. Dùng một key Redis cho mỗi tenant và Lua để cập nhật thời gian, refill, kiểm tra và trừ ngân sách nguyên tử. Trong production, đặt quota input token và output token riêng. Có thể giữ trước ngân sách đầu ra theo giới hạn request rồi điều chỉnh theo số token thực khi kết thúc stream.

## Phần D · Capacity, đầu gối và định luật Little

**D1.** Nguồn số liệu gồm [starter](../results/before/ramp.csv), [policy cuối](../results/ramp.csv) và hai tệp `ramp_meta.json` tương ứng. Bậc đầu dưới ngưỡng good rate 99% vẫn là 16 req/s. Sau bậc này, policy giữ goodput nhờ giới hạn hàng đợi. Ở 28 req/s, policy đạt 16,83/16,83 req/s, bằng 100% goodput đỉnh của lượt đo. Bản starter chỉ đạt 3/17 req/s tại bậc đó.

| Tải đặt (req/s) | 4 | 8 | 12 | 16 | 20 | 24 | 28 |
|---|---:|---:|---:|---:|---:|---:|---:|
| Goodput starter (req/s) | 3,50 | 6,33 | 11,83 | 17,00 | 7,50 | 8,00 | 3,00 |
| Goodput policy cuối (req/s) | 3,50 | 6,33 | 11,83 | 16,83 | 16,17 | 16,67 | 16,83 |

**D2.** Thời gian trung bình từ nhận request tới kết thúc là 402,94 ms trên [baseline](../results/baseline.requests.jsonl). Dùng giá trị này để xấp xỉ thời gian giữ slot ở tải thấp, công suất là `6 / 0,40294 ≈ 14,89 req/s`. Chiều ngược lại, ở bậc đỉnh, `16,83 × 0,40294 ≈ 6,78` request, cùng cỡ với 6 slot. Số đo gateway gồm cả thời gian truyền và chờ. Harness chia tổng số request tốt cho 6 giây phát tải, kể cả khi có request hoàn thành sau khi ngừng phát tải. Hai yếu tố này giải thích vì sao ước lượng và goodput đỉnh có thể lệch nhau.

**D3.** Dùng bậc 12 req/s làm mốc quy hoạch vì `good_rate = 1` và TTFT p95 là 391 ms. Goodput quan sát là 11,83 req/s. Cần `ceil(60 / 11,83) = 6` replica provider, ghép với 6 replica gateway theo cấu hình từng cặp đã đo. Nếu tải chia đều, mỗi cặp nhận khoảng 10 req/s. Giả định workload và độ dài stream tương tự baseline, mỗi provider có đủ slot và quota riêng. Số này là ước lượng sizing. Tách tải gateway khỏi provider và đo lâu hơn sẽ cho phép xác định số gateway tối thiểu và đánh giá SLO 30 ngày.

## Phần E · Cảnh báo, runbook và postmortem

**E1.** Burn rate là tỷ lệ lỗi trong cửa sổ chia cho ngân sách lỗi 1%. Với lưu lượng đều, phần ngân sách tiêu trong cửa sổ dài xấp xỉ `burn_rate × cửa sổ dài / 43.200 phút`. Cả hai cửa sổ phải vượt ngưỡng để phát cảnh báo. Cửa sổ dài lọc đột biến ngắn, cửa sổ ngắn giúp cảnh báo tắt sớm khi dịch vụ hồi phục.

| Luật | Cửa sổ dài / ngắn | Burn rate | Ngân sách ở ngưỡng |
|---|---:|---:|---:|
| `page-fast` | 60 / 5 phút | 14,4 | 2% |
| `page-slow` | 360 / 30 phút | 6 | 5% |
| `ticket-chronic` | 4.320 / 360 phút | 1 | 10% |

[Replay 30 ngày](../results/alerts.json) ghi nhận page cho `fast_burn` sau 34 phút và `slow_burn` sau 273 phút. `chronic` tạo ticket sau 2.200 phút, `blip` không phát page và `noise_pages = 0`. Chi tiêu ngân sách trong replay được cân theo lưu lượng thực của mô phỏng từng phút.

**E2. Runbook cho page nhanh**

1. Nhận page và mở incident. Kiểm tra burn rate ở cả hai cửa sổ, lưu lượng, tỷ lệ lỗi, TTFT p95 và good rate theo tenant. Xác định thời điểm bắt đầu và tra thay đổi triển khai hoặc quota gần nhất.
2. Lọc log theo `tenant`, `status`, `reason`, `model`, `fallback` và `attempts`. Tra span theo `correlation_id`. `provider_503` hoặc `provider_504` lan rộng gợi ý lỗi upstream. `provider_429` gợi ý quota provider. `tenant_rate_limit` và `shed` giúp phát hiện tải cục bộ và nghẽn admission. Kiểm tra amplification để phát hiện retry đang làm tăng tải.
3. Khi model chính lỗi, xác nhận fallback phục vụ được rồi chuyển dần tải sang model nhỏ. Khi một tenant gây quá tải, siết quota tenant đó và hoãn batch. Khi amplification tăng, giảm attempt và theo dõi TTFT. Nếu có thay đổi cấu hình gần thời điểm lỗi, cân nhắc hoàn tác có kiểm soát và xác minh lại cùng các chỉ số.
4. Escalate SRE lead và đội provider nếu nhiều tenant vẫn lỗi, cả hai model suy giảm hoặc burn ngắn vẫn trên ngưỡng sau giảm thiểu. Gửi thời điểm, tỉ lệ lỗi và correlation ID mẫu. Đóng khi burn ngắn hạ bền vững, availability và TTFT trở về vùng bình thường, tải chính ổn định sau khôi phục. Ghi lại tác động và mở việc theo dõi.

**E3. Postmortem mô phỏng · `fast_burn`**

- **Tác động.** Replay đặt tỷ lệ lỗi 25% trong 60 phút. Phần lỗi vượt nền tiêu 4,66% ngân sách khả dụng tháng theo [alerts.json](../results/alerts.json).
- **Timeline.** Sự cố bắt đầu tại phút mô phỏng 7.800. Page đầu tiên xuất hiện ở phút 7.834, sau 34 phút. Khoảng bơm lỗi kết thúc trước phút 7.860.
- **Nguyên nhân giả định.** Một nhóm slot của model chính mất công suất trong giờ tải cao và upstream trả 503. Replay chỉ cung cấp tỷ lệ lỗi, nên giả thuyết này cần được kiểm bằng log theo model và số slot hoạt động.
- **Điều làm tốt.** Page phản ứng với sự cố mạnh và replay không gọi on-call vì đợt nhiễu ngắn. Breaker và fallback có bằng chứng giảm tác động trong bài chaos độc lập.
- **Việc cải thiện.** SRE kiểm tra độ trễ page trong giờ cao điểm và phát lại 30 ngày sau mỗi lần đổi luật. Đội gateway bổ sung dashboard amplification và fallback theo model. Đội nền tảng diễn tập mất model chính, xác nhận công suất fallback và ghi kết quả trước đợt phát hành kế tiếp.

## Ghi chú dùng AI

Codex triển khai policy, điền luật cảnh báo, chạy harness và soạn báo cáo theo yêu cầu. Codex đối chiếu p95 với log request, chạy lại từng thay đổi trong chaos, kiểm hook đồng thời, chạy `lab.py all` và `python -m labkit`. Các tệp kết quả được tạo bởi harness. Phần postmortem được ghi là mô phỏng, với nguyên nhân giả định.
