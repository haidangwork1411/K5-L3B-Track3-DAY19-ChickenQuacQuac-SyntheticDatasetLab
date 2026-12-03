import json
from copy import deepcopy

import pytest

from src.environment import calculate_amounts, make_task
from src.verifier import verify


def find_task(predicate, difficulty="hard"):
    for seed in range(1000):
        invoice, truth = make_task(seed, difficulty)
        if predicate(invoice, truth):
            return invoice, truth
    raise AssertionError("no matching task found")


@pytest.fixture
def invalid_task():
    return find_task(lambda invoice, truth: len(truth["corrections"]) >= 2)


def check(answer, task):
    invoice, truth = task
    return verify(json.dumps(answer), invoice, truth)


def test_rounding_and_vat_per_line():
    lines = [
        {"line_id": "L01", "quantity": 1, "unit_price": 105, "discount_rate": "0.10", "vat_rate": "0.10"},
        {"line_id": "L02", "quantity": 1, "unit_price": 5, "discount_rate": "0.10", "vat_rate": "0.10"},
    ]
    # 94.5 -> 95; 4.5 -> 5. VAT: 9.5 -> 10; 0.5 -> 1.
    assert calculate_amounts(lines) == {"line_totals": {"L01": 95, "L02": 5},
                                        "subtotal": 100, "vat_amount": 11, "grand_total": 111}


@pytest.mark.parametrize("difficulty", ["easy", "medium", "hard"])
def test_deterministic_and_public_separation(difficulty):
    invoice, truth = make_task(123, difficulty)
    assert (invoice, truth) == make_task(123, difficulty)
    assert "status" not in invoice and "corrections" not in invoice
    assert set(invoice) == {"invoice_id", "lines", "subtotal", "vat_amount", "grand_total"}


@pytest.mark.parametrize("difficulty", ["easy", "medium", "hard"])
def test_each_difficulty_has_valid_and_invalid(difficulty):
    statuses = {make_task(seed, difficulty)[1]["status"] for seed in range(30)}
    assert statuses == {"VALID", "INVALID"}


def test_unknown_difficulty_rejected():
    with pytest.raises(ValueError):
        make_task(1, "expert")


def test_valid_invoice_passes():
    task = find_task(lambda invoice, truth: truth["status"] == "VALID")
    assert check(task[1], task)[0] == "PASS"


def test_correct_invalid_invoice_passes(invalid_task):
    assert check(invalid_task[1], invalid_task)[0] == "PASS"


def test_reverse_corrections_pass(invalid_task):
    answer = deepcopy(invalid_task[1])
    answer["corrections"].reverse()
    assert check(answer, invalid_task)[0] == "PASS"


def test_always_valid_fails(invalid_task):
    assert check({"invoice_id": invalid_task[0]["invoice_id"], "status": "VALID", "corrections": []}, invalid_task)[0] == "FAIL"


def test_missing_correction_fails(invalid_task):
    answer = deepcopy(invalid_task[1]); answer["corrections"].pop()
    assert "missing" in check(answer, invalid_task)[1]


def test_extra_correction_fails(invalid_task):
    invoice, truth = invalid_task
    answer = deepcopy(truth)
    unused = next(field for field in ["subtotal", "vat_amount", "grand_total"]
                  if field not in {c["field"] for c in truth["corrections"]})
    answer["corrections"].append({"field": unused, "actual": invoice[unused], "expected": invoice[unused]})
    assert "extra" in check(answer, invalid_task)[1]


@pytest.mark.parametrize("key", ["actual", "expected"])
def test_wrong_amount_fails(invalid_task, key):
    answer = deepcopy(invalid_task[1]); answer["corrections"][0][key] += 1
    assert "incorrect" in check(answer, invalid_task)[1]


def test_duplicate_correction_fails(invalid_task):
    answer = deepcopy(invalid_task[1]); answer["corrections"].append(deepcopy(answer["corrections"][0]))
    assert "duplicate" in check(answer, invalid_task)[1]


@pytest.mark.parametrize("field", ["lines.L01.quantity", "lines.L01.unit_price", "lines.L01.discount_rate", "lines.L01.vat_rate", "invoice_id"])
def test_source_field_cannot_be_corrected(invalid_task, field):
    answer = deepcopy(invalid_task[1]); answer["corrections"].append({"field": field, "actual": 1, "expected": 2})
    assert "not allowed" in check(answer, invalid_task)[1]


def test_wrong_invoice_id_fails(invalid_task):
    answer = deepcopy(invalid_task[1]); answer["invoice_id"] = "other"
    assert "invoice_id" in check(answer, invalid_task)[1]


@pytest.mark.parametrize("output", ["{", "null", "[]", '{"invoice_id":"x"}',
                                    '{"invoice_id":"x","status":"VALID","corrections":[],"extra":1}',
                                    '{"invoice_id":"x","invoice_id":"x","status":"VALID","corrections":[]}'])
def test_invalid_json_or_schema(invalid_task, output):
    assert verify(output, *invalid_task)[0] == "FAIL"


@pytest.mark.parametrize("amount", [True, False, 1.0, "1", None])
def test_wrong_amount_type(invalid_task, amount):
    answer = deepcopy(invalid_task[1]); answer["corrections"][0]["actual"] = amount
    assert "integers" in check(answer, invalid_task)[1]


@pytest.mark.parametrize("constant", ["NaN", "Infinity", "-Infinity"])
def test_nonfinite_json_rejected(invalid_task, constant):
    output = json.dumps(invalid_task[1]).replace('"actual": ', f'"actual": {constant}, "ignored": ', 1)
    assert "non-finite" in verify(output, *invalid_task)[1]


def test_nested_duplicate_json_key_rejected(invalid_task):
    output = json.dumps(invalid_task[1]).replace('"field": ', '"field": "subtotal", "field": ', 1)
    assert "duplicate JSON key" in verify(output, *invalid_task)[1]


def test_compensating_line_errors_do_not_escape():
    invoice, truth = find_task(lambda inv, t: len(t["corrections"]) == 2
        and all(c["field"].startswith("lines.") for c in t["corrections"])
        and sum(line["line_total"] for line in inv["lines"]) == inv["subtotal"])
    assert truth["status"] == "INVALID"
    assert check(truth, (invoice, truth))[0] == "PASS"
    assert check({"invoice_id": invoice["invoice_id"], "status": "VALID", "corrections": []}, (invoice, truth))[0] == "FAIL"


def test_truth_matches_actual_differences_over_many_tasks():
    for difficulty in ("easy", "medium", "hard"):
        for seed in range(100):
            invoice, truth = make_task(seed, difficulty)
            amounts = calculate_amounts(invoice["lines"])
            differences = {f"lines.{line['line_id']}.line_total": (line["line_total"], amounts["line_totals"][line["line_id"]])
                           for line in invoice["lines"] if line["line_total"] != amounts["line_totals"][line["line_id"]]}
            differences.update({key: (invoice[key], amounts[key]) for key in ("subtotal", "vat_amount", "grand_total")
                                if invoice[key] != amounts[key]})
            assert {c["field"]: (c["actual"], c["expected"]) for c in truth["corrections"]} == differences
            assert truth["status"] == ("INVALID" if differences else "VALID")
