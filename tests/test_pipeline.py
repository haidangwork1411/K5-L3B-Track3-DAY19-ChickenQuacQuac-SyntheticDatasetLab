import json

import pytest
from google.genai import errors as genai_errors

from src.environment import make_task
from src.evaluate import evaluate
from src.generate import MODEL, generate, make_prompt
from src.verifier import verify


def test_prompt_contains_only_public_invoice():
    invoice, truth = make_task(1, "easy")
    prompt = make_prompt(invoice)
    payload = json.loads(prompt.split("\nInvoice:\n", 1)[1])
    assert payload == invoice
    assert "ground_truth" not in prompt and "injection" not in prompt
    assert json.dumps(truth, separators=(",", ":")) not in prompt


def test_few_shot_examples_are_correct_and_distinct_from_current_task():
    invoice, _ = make_task(2000, "easy")
    prompt = make_prompt(invoice)
    lines = prompt.splitlines()
    for name in "ABC":
        example = json.loads(next(line.split(" invoice: ", 1)[1] for line in lines if line.startswith(f"Example {name} invoice: ")))
        answer = json.loads(next(line.split(" answer: ", 1)[1] for line in lines if line.startswith(f"Example {name} answer: ")))
        assert example["invoice_id"] != invoice["invoice_id"]
        expected = {"A": [], "B": [{"field": "subtotal", "actual": 181, "expected": 180}],
                    "C": [{"field": "lines.L01.line_total", "actual": 190, "expected": 180},
                          {"field": "subtotal", "actual": 181, "expected": 180},
                          {"field": "grand_total", "actual": 200, "expected": 198}]}[name]
        truth = {"invoice_id": example["invoice_id"], "status": "INVALID" if expected else "VALID", "corrections": expected}
        assert verify(json.dumps(answer), example, truth)[0] == "PASS"


def test_pipeline_accept_reject_and_offline_evaluation(tmp_path):
    plan = [(1, "easy"), (2, "medium")]
    good = json.dumps(make_task(*plan[0])[1])
    replies = iter([good, "not json"])
    generate(tmp_path, plan, MODEL, lambda _: next(replies), delay=0)
    metrics = evaluate(tmp_path)
    assert metrics["planned_samples"] == 2
    assert (metrics["generated_samples"], metrics["accepted_samples"], metrics["rejected_samples"], metrics["api_failures"]) == (2, 1, 1, 0)
    assert metrics["pass_rate"] == 0.5
    assert metrics["by_difficulty"]["easy"]["accepted"] == 1
    assert metrics["by_difficulty"]["medium"]["rejected"] == 1
    assert sum(metrics["rejection_reasons"].values()) == 1
    raw = [json.loads(line) for line in (tmp_path / "raw.jsonl").read_text().splitlines()]
    assert raw[1]["raw_output"] == "not json"
    assert raw[0]["ground_truth"] == make_task(*plan[0])[1]


def test_api_failure_is_not_rejection_and_stops(tmp_path):
    calls = []
    def fail(prompt):
        calls.append(prompt)
        raise RuntimeError("secret must not be recorded")
    generate(tmp_path, [(1, "easy"), (2, "hard")], MODEL, fail, delay=0)
    metrics = evaluate(tmp_path)
    assert len(calls) == 1
    assert (metrics["generated_samples"], metrics["rejected_samples"], metrics["api_failures"], metrics["unattempted_samples"]) == (0, 0, 1, 1)
    assert metrics["pass_rate"] is None
    assert "secret must not be recorded" not in (tmp_path / "errors.jsonl").read_text()


def test_overwrite_refused(tmp_path):
    generate(tmp_path, [], MODEL, lambda _: "", delay=0)
    original = (tmp_path / "run.json").read_bytes()
    with pytest.raises(FileExistsError):
        generate(tmp_path, [(1, "easy")], MODEL, lambda _: "", delay=0)
    assert (tmp_path / "run.json").read_bytes() == original


def test_recheck_detects_tampering(tmp_path):
    truth = make_task(1, "easy")[1]
    generate(tmp_path, [(1, "easy")], MODEL, lambda _: json.dumps(truth), delay=0)
    (tmp_path / "accepted.jsonl").write_text("")
    with pytest.raises(ValueError, match="accepted/rejected"):
        evaluate(tmp_path)


def test_other_model_rejected(tmp_path):
    with pytest.raises(ValueError, match="approved"):
        generate(tmp_path, [], "another-model", lambda _: "", delay=0)


def test_server_error_retry_then_pass(tmp_path, monkeypatch):
    monkeypatch.setattr('src.generate.time.sleep', lambda _: None)
    monkeypatch.setenv('GEMINI_API_KEY', 'example-secret-value')
    calls = []
    def call(_):
        calls.append(1)
        if len(calls) == 1:
            raise genai_errors.ServerError(503, {'error': {'message': 'Failed key example-secret-value', 'status': 'UNAVAILABLE'}})
        return json.dumps(make_task(1, 'easy')[1])
    generate(tmp_path, [(1, 'easy')], MODEL, call, delay=0, max_calls=3)
    attempts = [json.loads(line) for line in (tmp_path / 'attempts.jsonl').read_text().splitlines()]
    assert len(calls) == 2 and attempts[0]['status_code'] == 503
    assert 'example-secret-value' not in (tmp_path / 'attempts.jsonl').read_text()
    assert evaluate(tmp_path)['accepted_samples'] == 1
    assert evaluate(tmp_path)['api_failures'] == 0


def test_quota_error_stops_without_retry(tmp_path):
    calls = []
    def call(_):
        calls.append(1)
        raise genai_errors.ClientError(429, {'error': {'message': 'Quota exhausted', 'status': 'RESOURCE_EXHAUSTED'}})
    generate(tmp_path, [(1, 'easy'), (2, 'hard')], MODEL, call, delay=0, max_calls=5)
    metrics = evaluate(tmp_path)
    assert len(calls) == 1 and metrics['api_failures'] == 1 and metrics['unattempted_samples'] == 1


def test_transient_failure_continues_and_call_budget_stops(tmp_path, monkeypatch):
    monkeypatch.setattr('src.generate.time.sleep', lambda _: None)
    calls = []
    def call(_):
        calls.append(1)
        raise TimeoutError('do not log this')
    generate(tmp_path, [(1, 'easy'), (2, 'hard'), (3, 'easy')], MODEL, call, delay=0, max_calls=4)
    metrics = evaluate(tmp_path)
    assert len(calls) == 4 and metrics['api_failures'] == 2 and metrics['unattempted_samples'] == 1
