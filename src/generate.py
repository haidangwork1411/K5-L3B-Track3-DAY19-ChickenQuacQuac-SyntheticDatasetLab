"""Generate invoice responses with Gemini; use python -m src.generate."""
import argparse
import json
import os
from pathlib import Path
import re
import time

from dotenv import load_dotenv
from google import genai
from google.genai import errors as genai_errors
from google.genai import types
import httpx

from src.environment import make_task
from src.verifier import verify

MODEL = "gemini-3.5-flash-lite"


def make_prompt(invoice):
    return ("Reconcile this synthetic invoice, using these simulation rules (not tax law). "
            "Amounts are integer VND. Rates are decimal fractions: 0.10 means 10%, "
            "0.05 means 5%, and 0 means 0%. Trust quantity, unit_price, discount_rate, "
            "vat_rate, invoice_id and line_id; never correct them.\n"
            "Independently calculate each correct line_total = quantity * unit_price * "
            "(1 - discount_rate), rounded to the nearest integer with ROUND_HALF_UP "
            "(a positive x.5 rounds up). Calculate each line VAT from the correct rounded "
            "line_total * vat_rate and round each line VAT the same way. Correct subtotal "
            "is the sum of correct line totals; correct vat_amount is the sum of rounded "
            "line VAT; correct grand_total = correct subtotal + correct vat_amount. "
            "Never use a displayed computed value to calculate another expected value.\n"
            "Compare every displayed line_total, subtotal, vat_amount and grand_total "
            "to its own calculated value. Create a correction ONLY when actual != expected; "
            "never include a matching field or a field twice. actual must be the displayed "
            "integer and expected the calculated integer. If all fields match, use VALID "
            "and []; otherwise use INVALID and include every differing field exactly once. "
            "Before answering, recheck status, every mismatch and every correction.\n"
            "Return only JSON, no Markdown: exactly {\"invoice_id\":string, "
            "\"status\":\"VALID\" or \"INVALID\", \"corrections\":[{\"field\":string, "
            "\"actual\":integer, \"expected\":integer}]}. For lines use path "
            "lines.<line_id>.line_total. Examples use separate invented invoices:\n"
            "Example A invoice: {\"invoice_id\":\"EX-A\",\"lines\":[{\"line_id\":\"L01\",\"quantity\":2,\"unit_price\":100,\"discount_rate\":\"0.10\",\"vat_rate\":\"0.10\",\"line_total\":180}],\"subtotal\":180,\"vat_amount\":18,\"grand_total\":198}\n"
            "Example A answer: {\"invoice_id\":\"EX-A\",\"status\":\"VALID\",\"corrections\":[]}\n"
            "Example B invoice: {\"invoice_id\":\"EX-B\",\"lines\":[{\"line_id\":\"L01\",\"quantity\":2,\"unit_price\":100,\"discount_rate\":\"0.10\",\"vat_rate\":\"0.10\",\"line_total\":180}],\"subtotal\":181,\"vat_amount\":18,\"grand_total\":198}\n"
            "Example B answer: {\"invoice_id\":\"EX-B\",\"status\":\"INVALID\",\"corrections\":[{\"field\":\"subtotal\",\"actual\":181,\"expected\":180}]}\n"
            "Example C invoice: {\"invoice_id\":\"EX-C\",\"lines\":[{\"line_id\":\"L01\",\"quantity\":2,\"unit_price\":100,\"discount_rate\":\"0.10\",\"vat_rate\":\"0.10\",\"line_total\":190}],\"subtotal\":181,\"vat_amount\":18,\"grand_total\":200}\n"
            "Example C answer: {\"invoice_id\":\"EX-C\",\"status\":\"INVALID\",\"corrections\":[{\"field\":\"lines.L01.line_total\",\"actual\":190,\"expected\":180},{\"field\":\"subtotal\",\"actual\":181,\"expected\":180},{\"field\":\"grand_total\",\"actual\":200,\"expected\":198}]}\n"
            "Now solve this new invoice only.\nInvoice:\n" +
            json.dumps(invoice, ensure_ascii=False, separators=(",", ":")))


def _write_jsonl(handle, item):
    handle.write(json.dumps(item, ensure_ascii=False) + "\n")
    handle.flush()


def _failure(exc):
    code = getattr(exc, "code", None)
    code = code if type(code) is int else None
    transient = isinstance(exc, (genai_errors.ServerError, httpx.NetworkError,
                                  httpx.TimeoutException, ConnectionError, TimeoutError))
    message = getattr(exc, "message", None) if isinstance(exc, genai_errors.APIError) else None
    if isinstance(message, str):
        secret = os.environ.get("GEMINI_API_KEY", "")
        if secret:
            message = message.replace(secret, "[REDACTED]")
        message = re.sub(r'https?://\S+', '[URL]', message)
        message = re.sub(r'(?i)(api[_ -]?key|authorization|bearer|token)\s*[:= ]+\S+', r'\1 [REDACTED]', message)
        message = re.sub(r'[A-Za-z0-9_-]{20,}', '[REDACTED]', message)
        message = message[:300]
    else:
        message = None
    return {"error_type": type(exc).__name__, "status_code": code,
            "message": message, "transient": transient}


