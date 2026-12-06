import copy
import json
import sys
from typing import Any, Callable, Dict, List, Optional, Tuple

from .calc import expected_ratios, payment_table, rental_table
from .load import load_borrowers
from .model import NL, fmt

Raw = Dict[str, Any]
NAMES = ("valid-fannie", "valid-freddie", "valid-fha", "fail")


def base(agency: str) -> Raw:
    return {
        "agency": agency,
        "gross_monthly_income": "8000.00",
        "proposed_housing": "2000.00",
        "rounding": {"mode": "half_up", "places": 2},
        "debts": [
            {"id": "student", "kind": "student", "balance": "60000.00", "reported_payment": "0.00", "status": "idr", "idr_zero_documented": True},
            {"id": "car", "kind": "installment", "balance": "3600.00", "reported_payment": "450.00", "months_left": 8},
            {"id": "card", "kind": "revolving", "balance": "2000.00", "reported_payment": "75.00"},
        ],
        "rentals": [{"id": "rental1", "method": "lease", "lease_rent": "2000.00", "market_rent": "1900.00", "pitia": "1300.00", "experience_months": 24}],
    }


def with_stated(raw: Raw) -> Raw:
    out = copy.deepcopy(raw)
    out.pop("stated", None)
    b = load_borrowers(json.dumps(out))[0]
    front, back = expected_ratios(b)
    out["stated"] = {
        "debt_payments": {k: fmt(v[0][0]) for k, v in payment_table(b).items()},
        "rental_net": {k: fmt(v[0]) for k, v in rental_table(b).items()},
        "front_pct": str(front),
        "back_pct": str(back),
    }
    return out


def case(agency: str, change: Optional[Callable[[Raw], None]] = None, patch: Optional[Dict[str, Any]] = None) -> Raw:
    raw = base(agency)
    if change is not None:
        change(raw)
    out = with_stated(raw)
    for key, value in (patch or {}).items():
        if key in ("debt_payments", "rental_net"):
            out["stated"][key].update(value)
        else:
            out["stated"][key] = value
    return out


def failing() -> List[Raw]:
    def undocumented(r: Raw) -> None:
        r["debts"][0]["idr_zero_documented"] = False

    def card_no_payment(r: Raw) -> None:
        r["debts"][2] = {"id": "card", "kind": "revolving", "balance": "3000.00", "reported_payment": "0.00"}

    def thirty(r: Raw) -> None:
        r["debts"].append({"id": "charge", "kind": "thirty_day", "balance": "1200.00"})

    def six_months(r: Raw) -> None:
        r["rentals"][0]["experience_months"] = 6

    items: List[Tuple[str, Raw]] = [
        ("student-fannie-zero-undocumented", case("fannie", undocumented, {"debt_payments": {"student": "0.00"}})),
        ("student-freddie-zero", case("freddie", None, {"debt_payments": {"student": "0.00"}})),
        ("student-fha-wrong", case("fha", None, {"debt_payments": {"student": "250.00"}})),
        ("short-fha-car-excluded", case("fha", None, {"debt_payments": {"car": "0.00"}})),
        ("short-revolving-no-payment", case("fannie", card_no_payment, {"debt_payments": {"card": "0.00"}})),
        ("short-freddie-thirty-day", case("freddie", thirty, {"debt_payments": {"charge": "0.00"}})),
        ("rental-lease-wrong", case("fannie", None, {"rental_net": {"rental1": "300.00"}})),
        ("rental-experience", case("freddie", six_months, {"rental_net": {"rental1": "200.00"}})),
        ("ratios-front", case("fannie", None, {"front_pct": "20.00"})),
        ("ratios-back", case("fha", None, {"back_pct": "34.76"})),
    ]
    out = []
    for name, raw in items:
        item = copy.deepcopy(raw)
        item["case"] = name
        out.append(item)
    return out


def text(name: str) -> str:
    data: Any = failing() if name == "fail" else case(name.split("-")[1])
    return json.dumps(data, separators=(",", ":")) + NL


def main(argv: List[str]) -> int:
    if len(argv) != 1 or argv[0] not in NAMES:
        sys.stderr.write("error: expected one of " + ", ".join(NAMES) + NL)
        return 2
    sys.stdout.write(text(argv[0]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
