import json
from decimal import Decimal, DecimalException, InvalidOperation
from typing import Any, Dict, List, Optional

from .model import (
    ADDBACKS,
    KINDS,
    METHODS,
    MODES,
    STATUSES,
    Borrower,
    Debt,
    InputError,
    Rental,
    Stated,
    Year,
    load_rules,
)


def read_text(raw: bytes, limit: int) -> str:
    if len(raw) > limit:
        raise InputError("larger than " + str(limit) + " bytes")
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise InputError("not valid UTF-8")


def obj(value: Any, what: str) -> Dict[str, Any]:
    if not isinstance(value, dict):
        raise InputError(what + " must be an object")
    return value


def need(data: Dict[str, Any], key: str, what: str) -> Any:
    if data.get(key) is None:
        raise InputError(what + " is missing " + key)
    return data[key]


def dec(value: Any, what: str) -> Decimal:
    if isinstance(value, str):
        if value == "" or value.strip() != value or "_" in value or not value.isascii():
            raise InputError(what + " is not a number")
        try:
            value = Decimal(value)
        except InvalidOperation:
            raise InputError(what + " is not a number")
    if isinstance(value, bool) or not isinstance(value, (Decimal, int)):
        raise InputError(what + " must be a number")
    value = Decimal(value)
    if not value.is_finite():
        raise InputError(what + " must be finite")
    if value != 0 and (value.adjusted() > 12 or value.adjusted() < -9):
        raise InputError(what + " is out of range")
    return value


def money(data: Dict[str, Any], key: str, what: str, required: bool = True) -> Decimal:
    if not required and data.get(key) is None:
        return Decimal(0)
    d = dec(need(data, key, what), what + "." + key)
    if d < 0:
        raise InputError(what + "." + key + " must not be negative")
    return d


def whole(data: Dict[str, Any], key: str, what: str, low: int, high: int, required: bool = True) -> int:
    if not required and data.get(key) is None:
        return low
    d = dec(need(data, key, what), what + "." + key)
    if d != d.to_integral_value() or d < low or d > high:
        raise InputError(what + "." + key + " must be a whole number from " + str(low) + " to " + str(high))
    return int(d)


def flag(data: Dict[str, Any], key: str, what: str) -> bool:
    value = data.get(key)
    if value is None:
        return False
    if not isinstance(value, bool):
        raise InputError(what + "." + key + " must be true or false")
    return value


def ident(data: Dict[str, Any], what: str) -> str:
    value = need(data, "id", what)
    if not isinstance(value, str) or value == "" or not value.isascii() or ":" in value or "/" in value or " " in value:
        raise InputError(what + " id must be a plain ASCII string")
    return value


def parse_debt(raw: Any, n: int) -> Debt:
    d = obj(raw, "debt " + str(n))
    name = ident(d, "debt " + str(n))
    what = "debt " + name
    kind = need(d, "kind", what)
    if kind not in KINDS:
        raise InputError(what + ".kind has an unknown value")
    status = d.get("status", "repayment")
    if status not in STATUSES:
        raise InputError(what + ".status has an unknown value")
    reported_needed = kind in ("installment", "lease")
    balance_needed = kind in ("student", "revolving", "thirty_day")
    future = None if d.get("future_payment") is None else money(d, "future_payment", what)
    return Debt(
        name,
        kind,
        money(d, "balance", what, balance_needed),
        money(d, "reported_payment", what, reported_needed),
        whole(d, "months_left", what, 0, 1200, kind == "installment"),
        status,
        flag(d, "idr_zero_documented", what),
        flag(d, "recert_before_first_due", what),
        future,
        flag(d, "significant", what),
        flag(d, "paid_down", what),
        flag(d, "late_12m", what),
        flag(d, "payoff_funds_verified", what),
    )


