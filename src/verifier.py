"""Deterministic, strict verification of model JSON against private ground truth."""

import json


def _object_without_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key}")
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError(f"non-finite number: {value}")


def verify(output, invoice, ground_truth):
    """Return (PASS/FAIL, reason); output must be a JSON string, not a dict."""
    if not isinstance(output, str):
        return "FAIL", "output must be a JSON string"
    try:
        response = json.loads(output, object_pairs_hook=_object_without_duplicates,
                              parse_constant=_reject_constant)
    except (ValueError, RecursionError) as exc:
        return "FAIL", f"invalid JSON: {exc}"
    if not isinstance(response, dict) or set(response) != {"invoice_id", "status", "corrections"}:
        return "FAIL", "expected exactly invoice_id, status, corrections"
    if not isinstance(response["invoice_id"], str) or response["invoice_id"] != invoice["invoice_id"]:
        return "FAIL", "invoice_id does not match"
    if not isinstance(response["status"], str) or response["status"] not in ("VALID", "INVALID"):
        return "FAIL", "status must be VALID or INVALID"
    if response["status"] != ground_truth["status"]:
        return "FAIL", "status does not match ground truth"
    if not isinstance(response["corrections"], list):
        return "FAIL", "corrections must be a list"

    allowed = {"subtotal", "vat_amount", "grand_total"}
    allowed.update(f"lines.{line['line_id']}.line_total" for line in invoice["lines"])
    expected = {item["field"]: item for item in ground_truth["corrections"]}
    seen = set()
    for item in response["corrections"]:
        if not isinstance(item, dict) or set(item) != {"field", "actual", "expected"}:
            return "FAIL", "correction must have exactly field, actual, expected"
        field = item["field"]
        if not isinstance(field, str) or field not in allowed:
            return "FAIL", "correction field is not allowed"
        if field in seen:
            return "FAIL", f"duplicate correction: {field}"
        seen.add(field)
        if type(item["actual"]) is not int or type(item["expected"]) is not int:
            return "FAIL", f"amounts must be integers: {field}"
        if field not in expected:
            return "FAIL", f"extra correction: {field}"
        if item != expected[field]:
            return "FAIL", f"incorrect actual or expected: {field}"
    missing = set(expected) - seen
    if missing:
        return "FAIL", f"missing corrections: {', '.join(sorted(missing))}"
    return "PASS", "all fields and corrections match"
