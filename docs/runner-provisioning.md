# Self-hosted runner provisioning

HolyClauder publishes from a dedicated, repository-scoped GitHub Actions runner
on a Linux x86_64 host. The workflow selects it with the custom label
`holyclauder-linux`:

```yaml
runs-on: holyclauder-linux
```

This runbook provisions that runner from scratch, including the SELinux
drop-in required on enforcing hosts. It intentionally uses a **new runner
directory** so it does not disturb any other repository-scoped runner on the
same machine.

## Prerequisites

- Linux x86_64 host with Docker and Docker Buildx.
- The runner host is reachable by GitHub over HTTPS.
- A `gh` login with admin access to `utarn/holyclauder` (`repo` scope is
  enough for repository runner registration).
- Passwordless `sudo` (or an operator who can run the systemd commands).
- Node.js and `taskset` on the runner `PATH`. The workflow runs
  `node --test` and the release gate self-test before building.

Check the host first:

```bash
uname -m                        # must print x86_64
getenforce                      # Enforcing on the reference host
command -v node taskset docker git
df -h /var/lib/docker           # never prune a shared Docker daemon
```

## 1. Get a registration token

Registration tokens are short lived. Fetch one and use it in the same shell
without printing it:

```bash
tok="$(gh api -X POST repos/utarn/holyclauder/actions/runners/registration-token --jq .token)"
```

Do not write the token to a file or paste it into a workflow. It is a
credential.

## 2. Install into a new runner directory

Use a repository-specific directory. Never reuse another repository's runner
directory.

```bash
runner_dir="/home/coding/actions-runners/holyclauder"
runner_version="2.338.2"
mkdir -p "$runner_dir"
cd "$runner_dir"
curl -fsSL -o "actions-runner-linux-x64-${runner_version}.tar.gz" \
  "https://github.com/actions/runner/releases/download/v${runner_version}/actions-runner-linux-x64-${runner_version}.tar.gz"
tar -xzf "actions-runner-linux-x64-${runner_version}.tar.gz"
```

## 3. Register with the repository labels

The label list is `self-hosted,Linux,X64,ooh-zen2,holyclauder-linux`. The
first three are conventionally automatic, but declaring them keeps the
registration explicit. `holyclauder-linux` is the custom label the workflow
targets.

```bash
./config.sh \
  --url https://github.com/utarn/holyclauder \
  --token "$tok" \
  --name ooh-zen2-holyclauder \
  --labels self-hosted,Linux,X64,ooh-zen2,holyclauder-linux \
  --unattended \
  --replace
```

`--unattended` avoids prompts; `--replace` replaces a stale registration with
the same name instead of failing.

## 4. Install and start the systemd service

The service runs as the unprivileged `coding` user, not root:

```bash
sudo ./svc.sh install coding
sudo ./svc.sh start
```

Find the generated unit name:

```bash
cat .service
# actions.runner.utarn-holyclauder.ooh-zen2-holyclauder.service
```

## 5. Add the SELinux drop-in

On an SELinux `Enforcing` host the default `init_t` service domain cannot read
`user_home_t`, where the runner work directory lives. The runner also needs an
unconfined user domain to execute `runsvc.sh` from the home directory and to
extract/remove action directories. Add a drop-in:

```bash
svc="actions.runner.utarn-holyclauder.ooh-zen2-holyclauder.service"
sudo mkdir -p "/etc/systemd/system/${svc}.d"
sudo tee "/etc/systemd/system/${svc}.d/override.conf" >/dev/null <<'EOF'
[Service]
# Run in the same unconfined user domain as the interactive coding shell.
# The default init_t domain cannot read user_home_t runner work directories.
SELinuxContext=unconfined_u:unconfined_r:unconfined_t:s0
EOF
sudo systemctl daemon-reload
sudo systemctl restart "$svc"
```

Do not widen to `s0-s0:c0.c1023` unless the host's policy requires it; the
plain `s0` context matches the interactive shell on the reference host.

## 6. Declare the custom label for actionlint

`actionlint` rejects unknown self-hosted labels. `.github/actionlint.yaml`
declares the label so the workflow can be validated locally and in CI:

```yaml
self-hosted-runner:
  labels:
    - holyclauder-linux
```

Validate with:

```bash
actionlint .github/workflows/publish-image.yml
```

## 7. Verify

Local service:

```bash
svc="actions.runner.utarn-holyclauder.ooh-zen2-holyclauder.service"
systemctl is-active "$svc"
sudo systemctl status "$svc" --no-pager
sudo ls -l "/etc/systemd/system/${svc}.d/override.conf"
getenforce
```

GitHub registration (name, status, and labels):

```bash
gh api repos/utarn/holyclauder/actions/runners \
  --jq '.runners[] | {name, status, busy, labels: [.labels[].name]}'
```

Expected: `ooh-zen2-holyclauder` is `online`/`idle` and its labels include
`self-hosted`, `Linux`, `X64`, `ooh-zen2`, and `holyclauder-linux`.

The first workflow run performs its own preflight:

- `uname -m` must be `x86_64`.
- `node --test tests/*.test.mjs` must pass.
- The locally built image is pushed directly; the workflow has no release gate.

## Operational notes

- **Never run `docker system prune`** on this shared host. The Docker daemon
  is shared with other runners and unrelated workloads. Check free space with
  `df -h /var/lib/docker` instead.
- Runs are serialized through the workflow's `concurrency` group. Do not enable
  `cancel-in-progress`.
- **Second workflow on this runner.** The same `holyclauder-linux` runner also
  serves `.github/workflows/publish-debian-dev.yml` (daily at `17 4 * * *` and
  manual dispatch). It has its own concurrency group
  (`holyclauder-debian-dev-publish`) but uses the same Buildx builder name
  `holyclauder-linux`; if a scheduled base publish overlaps an app publish, the
  two runs share that builder and its kept state.
- The runner work directory and action cache stay under
  `/home/coding/actions-runners/holyclauder`; the SELinux drop-in is what lets
  the unconfined service write there.
- Registry credentials are repository secrets and are rotated separately
  (issue #27). The workflow logs in with `--password-stdin` and never prints
  the password.
- To remove the runner cleanly: `sudo ./svc.sh stop`, `sudo ./svc.sh uninstall`,
  `./config.sh remove --token "$(gh api -X POST repos/utarn/holyclauder/actions/runners/remove-token --jq .token)"`.
