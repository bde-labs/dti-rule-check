from decimal import Decimal
from typing import Any, Dict, List, Optional, Tuple

from .model import Borrower, Debt, Rental, fmt, q2, rounded

ZERO = Decimal(0)


def pct_text(value: Decimal) -> str:
    return format((value * 100).normalize(), "f")


def student_options(rules: Dict[str, Any], d: Debt) -> Tuple[List[Decimal], str]:
    pct = Decimal(rules["student_pct"])
    floor = q2(d.balance * pct)
    if rules["student_recert_rule"] and d.recert_before_first_due:
        want = max(d.reported, floor)
        if d.future_payment is not None:
            want = max(want, d.future_payment)
        return [want], "recertification before the first due date"
    if d.reported > 0:
        return [d.reported], "reported payment"
    if rules["student_zero_allowed"] and d.status == "idr" and d.idr_zero_documented:
        return [ZERO], "income-driven plan documented at 0.00"
    if rules["student_amortizing_ok"] and d.future_payment is not None and d.future_payment > 0 and d.status in ("deferred", "forbearance"):
        return [d.future_payment, floor], "documented amortizing payment or " + pct_text(pct) + " percent of the balance"
    return [floor], pct_text(pct) + " percent of the balance"


def short_debts(b: Borrower) -> Dict[str, Tuple[Decimal, str]]:
    rules = b.rules
    limit = int(rules["installment_months"])
    out: Dict[str, Tuple[Decimal, str]] = {}
    short = [d for d in b.debts if d.kind == "installment" and d.months_left <= limit and not d.paid_down]
    total = sum((d.reported for d in short), ZERO)
    cap = b.income * Decimal(rules["aggregate_pct"]) if rules["aggregate_pct"] is not None else ZERO
    for d in b.debts:
        if d.kind == "installment":
            if d.months_left > limit:
                out[d.ident] = (d.reported, "more than " + str(limit) + " payments left")
            elif rules["installment_rule"] == "significant":
                out[d.ident] = (d.reported, "significant") if d.significant else (ZERO, "excluded, " + str(d.months_left) + " payments left")
            elif d.paid_down:
                out[d.ident] = (d.reported, "paid down, so it counts")
            elif total <= cap:
                out[d.ident] = (ZERO, "excluded, short debts total " + fmt(total) + " within " + fmt(cap))
            else:
                out[d.ident] = (d.reported, "short debts total " + fmt(total) + " over " + fmt(cap))
        elif d.kind == "lease":
            out[d.ident] = (d.reported, "lease payments always count")
        elif d.kind == "revolving":
            pct = Decimal(rules["revolving_pct"])
            out[d.ident] = (d.reported, "reported payment") if d.reported > 0 else (q2(d.balance * pct), pct_text(pct) + " percent of the balance")
        elif d.kind == "thirty_day":
            mode = rules["thirty_day"]
            if mode == "exclude":
                out[d.ident] = (ZERO, "30-day charge accounts are excluded")
            elif mode == "full_balance":
                out[d.ident] = (ZERO, "payoff funds verified") if d.payoff_funds_verified else (d.balance, "full balance")
            else:
                pct = Decimal(rules["thirty_day_pct"])
                out[d.ident] = (q2(d.balance * pct), pct_text(pct) + " percent of the balance after a late payment") if d.late_12m else (ZERO, "paid monthly for 12 months")
    return out


def rental_net(b: Borrower, r: Rental) -> Tuple[Decimal, List[str]]:
    rules = b.rules
    notes: List[str] = []
    if r.method == "lease":
        base = r.lease_rent
        if rules["rent_basis"] == "lesser" and r.market_rent is not None:
            base = min(base, r.market_rent)
        monthly = base * Decimal(rules["lease_factor"])
    else:
        total = ZERO
        months = 0
        for y in r.years:
            total += y.rents - y.expenses
            for k, v in y.addbacks.items():
                if k in rules["addbacks"]:
                    total += v
                elif v != 0:
                    notes.append(k + " is not an allowed add-back for " + b.agency)
            months += y.months
        monthly = total / months
    net = q2(monthly - r.pitia)
    cap = rules["experience_months"]
    if cap is not None and not r.subject and net > 0 and r.experience_months < int(cap):
        net = ZERO
        notes.append("less than " + str(cap) + " months of experience, so the surplus is not income")
    return net, notes


def ratios(b: Borrower, debt_total: Decimal, nets: Dict[str, Decimal]) -> Tuple[Decimal, Decimal, Decimal, Decimal]:
    positive = sum((n for n in nets.values() if n > 0), ZERO)
    negative = sum((-nets[r.ident] for r in b.rentals if nets[r.ident] < 0 and not r.subject), ZERO)
    income = b.income + positive
    front = b.housing / income * 100
    back = (b.housing + debt_total + negative) / income * 100
    return rounded(front, b.mode, b.places), rounded(back, b.mode, b.places), front, back


def other_mode(b: Borrower, value: Decimal) -> Tuple[Decimal, Decimal]:
    return rounded(value, "half_up", b.places), rounded(value, "down", b.places)


def payment_table(b: Borrower) -> Dict[str, Tuple[List[Decimal], str]]:
    shorts = short_debts(b)
    out: Dict[str, Tuple[List[Decimal], str]] = {}
    for d in b.debts:
        if d.kind == "student":
            out[d.ident] = student_options(b.rules, d)
        else:
            out[d.ident] = ([shorts[d.ident][0]], shorts[d.ident][1])
    return out


def rental_table(b: Borrower) -> Dict[str, Tuple[Decimal, List[str]]]:
    return {r.ident: rental_net(b, r) for r in b.rentals}


def expected_ratios(b: Borrower) -> Tuple[Decimal, Decimal]:
    table = payment_table(b)
    nets = {k: v[0] for k, v in rental_table(b).items()}
    front, back = ratios(b, sum((v[0][0] for v in table.values()), ZERO), nets)[:2]
    return front, back