def generate(out_dir, plan, model, call_model, delay=6.0, max_calls=None):
    """Write one isolated run; call_model(prompt) makes at most one request."""
    if model != MODEL:
        raise ValueError("Only the approved Gemini model is allowed")
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    names = ("run.json", "raw.jsonl", "accepted.jsonl", "rejected.jsonl", "errors.jsonl", "attempts.jsonl")
    if any((out / name).exists() for name in names):
        raise FileExistsError("Run artifacts already exist; choose a new output directory")
    # Exclusive creation prevents accidental reuse. Empty files are intentional run artifacts.
    with (out / "run.json").open("x", encoding="utf-8") as config:
        json.dump({"model": model, "planned_samples": len(plan),
                   "plan": [{"seed": seed, "difficulty": difficulty} for seed, difficulty in plan],
                   "max_retries": 2, "max_calls": max_calls, "min_interval_seconds": delay,
                   "response_mime_type": "application/json",
                   "prompt_with_empty_invoice": make_prompt({})}, config, indent=2)
    with (out / "raw.jsonl").open("x", encoding="utf-8") as raw, \
         (out / "accepted.jsonl").open("x", encoding="utf-8") as accepted, \
         (out / "rejected.jsonl").open("x", encoding="utf-8") as rejected, \
         (out / "errors.jsonl").open("x", encoding="utf-8") as errors, \
         (out / "attempts.jsonl").open("x", encoding="utf-8") as attempts:
        calls = 0
        for index, (seed, difficulty) in enumerate(plan):
            invoice, truth = make_task(seed, difficulty)
            record = {"sample_id": f"{index + 1:03d}", "seed": seed,
                      "difficulty": difficulty, "model": model, "invoice": invoice,
                      "ground_truth": truth}
            fatal = False
            exhausted = False
            response = None
            failure = None
            for attempt in range(1, 4):
                if max_calls is not None and calls >= max_calls:
                    exhausted = True
                    break
                if calls:
                    time.sleep(max(delay, 2 ** (attempt - 1) if attempt > 1 else 0))
                calls += 1
                try:
                    response = call_model(make_prompt(invoice))
                    if response is None:
                        response = ""
                    if not isinstance(response, str):
                        raise TypeError("response is not text")
                    _write_jsonl(attempts, {"sample_id": record["sample_id"], "attempt": attempt, "result": "response"})
                    break
                except Exception as exc:
                    failure = _failure(exc)
                    _write_jsonl(attempts, {"sample_id": record["sample_id"], "attempt": attempt,
                                             "result": "error", **failure})
                    if not failure["transient"]:
                        fatal = True
                        break
            if response is None:
                if failure:
                    record.update(failure)
                    _write_jsonl(errors, record)
                if fatal or exhausted:
                    break
                continue
            result, reason = verify(response, invoice, truth)
            record.update(raw_output=response, verifier_result=result, verifier_reason=reason)
            _write_jsonl(raw, record)
            _write_jsonl(accepted if result == "PASS" else rejected, record)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--model", default=None)
    parser.add_argument("--count", type=int, required=True)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--difficulty", choices=["easy", "medium", "hard", "mixed"], default="mixed")
    parser.add_argument("--cycle-offset", type=int, choices=[0, 1, 2], default=0)
    parser.add_argument("--max-calls", type=int, required=True)
    parser.add_argument("--out", required=True)
    args = parser.parse_args()
    if args.count < 1 or args.count > 30:
        parser.error("count must be between 1 and 30")
    if args.max_calls < 1 or args.max_calls > 25:
        parser.error("max-calls must be between 1 and 25")
    load_dotenv(override=False)
    model = args.model or os.environ.get("GEMINI_MODEL")
    if model != MODEL or os.environ.get("GEMINI_MODEL") != MODEL:
        parser.error("GEMINI_MODEL and requested model must be gemini-3.5-flash-lite")
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        parser.error("GEMINI_API_KEY is missing")
    levels = ("easy", "medium", "hard") if args.difficulty == "mixed" else (args.difficulty,)
    plan = [(args.seed + i, levels[(i + args.cycle_offset) % len(levels)]) for i in range(args.count)]
    client = genai.Client(api_key=key, http_options=types.HttpOptions(
        timeout=30000, retry_options=types.HttpRetryOptions(attempts=1)))
    try:
        generate(args.out, plan, model,
                 lambda prompt: client.models.generate_content(
                     model=model, contents=prompt,
                     config=types.GenerateContentConfig(response_mime_type="application/json")).text,
                 max_calls=args.max_calls)
    finally:
        client.close()


if __name__ == "__main__":
    main()
