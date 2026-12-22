# Fuzzing

`fuzz_audit_parsing.py` ([atheris](https://github.com/google/atheris)) exercises `parsing.py`,
which reads text from Wild Apricot audit-log entries and PayPal responses. The first input
byte selects the check:

| Check | Oracle |
| --- | --- |
| `parse_audit_amount` | only a non-negative amount with at most two decimals, equal to the number written after `Amount $` |
| `parse_paypal_date` | only aware datetimes; ISO `...Z` input formats back to the same text |
| `wa_date_to_datetime` / `datetime_to_wa_date` | only `ValueError` escapes; formatting and re-parsing gives the same UTC time |
| `odata_string` / `is_profile_id` | quoted text decodes back exactly with no lone quote; accepted profile ids hold no path or query characters |

`corpus/audit_parsing/year_padding` and `leading_zeros` are the inputs that found the year
formatting/overflow bug and sharpened the amount oracle.

Run locally: `PYTHONPATH=. python fuzz/fuzz_audit_parsing.py fuzz/corpus/audit_parsing -max_total_time=60`.
CI (`.github/workflows/fuzz.yml`) runs it 60 s on PRs and pushes to `main`, 10 minutes daily,
and on demand.
