# Team

LAB 19 · Dataset từ environment của bạn. Cách chấm: [RUBRIC.md](RUBRIC.md).

## Thông tin nhóm

- Tên nhóm: ChickenQuacQuac
- Lớp: L3B, Track 3
- Nơi nộp: LMS
- Task nhóm chọn: InvoiceVerify — đối soát và sửa sai lệch hóa đơn giả lập

## Thành viên

| STT | Họ và tên | MSSV | Vai |
| --: | --------- | ---- | --- |
| 1 | Tăng Nguyễn Hải Đăng | 2A202603916 | Phụ trách project cá nhân |
| 2 | | | |
| 3 | | | |

## Cá nhân

## TangNguyenHaiDang-2A202603916

### Phần việc phụ trách

Em chọn đề tài InvoiceVerify, xác định phạm vi và chọn cách triển khai đơn giản. Em phụ trách điều phối project cá nhân qua hai phần environment và dataset.

### Đóng góp cụ thể

Em theo dõi kết quả test và sinh dataset, review báo cáo, quyết định hướng xử lý khi baseline đạt 0/30 và duyệt các quyết định kỹ thuật, tài liệu.

Verifier kiểm status và corrections theo các trường tính toán. Trong một ca red team, hai dòng sai lệch bù trừ +515 và −515 VND nên tổng vẫn đúng. Test gửi câu trả lời `VALID` với corrections rỗng; verifier trả FAIL. Corrections đúng cho hai dòng được chấm PASS.

Codex audit repository,viết test, red team, phân tích lỗi, tối ưu prompt và tính metrics.

### Bằng chứng

Code: `src/environment.py`, `src/verifier.py`, `src/generate.py`, `src/evaluate.py`. Ca red team: `tests/test_verifier.py`, `results/red_team.txt`. Dataset final: `datasets/improved_05c/`; metrics: `datasets/improved_05c/metrics.json`.

Tính lại số liệu offline:

```bash
.venv/bin/python -c 'import json; from src.evaluate import evaluate; print(json.dumps(evaluate("datasets/improved_05c"), ensure_ascii=False, indent=2))'
```
