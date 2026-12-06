import contextlib
import copy
import io
import json
import os
import unittest
from unittest import mock
from decimal import Decimal
from typing import Any, Callable, Dict, List, Optional, Tuple

from dti_rule_check import cli, samples
from dti_rule_check.calc import expected_ratios, payment_table, rental_table
from dti_rule_check.checks import audit
from dti_rule_check.load import load_borrowers
from dti_rule_check.model import Borrower, Finding

HERE = os.path.dirname(os.path.abspath(__file__))
SAMPLES = os.path.join(os.path.dirname(HERE), "samples")
NL = chr(10)
D = Decimal

Raw = Dict[str, Any]


def make(agency: str, change: Optional[Callable[[Raw], None]] = None) -> Borrower:
    raw = samples.base(agency)
    if change is not None:
        change(raw)
    return load_borrowers(json.dumps(raw))[0]


def pay(b: Borrower) -> Dict[str, Decimal]:
    return {k: v[0][0] for k, v in payment_table(b).items()}


def net(b: Borrower) -> Decimal:
    return rental_table(b)["rental1"][0]


def student(**over: Any) -> Callable[[Raw], None]:
    def change(r: Raw) -> None:
        r["debts"][0].update(over)

    return change


def car(**over: Any) -> Callable[[Raw], None]:
    def change(r: Raw) -> None:
        r["debts"][1].update(over)

    return change


def extra(item: Raw) -> Callable[[Raw], None]:
    def change(r: Raw) -> None:
        r["debts"].append(item)

    return change


def rental(**over: Any) -> Callable[[Raw], None]:
    def change(r: Raw) -> None:
        r["rentals"][0].update(over)

    return change


def errors(b: Borrower, check: str, severity: str = "error") -> List[Finding]:
    return [f for f in audit(b) if f.check == check and f.severity == severity]


def run(argv: List[str], data: Optional[Dict[str, bytes]] = None) -> Tuple[int, str, str]:
    out, err = io.StringIO(), io.StringIO()

    def reader(path: str) -> bytes:
        if data is None or path not in data:
            raise OSError(path)
        return data[path]

    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = cli.main(argv, reader if data is not None else None)
    return code, out.getvalue(), err.getvalue()


def run_raw(raw: Any) -> Tuple[int, str, str]:
    return run(["a.json"], {"a.json": json.dumps(raw).encode()})


class StudentTests(unittest.TestCase):
    def test_student_idr_zero_by_agency(self) -> None:
        self.assertEqual(pay(make("fannie"))["student"], D(0))
        self.assertEqual(pay(make("freddie"))["student"], D("300.00"))
        self.assertEqual(pay(make("fha"))["student"], D("300.00"))

    def test_student_fannie_deferred(self) -> None:
        deferred = student(status="deferred", idr_zero_documented=False)
        self.assertEqual(pay(make("fannie", deferred))["student"], D("600.00"))
        both = student(status="deferred", idr_zero_documented=False, future_payment="250.00")
        b = make("fannie", both)
        self.assertEqual(payment_table(b)["student"][0], [D("250.00"), D("600.00")])
        for amount in ("250.00", "600.00"):
            b.stated.debt_payments["student"] = D(amount)
            self.assertEqual(errors(b, "student-loan"), [])

    def test_student_fannie_zero_future_payment_not_accepted(self) -> None:
        for status in ("deferred", "forbearance"):
            zero_future = student(status=status, idr_zero_documented=False, future_payment="0")
            b = make("fannie", zero_future)
            self.assertEqual(payment_table(b)["student"][0], [D("600.00")])
            b.stated.debt_payments["student"] = D(0)
            b.stated.back_pct = D("25.30")
            self.assertEqual(len(errors(b, "student-loan")), 1)
            self.assertEqual(len(errors(b, "ratios")), 1)

    def test_student_freddie_recertification(self) -> None:
        change = student(reported_payment="50.00", recert_before_first_due=True)
        self.assertEqual(pay(make("freddie", change))["student"], D("300.00"))
        below_floor = student(reported_payment="50.00", recert_before_first_due=True, future_payment="100.00")
        self.assertEqual(pay(make("freddie", below_floor))["student"], D("300.00"))
        higher = student(reported_payment="50.00", recert_before_first_due=True, future_payment="400.00")
        self.assertEqual(pay(make("freddie", higher))["student"], D("400.00"))

    def test_student_reported_payment_is_used(self) -> None:
        for agency in ("fannie", "freddie", "fha"):
            self.assertEqual(pay(make(agency, student(reported_payment="410.00")))["student"], D("410.00"))

    def test_student_freddie_zero_error(self) -> None:
        b = make("freddie")
        b.stated.debt_payments["student"] = D(0)
        found = errors(b, "student-loan")
        self.assertEqual(len(found), 1)
        self.assertIn("stated 0.00, expected 300.00", found[0].message)

    def test_student_fannie_zero_needs_document(self) -> None:
        b = make("fannie", student(idr_zero_documented=False))
        b.stated.debt_payments["student"] = D(0)
        self.assertEqual(len(errors(b, "student-loan")), 1)
        documented = make("fannie")
        documented.stated.debt_payments["student"] = D(0)
        self.assertEqual(errors(documented, "student-loan"), [])