def parse_rental(raw: Any, n: int, agency: str) -> Rental:
    r = obj(raw, "rental " + str(n))
    name = ident(r, "rental " + str(n))
    what = "rental " + name
    method = need(r, "method", what)
    if method not in METHODS:
        raise InputError(what + ".method has an unknown value")
    subject = flag(r, "subject", what)
    lease = money(r, "lease_rent", what, method == "lease")
    market = None if r.get("market_rent") is None else money(r, "market_rent", what)
    if method == "lease" and agency == "fha" and market is None:
        raise InputError(what + " is missing market_rent")
    years: List[Year] = []
    if method == "schedule_e":
        rows = need(r, "schedule_e", what)
        if not isinstance(rows, list) or not rows or len(rows) > 5:
            raise InputError(what + ".schedule_e must be a list of 1 to 5 years")
        for i, y in enumerate(rows, 1):
            yw = what + " year " + str(i)
            yd = obj(y, yw)
            years.append(Year(money(yd, "rents", yw), money(yd, "expenses", yw), {k: money(yd, k, yw, False) for k in ADDBACKS}, whole(yd, "months", yw, 1, 12)))
    return Rental(name, subject, method, lease, market, money(r, "pitia", what), whole(r, "experience_months", what, 0, 1200, False), years)


def parse_stated(raw: Any) -> Stated:
    s = obj(raw, "stated")
    out = Stated()
    for key, target in (("debt_payments", out.debt_payments), ("rental_net", out.rental_net)):
        if s.get(key) is not None:
            for k, v in obj(s[key], "stated." + key).items():
                d = dec(v, "stated." + key + "." + str(k))
                if key == "debt_payments" and d < 0:
                    raise InputError("stated." + key + "." + str(k) + " must not be negative")
                target[str(k)] = d
    for key in ("front_pct", "back_pct"):
        if s.get(key) is not None:
            setattr(out, key, dec(s[key], "stated." + key))
    return out


def parse_borrower(raw: Any, label: str) -> Borrower:
    b = obj(raw, "file")
    agency = need(b, "agency", "file")
    if not isinstance(agency, str):
        raise InputError("unknown agency")
    rules = load_rules(agency)
    income = money(b, "gross_monthly_income", "file")
    if income == 0:
        raise InputError("file.gross_monthly_income must be above zero")
    rnd = obj(need(b, "rounding", "file"), "rounding")
    mode = need(rnd, "mode", "rounding")
    if mode not in MODES:
        raise InputError("rounding.mode has an unknown value")
    debts_raw = b.get("debts") if b.get("debts") is not None else []
    rentals_raw = b.get("rentals") if b.get("rentals") is not None else []
    if not isinstance(debts_raw, list) or not isinstance(rentals_raw, list):
        raise InputError("debts and rentals must be lists")
    debts = [parse_debt(d, n) for n, d in enumerate(debts_raw, 1)]
    rentals = [parse_rental(r, n, agency) for n, r in enumerate(rentals_raw, 1)]
    ids = [d.ident for d in debts] + ["rental:" + r.ident for r in rentals]
    if len(set(ids)) != len(ids):
        raise InputError("duplicate id")
    stated = parse_stated(b["stated"]) if b.get("stated") is not None else Stated()
    return Borrower(label, agency, rules, income, money(b, "proposed_housing", "file"), mode, whole(rnd, "places", "rounding", 0, 4), debts, rentals, stated)


def load_borrowers(text: str) -> List[Borrower]:
    try:
        data = json.loads(text, parse_float=Decimal)
    except (ValueError, RecursionError, DecimalException):
        raise InputError("invalid JSON")
    if isinstance(data, list):
        if not data:
            raise InputError("file must hold an object or a non-empty list of objects")
        out: List[Borrower] = []
        for n, item in enumerate(data, 1):
            label = obj(item, "case " + str(n)).get("case")
            if label is not None and (not isinstance(label, str) or label == "" or not label.isascii() or "/" in label):
                raise InputError("case must be a plain ASCII string")
            out.append(parse_borrower(item, label or "case-" + str(n)))
        return out
    return [parse_borrower(data, "")]
