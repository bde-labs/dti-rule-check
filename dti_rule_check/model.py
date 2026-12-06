import json
import os
from dataclasses import dataclass, field
from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal
from typing import Any, Dict, List, Optional

NL = chr(10)
MAX_BYTES = 1000000
CHECKS = ("student-loan", "short-debts", "rental", "ratios")
KINDS = ("student", "installment", "revolving", "thirty_day", "lease")
STATUSES = ("repayment", "idr", "deferred", "forbearance")
METHODS = ("lease", "schedule_e")
MODES = ("half_up", "down")
ADDBACKS = ("depreciation", "interest", "taxes", "insurance", "hoa", "other_addbacks")
RULES_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "rules.json")
CENT = Decimal("0.01")


class InputError(Exception):
    pass


def q2(value: Decimal) -> Decimal:
    return value.quantize(CENT, rounding=ROUND_HALF_UP)


def fmt(value: Decimal) -> str:
    return format(q2(value), "f")


def rounded(value: Decimal, mode: str, places: int) -> Decimal:
    mode_const = ROUND_HALF_UP if mode == "half_up" else ROUND_DOWN
    return value.quantize(Decimal(1).scaleb(-places), rounding=mode_const)


def load_rules(agency: str) -> Dict[str, Any]:
    with open(RULES_PATH, "r", encoding="utf-8") as fh:
        table = json.load(fh)["agencies"]
    if agency not in table:
        raise InputError("unknown agency")
    return table[agency]


@dataclass
class Debt:
    ident: str
    kind: str
    balance: Decimal
    reported: Decimal
    months_left: int
    status: str
    idr_zero_documented: bool
    recert_before_first_due: bool
    future_payment: Optional[Decimal]
    significant: bool
    paid_down: bool
    late_12m: bool
    payoff_funds_verified: bool


@dataclass
class Year:
    rents: Decimal
    expenses: Decimal
    addbacks: Dict[str, Decimal]
    months: int


@dataclass
class Rental:
    ident: str
    subject: bool
    method: str
    lease_rent: Decimal
    market_rent: Optional[Decimal]
    pitia: Decimal
    experience_months: int
    years: List[Year]


@dataclass
class Stated:
    debt_payments: Dict[str, Decimal] = field(default_factory=dict)
    rental_net: Dict[str, Decimal] = field(default_factory=dict)
    front_pct: Optional[Decimal] = None
    back_pct: Optional[Decimal] = None


@dataclass
class Borrower:
    label: str
    agency: str
    rules: Dict[str, Any]
    income: Decimal
    housing: Decimal
    mode: str
    places: int
    debts: List[Debt]
    rentals: List[Rental]
    stated: Stated


@dataclass
class Finding:
    where: str
    check: str
    severity: str
    message: str