class ShortDebtTests(unittest.TestCase):
    def test_car_excluded_for_gse(self) -> None:
        self.assertEqual(pay(make("fannie"))["car"], D(0))
        self.assertEqual(pay(make("freddie"))["car"], D(0))

    def test_gse_significant_car_is_included(self) -> None:
        self.assertEqual(pay(make("fannie", car(significant=True)))["car"], D("450.00"))

    def test_long_installment_is_included(self) -> None:
        self.assertEqual(pay(make("freddie", car(months_left=11)))["car"], D("450.00"))

    def test_fha_car_over_five_percent_is_included(self) -> None:
        self.assertEqual(pay(make("fha"))["car"], D("450.00"))

    def test_fha_car_within_five_percent_is_excluded(self) -> None:
        self.assertEqual(pay(make("fha", car(reported_payment="350.00")))["car"], D(0))

    def test_fha_aggregate_counts_all_short_debts(self) -> None:
        second = extra({"id": "loan2", "kind": "installment", "reported_payment": "100.00", "months_left": 5})
        def change(r: Raw) -> None:
            car(reported_payment="350.00")(r)
            second(r)
        table = pay(make("fha", change))
        self.assertEqual((table["car"], table["loan2"]), (D("350.00"), D("100.00")))

    def test_fha_paid_down_is_included(self) -> None:
        self.assertEqual(pay(make("fha", car(reported_payment="350.00", paid_down=True)))["car"], D("350.00"))

    def test_lease_debt_always_counts(self) -> None:
        item = extra({"id": "carlease", "kind": "lease", "reported_payment": "300.00"})
        for agency in ("fannie", "freddie", "fha"):
            self.assertEqual(pay(make(agency, item))["carlease"], D("300.00"))

    def test_revolving_without_payment_uses_five_percent(self) -> None:
        item = extra({"id": "card2", "kind": "revolving", "balance": "3000.00", "reported_payment": "0.00"})
        for agency in ("fannie", "freddie", "fha"):
            self.assertEqual(pay(make(agency, item))["card2"], D("150.00"))

    def test_thirty_day_by_agency(self) -> None:
        def item(**over: Any) -> Callable[[Raw], None]:
            return extra(dict({"id": "charge", "kind": "thirty_day", "balance": "1200.00"}, **over))

        self.assertEqual(pay(make("fannie", item()))["charge"], D(0))
        self.assertEqual(pay(make("freddie", item()))["charge"], D("1200.00"))
        self.assertEqual(pay(make("freddie", item(payoff_funds_verified=True)))["charge"], D(0))
        self.assertEqual(pay(make("fha", item(late_12m=True)))["charge"], D("60.00"))
        self.assertEqual(pay(make("fha", item()))["charge"], D(0))


