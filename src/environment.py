"""Synthetic invoice tasks. The rounding rules are project rules, not tax advice."""

from copy import deepcopy
from decimal import Decimal, ROUND_HALF_UP
import random


DIFFICULTIES = {
    "easy": (1, 2),
    "medium": (2, 4),
    "hard": (3, 6),
}


def _round_money(value):
    return int(value.quantize(Decimal("1"), rounding=ROUND_HALF_UP))


def calculate_amounts(lines):
    """Calculate independently rounded line and VAT amounts from trusted fields."""
    totals = {}
    subtotal = vat_amount = 0
    for line in lines:
        total = _round_money(
            Decimal(line["quantity"]) * Decimal(line["unit_price"])
            * (Decimal(1) - Decimal(str(line["discount_rate"])))
        )
        vat = _round_money(Decimal(total) * Decimal(str(line["vat_rate"])))
        totals[line["line_id"]] = total
        subtotal += total
        vat_amount += vat
    return {"line_totals": totals, "subtotal": subtotal,
            "vat_amount": vat_amount, "grand_total": subtotal + vat_amount}


def make_task(seed, difficulty):
    """Return (public invoice, private ground truth) deterministically for a seed."""
    difficulty = difficulty.lower()
    if difficulty not in DIFFICULTIES:
        raise ValueError("difficulty must be easy, medium, or hard")
    rng = random.Random(seed)
    low, high = DIFFICULTIES[difficulty]
    lines = [{"line_id": f"L{i:02d}", "quantity": rng.randint(1, 8),
              "unit_price": rng.randint(1_000, 250_000),
              "discount_rate": rng.choice(["0", "0.05", "0.10", "0.15"]),
              "vat_rate": rng.choice(["0", "0.05", "0.08", "0.10"])}
             for i in range(1, rng.randint(low, high) + 1)]
    amounts = calculate_amounts(lines)
    for line in lines:
        line["line_total"] = amounts["line_totals"][line["line_id"]]
    invoice = {"invoice_id": f"INV-{rng.getrandbits(64):016X}", "lines": lines,
               "subtotal": amounts["subtotal"], "vat_amount": amounts["vat_amount"],
               "grand_total": amounts["grand_total"]}
    correct = deepcopy(invoice)

    # Every difficulty can generate valid or invalid invoices. Hard can also
    # produce compensating line errors while leaving all totals unchanged.
    mode = rng.choice(["valid", "single", "multiple", "compensating"]
                      if difficulty == "hard" else ["valid", "single", "multiple"])
    if mode == "compensating":
        delta = rng.randint(1, min(1000, invoice["lines"][1]["line_total"]))
        invoice["lines"][0]["line_total"] += delta
        invoice["lines"][1]["line_total"] -= delta
    elif mode != "valid":
        fields = [(line, "line_total") for line in invoice["lines"]]
        fields += [(invoice, key) for key in ("subtotal", "vat_amount", "grand_total")]
        count = 1 if mode == "single" else rng.randint(2, min(len(fields), 4))
        for obj, key in rng.sample(fields, count):
            obj[key] += rng.randint(1, 1000)

    corrections = []
    for actual_line, expected_line in zip(invoice["lines"], correct["lines"]):
        if actual_line["line_total"] != expected_line["line_total"]:
            corrections.append({"field": f"lines.{actual_line['line_id']}.line_total",
                                "actual": actual_line["line_total"],
                                "expected": expected_line["line_total"]})
    for key in ("subtotal", "vat_amount", "grand_total"):
        if invoice[key] != correct[key]:
            corrections.append({"field": key, "actual": invoice[key], "expected": correct[key]})
    truth = {"invoice_id": invoice["invoice_id"],
             "status": "INVALID" if corrections else "VALID", "corrections": corrections}
    return invoice, truth
