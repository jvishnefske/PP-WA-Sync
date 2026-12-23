# Deploying PP-WA-Sync (gitless GitOps)

Hosts never `git clone` this repository. What runs is published by
`.github/workflows/publish.yml` from `main` and signed keylessly with cosign:

| Artifact | What it is |
| --- | --- |
| `ghcr.io/jvishnefske/pp-wa-sync:main` (+ `:sha-<commit>`) | the image (`python sync.py`) |
| `ghcr.io/jvishnefske/pp-wa-sync-deploy:main` (+ `:sha-<commit>`) | this `deploy/` directory |

Signing identity (issuer `https://token.actions.githubusercontent.com`):
`https://github.com/jvishnefske/PP-WA-Sync/.github/workflows/publish.yml@refs/heads/main`

## Flow

1. A merge to `main` runs CI, then builds, pushes and signs the image and pushes and signs
   `deploy/` as an OCI artifact (`oras push`).
2. `PP-WA-Sync-pull.timer` runs `pull.sh` every 15 minutes: it `cosign verify`s the bundle
   and image digests against the identity above, `oras pull`s the verified bundle and
   installs `PP-WA-Sync.container` (image pinned to the verified digest) and
   `PP-WA-Sync.timer`. The sync itself is not started by a deploy.
3. `PP-WA-Sync.timer` starts `PP-WA-Sync.service` every morning: one container run of
   `sync.py` refreshes the profile links from the Wild Apricot audit log and applies recent
   PayPal payments to open membership invoices. It never prompts; transactions that need a
   decision are logged (`journalctl -u PP-WA-Sync`) and the run exits with status 3. Handle
   those with an interactive run:
   `podman run --rm -it --env-file /etc/makeict/PP-WA-Sync.env -v pp-wa-sync-data:/var/lib/pp-wa-sync ghcr.io/jvishnefske/pp-wa-sync:main python associate_payments.py --interactive`

## Credentials

Only from `/etc/makeict/PP-WA-Sync.env` (mode 0600): `WA_API_KEY`, `PAYPAL_CLIENT_ID`,
`PAYPAL_CLIENT_SECRET`, `PAYPAL_MODE` (`live` or `sandbox`). They are never in the source,
the image or this bundle. State (the link/payment SQLite database) is in the
`pp-wa-sync-data` volume.

## One-time host setup

```sh
# tools: podman >= 4.4, cosign, oras
install -d -m 0700 /etc/makeict
install -m 0600 PP-WA-Sync.env.example /etc/makeict/PP-WA-Sync.env   # fill in
install -D -m 0755 pull.sh /usr/local/libexec/makeict/PP-WA-Sync-pull.sh
install -m 0644 PP-WA-Sync-pull.service PP-WA-Sync-pull.timer /etc/systemd/system/
grep -q '^containers:' /etc/subuid || usermod --add-subuids 2147483647-2147549182 --add-subgids 2147483647-2147549182 containers
systemctl daemon-reload
systemctl enable --now PP-WA-Sync-pull.timer
systemctl start PP-WA-Sync-pull.service        # first install of the quadlet and timer
systemctl enable --now PP-WA-Sync.timer
```

## Podman signature policy and auto-update

`policy.json` and `registries.d/ghcr.io-jvishnefske.yaml` are fragments for
`/etc/containers/`. Podman's `sigstoreSigned` Fulcio check only takes an e-mail subject
(`subjectEmail`), while GitHub Actions certificates carry the workflow URI, so the policy
cannot express this identity on current Podman; `pull.sh` is the enforcement point and pins
verified digests (`PIN_DIGESTS=1`, default). Where the host's Podman can verify URI
subjects, set `PIN_DIGESTS=0` and enable `podman-auto-update.timer`.
