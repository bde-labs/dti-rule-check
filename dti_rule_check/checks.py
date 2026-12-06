from decimal import Decimal
from typing import Dict, List

from .calc import ZERO, other_mode, payment_table, ratios, rental_table
from .model import Borrower, Finding, fmt


def audit(b: Borrower) -> List[Finding]:
    found: List[Finding] = []
    w0 = b.label + "/" if b.label else ""

    def add(where: str, check: str, severity: str, message: str) -> None:
        found.append(Finding(w0 + where, check, severity, message))

    expected: Dict[str, Decimal] = {}
    payments = payment_table(b)
    for d in b.debts:
        options, reason = payments[d.ident]
        stated = b.stated.debt_payments.get(d.ident)
        matched = next((o for o in options if stated == o), None) if stated is not None else None
        expected[d.ident] = matched if matched is not None else options[0]
        if stated is not None and matched is None:
            check = "student-loan" if d.kind == "student" else "short-debts"
            note = "; a 0.00 payment is not accepted here" if stated == 0 else ""
            add(d.ident, check, "error", d.kind + " payment stated " + fmt(stated) + ", expected " + " or ".join(fmt(o) for o in options) + " (" + reason + ")" + note)
    known = set(d.ident for d in b.debts)
    for key in sorted(b.stated.debt_payments):
        if key not in known:
            add(key, "short-debts", "warning", "a payment is stated for an unknown debt id")
    rentals = rental_table(b)
    nets: Dict[str, Decimal] = {}
    for r in b.rentals:
        net, notes = rentals[r.ident]
        nets[r.ident] = net
        for note in notes:
            add(r.ident, "rental", "warning", note)
        stated_net = b.stated.rental_net.get(r.ident)
        if stated_net is not None and stated_net != net:
            add(r.ident, "rental", "error", "net rental stated " + fmt(stated_net) + ", expected " + fmt(net))
    rental_ids = set(r.ident for r in b.rentals)
    for key in sorted(b.stated.rental_net):
        if key not in rental_ids:
            add(key, "rental", "warning", "a net rental amount is stated for an unknown rental id")
    debt_total = sum(expected.values(), ZERO)
    front, back, front_raw, back_raw = ratios(b, debt_total, nets)
    for name, want, raw, stated_pct in (("front", front, front_raw, b.stated.front_pct), ("back", back, back_raw, b.stated.back_pct)):
        if stated_pct is not None and stated_pct != want:
            add(name, "ratios", "error", name + " ratio stated " + str(stated_pct) + ", expected " + str(want) + " (" + b.mode + ", " + str(b.places) + " places)")
        up, down = other_mode(b, raw)
        for limit in b.rules["limits"][name]:
            if (up > Decimal(limit)) != (down > Decimal(limit)):
                add(name, "ratios", "warning", name + " ratio " + str(up) + " (half_up) and " + str(down) + " (down) fall on different sides of the " + limit + " limit")
    return found
