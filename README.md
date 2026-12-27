# PP-WA-Sync

Applies PayPal recurring membership payments to Wild Apricot:

1. `get_links.py` reads the Wild Apricot audit log and stores which PayPal recurring
   profile (`I-...`) belongs to which Wild Apricot contact (SQLite/SQLAlchemy database).
2. `associate_payments.py` looks at each active profile's PayPal transactions from the
   last 16 days; when one pays an open membership invoice of the linked contact (and the
   contact is pending renewal), it creates the Wild Apricot payment, allocates it to the
   invoice and moves the renewal date. Processed transactions are recorded, so nothing is
   applied twice. Cases that need a decision are logged for an `--interactive` run.
3. `sync.py` runs both unattended; the container runs it from a systemd timer
   (`deploy/README.md`).

Manual tools: `get_paypal_subscription_ids.py` (audit log to CSV) and
`compare_payments_to_file.py` (CSV vs. Wild Apricot payments).

## Configuration (environment only)

| Variable | Meaning |
| --- | --- |
| `WA_API_KEY` or `WA_API_KEY_FILE` | Wild Apricot API key (full access to create payments) |
| `PAYPAL_CLIENT_ID`, `PAYPAL_CLIENT_SECRET` | PayPal REST app credentials |
| `PAYPAL_MODE` | `live` or `sandbox` |
| `PPWA_DATABASE_URL` | default `sqlite:///database` |
| `PPWA_LOOKBACK_DAYS`, `PPWA_TENDER_ID` | defaults 16 and 506396 |
| `PPWA_TEST_MODE`, `PPWA_TEST_CONTACT_ID` | dry run against one contact |
| `PPWA_DATA_DIR` | folder of the CSV files that `get_paypal_subscription_ids.py` writes and `compare_payments_to_file.py` reads (default: current directory); those scripts take plain file names only |

PayPal credentials are never read from source files (the old `paypalrestsdk.configure`
block is gone, together with the archived SDK; `paypal_client.py` talks to the REST API).

## Development

```sh
pipenv install --dev
pipenv run ruff check .
pipenv run bandit -c pyproject.toml -r . -x ./tests,./fuzz
pipenv run pytest            # PayPal and Wild Apricot are mocked
```

CI: `.github/workflows/ci.yml` (ruff, bandit, pytest, pip-audit, container build, deploy
checks), `fuzz.yml` (audit-log/PayPal parsers), `publish.yml` (signed image + deploy bundle
from `main`), `sonar.yml` (tests with coverage, then the SonarCloud scan; settings in
`sonar-project.properties`, needs the `SONAR_TOKEN` secret).
