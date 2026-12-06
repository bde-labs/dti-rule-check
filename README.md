# dti-rule-check

Recheck made-up borrower files for front-end and back-end ratios under one declared agency.

[![Checks](https://github.com/bde-labs/dti-rule-check/actions/workflows/checks.yml/badge.svg)](https://github.com/bde-labs/dti-rule-check/actions/workflows/checks.yml) ![Python 3.9+](https://img.shields.io/badge/python-3.9%2B-blue) ![Zero Dependencies](https://img.shields.io/badge/dependencies-none-brightgreen) ![MIT License](https://img.shields.io/badge/license-MIT-green)

## Quickstart

Run directly with `uvx` or install with `pipx` (Python 3.9+, zero dependencies):

```sh
# Run without installing on your own files
uvx --from git+https://github.com/bde-labs/dti-rule-check dti-rule-check path/to/borrower.json

# Or install as a CLI command
pipx install git+https://github.com/bde-labs/dti-rule-check
dti-rule-check path/to/borrower.json

# Or clone the repository and run on a bundled sample
git clone https://github.com/bde-labs/dti-rule-check.git && cd dti-rule-check
python3 -B -m dti_rule_check samples/valid-fannie.json
```

The bundled Fannie sample exits 0:

```
files: 1, borrowers: 1, errors: 0, warnings: 0
```

An offline checker for made-up mortgage borrower files. It reads the borrower's income, proposed housing payment, debts and rental properties, plus the numbers a lender's worksheet says it used, and recomputes them under one declared agency: Fannie Mae, Freddie Mac or FHA. It only reads files.

This is an engineering demo on made-up data. It is not credit, legal or underwriting advice. DU, LPA and TOTAL results are not modeled. Judgment calls (Fannie "significantly affects", market-rent support, documentation sufficiency) are declared input flags, not decided by the tool. The rule numbers in `dti_rule_check/rules.json` are short labels with section citations, not copied Guide text.

## Run

```
python3 -B -m dti_rule_check [--json] FILE...
bash check
```

A file is JSON: one borrower or a non-empty list of borrowers, each with an optional `"case"` name.

- `agency` (`fannie`, `freddie`, `fha`), `gross_monthly_income` (above zero), `proposed_housing`, `rounding` (`mode` `half_up` or `down`, and `places` 0 to 4), optional `debts`, `rentals` and `stated`.
- debt: `id`, `kind` (`student`, `installment`, `revolving`, `thirty_day`, `lease`), `balance`, `reported_payment`, `months_left`, `status` (`repayment`, `idr`, `deferred`, `forbearance`) and the flags `idr_zero_documented`, `recert_before_first_due`, `significant`, `paid_down`, `late_12m`, `payoff_funds_verified` and the amount `future_payment`; only the keys a kind needs are required.
- rental: `id`, `subject`, `method` (`lease` or `schedule_e`), `lease_rent`, `market_rent` (required for FHA), `pitia`, `experience_months` and `schedule_e` years (`rents`, `expenses`, `months` and the add-backs `depreciation`, `interest`, `taxes`, `insurance`, `hoa`, `other_addbacks`).
- `stated`: `debt_payments` and `rental_net` (by id), `front_pct`, `back_pct`.

Output: `<file>:<where> <check-id> <severity>: <message>` per finding (`where` is the debt or rental id, or `front` or `back`, with `<case>/` in front for list files), then a totals line. Exit 0: no `error`. Exit 1: an `error`. Exit 2: invalid input (one `error:` line on stderr and nothing on stdout).

## Checks

- `student-loan`: the agency's payment for each student loan: the reported payment when above zero; otherwise 0.00 only for Fannie with a documented income-driven plan, else a percentage of the balance (Fannie 1 percent or a documented amortizing payment for deferred loans; Freddie and FHA 0.5 percent, never 0.00). Freddie with a recertification before the first due date uses the larger of the reported payment and 0.5 percent, or a higher documented future payment.
- `short-debts`: installment debts with 10 or fewer payments left are excluded under Fannie and Freddie unless `significant`; under FHA they are excluded only while the short debts together stay within 5 percent of gross monthly income and none is `paid_down`. Leases always count. Revolving debt with no payment uses 5 percent of the balance. A 30-day charge account is excluded (Fannie), counted at its full balance unless `payoff_funds_verified` (Freddie), or counted at 5 percent after a late payment and otherwise excluded (FHA).
- `rental`: 75 percent of the lease (FHA: of the lesser of lease and market rent), or a Schedule E cash flow (rents minus expenses plus the agency's allowed add-backs, averaged over the years given), minus the property's payment. Fannie and Freddie count a surplus on a non-subject property as income only after 12 months of experience; a surplus on a subject property is income; a shortfall on a non-subject property is added to debts.
- `ratios`: front is housing over income plus positive rental income; back adds the debts and rental shortfalls to housing. Both are percentages rounded as declared. A `warning` is given when `half_up` and `down` fall on different sides of a limit in `rules.json` (Fannie back 36, 45, 50; Freddie back 36, 45; FHA front 31, back 43).

The checks compare each stated number with the tool's own result; the ratios are recomputed from the tool's own payments. `python3 -B -m dti_rule_check.samples NAME` prints a committed sample (`valid-fannie`, `valid-freddie`, `valid-fha`, `fail`).

## Contributing

Bug reports and sanitized fixtures are welcome. Open an [issue](https://github.com/bde-labs/dti-rule-check/issues) or start a [discussion](https://github.com/bde-labs/dti-rule-check/discussions). Run `bash check` from the repository root to verify all tests offline.
