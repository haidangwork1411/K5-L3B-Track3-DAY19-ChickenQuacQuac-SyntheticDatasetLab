# InvoiceVerify · Lab 19

InvoiceVerify tạo và đối soát hóa đơn giả lập, phát hiện khoản tính sai và đề xuất giá trị cần sửa. Dataset được kiểm tra bằng code.

## Environment và verifier

Environment sinh hóa đơn theo seed ở ba mức Easy, Medium và Hard. Hóa đơn có thể đúng, sai một hoặc nhiều trường, kể cả lỗi bù trừ. Chỉ `line_total`, `subtotal`, `vat_amount` và `grand_total` được tạo lỗi. Ground truth lưu riêng, không gửi cho model.

Tiền là integer VND. Thành tiền sau chiết khấu và VAT được tính, làm tròn `ROUND_HALF_UP` từng dòng bằng `Decimal` rồi mới cộng tổng. Đây là quy tắc giả lập, không phải quy định thuế thực tế.

Verifier kiểm JSON, invoice ID, status và danh sách corrections. Nó trả PASS hoặc FAIL kèm lý do. Pipeline giữ output PASS và lưu output FAIL để kiểm tra.

## Cài đặt và chạy

Cần Python 3.12. Tại thư mục gốc:

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pytest -q -p no:cacheprovider
.venv/bin/python -c 'import json; from src.evaluate import evaluate; print(json.dumps(evaluate("datasets/improved_05c"), ensure_ascii=False, indent=2))'
```

Lệnh cuối tính lại metrics offline, không cần API key. Để sinh dataset mới, sao chép `.env.example` thành `.env`, điền `GEMINI_API_KEY` và kiểm tra Free Tier, quota. Chọn thư mục mới để tránh ghi đè:

```bash
cp -n .env.example .env
.venv/bin/python -m src.generate --count 15 --seed 5000 --difficulty mixed --max-calls 20 --out results/new_run
```

## Kết quả

Model sử dụng là `gemini-3.5-flash-lite` qua Gemini Direct Free Tier. Dataset chính thức nằm tại [`datasets/improved_05c/`](datasets/improved_05c/).

| Run | Generated | Accepted | Rejected | API failure cuối cùng |
|---|---:|---:|---:|---:|
| Smoke, prompt cũ | 3 | 0 | 3 | 0 |
| Baseline, prompt cũ | 30 | 0 | 30 | 0 |
| Calibration 05B | 2 | 2 | 0 | 1; 3 chưa gọi |
| Calibration bổ sung 05C | 4 | 1 | 3 | 0 |
| Final 05C | 15 | 2 | 13 | 0 |

Final có pass rate 13,3%: Easy 1/5, Medium 1/5, Hard 0/5. Các run dùng seed và số mẫu khác nhau nên không đủ cơ sở quy kết mức thay đổi cho riêng prompt. Tổng số lượt API là 58, gồm retry. Kết quả kiểm tra offline: 50/50 test PASS. Baseline và các run khác được lưu tại [`datasets/`](datasets/) và [`results/`](results/).

## Red team và giới hạn

Test đã thử correction thiếu, thừa, trùng, sửa trường nguồn, sai kiểu, JSON lỗi và lỗi dòng bù trừ. Verifier xử lý các ca này như mong đợi. Xem [`tests/test_verifier.py`](tests/test_verifier.py) và [`results/red_team.txt`](results/red_team.txt).

Dataset còn nhỏ và chưa có mẫu Hard được giữ. Model có thể tính sai hoặc sửa trường đã đúng. Một số lượt gặp ServerError 503 và được retry. Dữ liệu giả lập không đại diện đầy đủ hóa đơn thực tế. Project không train hoặc fine-tune model.

## AI usage
Codex audit repository, viết test, red team, phân tích lỗi, tối ưu prompt và tính metrics.

[Rubric](RUBRIC.md) · [Guide Lab 19](guide/index.html) · [Thông tin nhóm](TEAM.md)