class RentalTests(unittest.TestCase):
    def test_lease_method_by_agency(self) -> None:
        self.assertEqual(net(make("fannie")), D("200.00"))
        self.assertEqual(net(make("freddie")), D("200.00"))
        self.assertEqual(net(make("fha")), D("125.00"))

    def test_gse_experience_cap(self) -> None:
        b = make("fannie", rental(experience_months=6))
        self.assertEqual(net(b), D(0))
        self.assertEqual(len(errors(b, "rental", "warning")), 1)
        self.assertEqual(net(make("fha", rental(experience_months=6))), D("125.00"))

    def test_negative_net_goes_to_debts(self) -> None:
        b = make("fannie", rental(lease_rent="1500.00"))
        self.assertEqual(net(b), D("-175.00"))
        self.assertEqual(expected_ratios(b), (D("25.00"), D("28.13")))

    def schedule(self, rents: str, expenses: str, months: int = 12) -> Raw:
        add = {"depreciation": "6000.00", "interest": "5000.00", "taxes": "2000.00", "insurance": "800.00", "hoa": "400.00"}
        return dict({"rents": rents, "expenses": expenses, "months": months}, **add)

    def test_schedule_e_single_year(self) -> None:
        b = make("fannie", rental(method="schedule_e", schedule_e=[self.schedule("24000.00", "20000.00")]))
        self.assertEqual(net(b), D("216.67"))

    def test_schedule_e_fha_two_years_average(self) -> None:
        years = [self.schedule("24000.00", "20000.00"), self.schedule("22000.00", "19800.00")]
        b = make("fha", rental(method="schedule_e", schedule_e=years))
        self.assertEqual(net(b), D("141.67"))

    def test_fha_subject_positive_net_is_income(self) -> None:
        b = make("fha", rental(subject=True, experience_months=0))
        self.assertEqual(net(b), D("125.00"))
        self.assertEqual(expected_ratios(b)[0], D("24.62"))

    def test_disallowed_addback_warns(self) -> None:
        year = dict(self.schedule("24000.00", "20000.00"), other_addbacks="1000.00")
        fha = make("fha", rental(method="schedule_e", schedule_e=[year]))
        self.assertIn("other_addbacks is not an allowed add-back for fha", errors(fha, "rental", "warning")[0].message)
        fannie = make("fannie", rental(method="schedule_e", schedule_e=[year]))
        self.assertEqual(net(fannie), D("300.00"))

    def test_stated_net_error(self) -> None:
        b = make("fannie")
        b.stated.rental_net["rental1"] = D("300.00")
        self.assertEqual([f.message for f in errors(b, "rental")], ["net rental stated 300.00, expected 200.00"])

    def test_audit_computes_rental_table_once(self) -> None:
        def many_rentals(r: Raw) -> None:
            template = copy.deepcopy(r["rentals"][0])
            r["rentals"] = [dict(template, id="rental" + str(i)) for i in range(1, 51)]
            r["stated"] = {}

        b = make("fannie", many_rentals)
        with mock.patch("dti_rule_check.checks.rental_table", wraps=rental_table) as spy:
            self.assertEqual(audit(b), [])
            self.assertEqual(spy.call_count, 1)


class RatioTests(unittest.TestCase):
    def test_ratios_fannie(self) -> None:
        self.assertEqual(expected_ratios(make("fannie")), (D("24.39"), D("25.30")))

    def test_ratios_freddie(self) -> None:
        self.assertEqual(expected_ratios(make("freddie"))[1], D("28.96"))

    def test_ratios_fha_by_rounding_mode(self) -> None:
        self.assertEqual(expected_ratios(make("fha")), (D("24.62"), D("34.77")))
        down = make("fha")
        down.mode = "down"
        self.assertEqual(expected_ratios(down), (D("24.61"), D("34.76")))

    def test_rounding_boundary_warning(self) -> None:
        def change(r: Raw) -> None:
            r["gross_monthly_income"] = "10000.00"
            r["proposed_housing"] = "3100.00"
            r["debts"] = [{"id": "card", "kind": "revolving", "balance": "9000.00", "reported_payment": "1200.50"}]
            r["rentals"] = []

        b = make("fha", change)
        self.assertEqual(expected_ratios(b)[1], D("43.01"))
        found = errors(b, "ratios", "warning")
        self.assertEqual(len(found), 1)
        self.assertIn("43.01 (half_up) and 43.00 (down) fall on different sides of the 43 limit", found[0].message)
        self.assertEqual(errors(make("fannie"), "ratios", "warning"), [])

    def test_stated_ratio_error(self) -> None:
        b = make("fha")
        b.stated.front_pct = D("24.62")
        b.stated.back_pct = D("34.76")
        found = errors(b, "ratios")
        self.assertEqual([f.where for f in found], ["back"])
        self.assertIn("back ratio stated 34.76, expected 34.77", found[0].message)

    def test_ratios_honor_accepted_alternative_student_payment(self) -> None:
        def change(r: Raw) -> None:
            r["gross_monthly_income"] = "8000.00"
            r["proposed_housing"] = "2000.00"
            r["debts"] = [
                {
                    "id": "student",
                    "kind": "student",
                    "balance": "60000.00",
                    "reported_payment": "0.00",
                    "status": "deferred",
                    "future_payment": "250.00",
                }
            ]
            r["rentals"] = []
            r["stated"] = {
                "debt_payments": {"student": "600.00"},
                "front_pct": "25.00",
                "back_pct": "32.50",
            }

        b = make("fannie", change)
        self.assertEqual(audit(b), [])
        b.stated.debt_payments["student"] = D("250.00")
        b.stated.back_pct = D("28.13")
        self.assertEqual(audit(b), [])
        b.stated.debt_payments.pop("student")
        self.assertEqual(audit(b), [])
        b.stated.back_pct = D("32.50")
        found = errors(b, "ratios")
        self.assertEqual(len(found), 1)
        self.assertIn("expected 28.13", found[0].message)


class CliTests(unittest.TestCase):
    def test_valid_samples_exit_0(self) -> None:
        for name in ("valid-fannie", "valid-freddie", "valid-fha"):
            code, out, err = run([os.path.join(SAMPLES, name + ".json")])
            self.assertEqual((code, err), (0, ""))
            self.assertEqual(out, "files: 1, borrowers: 1, errors: 0, warnings: 0" + NL)

    def test_fail_sample_exit_1(self) -> None:
        code, out, err = run([os.path.join(SAMPLES, "fail.json")])
        self.assertEqual((code, err), (1, ""))
        self.assertIn("borrowers: 10, errors: 10, warnings: 1", out)

    def test_samples_match_generator(self) -> None:
        for name in samples.NAMES:
            with open(os.path.join(SAMPLES, name + ".json"), "r", encoding="utf-8") as fh:
                self.assertEqual(fh.read(), samples.text(name))

    def test_invalid_json_exit_2(self) -> None:
        self.assertEqual(run(["a.json"], {"a.json": b"{"}), (2, "", "error: a.json: invalid JSON" + NL))
        for raw_num in (b"1e999999999999999999999999999999", b"1e-999999999999999999999999999999"):
            payload = b'{"gross_monthly_income": ' + raw_num + b"}"
            self.assertEqual(run(["a.json"], {"a.json": payload}), (2, "", "error: a.json: invalid JSON" + NL))

    def test_unknown_agency_exit_2(self) -> None:
        raw = samples.base("usda")
        self.assertEqual(run_raw(raw), (2, "", "error: a.json: unknown agency" + NL))

    def test_negative_balance_exit_2(self) -> None:
        raw = samples.base("fannie")
        raw["debts"][0]["balance"] = "-1.00"
        code, out, err = run_raw(raw)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("debt student.balance must not be negative", err)

    def test_missing_keys_exit_2(self) -> None:
        for key, reason in (("gross_monthly_income", "file is missing gross_monthly_income"), ("rounding", "file is missing rounding"), ("proposed_housing", "file is missing proposed_housing")):
            raw = samples.base("fannie")
            del raw[key]
            self.assertEqual(run_raw(raw)[2], "error: a.json: " + reason + NL)

    def test_other_input_errors_exit_2(self) -> None:
        def broken(change: Callable[[Raw], None]) -> str:
            raw = samples.base("fha")
            change(raw)
            code, out, err = run_raw(raw)
            self.assertEqual((code, out), (2, ""))
            return err

        self.assertIn("unknown value", broken(lambda r: r["debts"][0].update(kind="mortgage")))
        self.assertIn("rounding.mode has an unknown value", broken(lambda r: r["rounding"].update(mode="up")))
        self.assertIn("is missing market_rent", broken(lambda r: r["rentals"][0].pop("market_rent")))
        self.assertIn("duplicate id", broken(lambda r: r["debts"][1].update(id="student")))
        self.assertIn("must be above zero", broken(lambda r: r.update(gross_monthly_income="0")))
        self.assertIn("months_left is not a number", broken(lambda r: r["debts"][1].update(months_left="x")))
        self.assertIn("must be true or false", broken(lambda r: r["debts"][1].update(paid_down="yes")))

    def test_file_errors(self) -> None:
        self.assertEqual(run(["a"], {"a": bytes([255, 254])})[2], "error: a: not valid UTF-8" + NL)
        self.assertEqual(run(["a"], {"a": b"x" * 1000001})[2], "error: a: larger than 1000000 bytes" + NL)
        self.assertEqual(run(["b"], {"a": b"{}"})[2], "error: b: cannot read file" + NL)

    def test_usage_errors(self) -> None:
        for argv in ([], ["--bogus"], [""], ["--json", "--json", "a"]):
            self.assertEqual(run(argv, {"a": b"{}"}), (2, "", "error: expected [--json] FILE..." + NL))

    def test_json_output_and_case_names(self) -> None:
        raw = samples.failing()[:1]
        code, out, err = run(["--json", "a.json"], {"a.json": json.dumps(raw).encode()})
        data = json.loads(out)
        self.assertEqual((code, data["errors"], data["borrowers"], data["files"]), (1, 1, 1, 1))
        self.assertEqual(data["findings"][0]["where"], "student-fannie-zero-undocumented/student")

    def test_output_is_ascii(self) -> None:
        name = "caf" + chr(233) + ".json"
        code, out, err = run([name], {name: json.dumps(samples.failing()[:1]).encode()})
        self.assertTrue(out.isascii())
        self.assertIn("caf?.json:student-fannie-zero-undocumented/student student-loan error:", out)
