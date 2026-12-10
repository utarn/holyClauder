# First registry publish and pulled-artifact verification

On 2026-12-05 the HolyClauder image was published to the internal registry for
the first time and then verified by pulling it back and running the full release
gate against the pulled artifact. This document records the published artifact,
the commands used to verify it, and the credential state after the publish.

## Published artifact

| Field | Value |
| ----- | ----- |
| Date | 2026-12-05 |
| Source commit | `a6965e90f3d94947201ac9a0b122aa7497d42d81` (`a6965e90f3d9` short) |
| Workflow | [Publish image to registry2.zarimpun.com/ddmt/holyclauder](https://github.com/utarn/holyclauder/actions/runs/47453642122) (run `47453642122`, `push` to `main`, conclusion `success`) |
| Repository | `registry2.zarimpun.com/ddmt/holyclauder` |
| Tags | `latest`, `sha-a6965e90f3d9` |
| Manifest digest | `sha256:2b620c7ee5e1a71b1fccbe9e200d224f59ae9a38bef3b32e5cdca04c69b488e2` |
| Platform | `linux/amd64` |
| Compressed registry payload | 5,119,606,377 bytes (37 compressed layers + image config + manifest) |
| Local image config ID | `sha256:d75222a718cd3e59f67641837e54e271e55f9c47ea989197b71d03aa670b234a` |
| Uncompressed image size | 11,539,582,724 bytes (10.75 GiB), within the then-current 12 GiB gate budget (the gate was raised to 20 GiB in #15 for the complete LSP runtime set) |

The workflow computes the immutable `sha-<12-char commit>` tag from the commit
that triggered the build (`scripts/compute-image-tags.mjs`) and adds `latest`
for a push to `main`. The published manifest digest is identical for both tags
and for the digest reference:

```text
sha-a6965e90f3d9 -> sha256:2b620c7ee5e1a71b1fccbe9e200d224f59ae9a38bef3b32e5cdca04c69b488e2
latest           -> sha256:2b620c7ee5e1a71b1fccbe9e200d224f59ae9a38bef3b32e5cdca04c69b488e2
```

The publish workflow built a local `linux/amd64` image, ran
`scripts/release-verify.sh` against it, and only then tagged and pushed. The
GitHub Actions run concluded `success` for head commit
`a6965e90f3d94947201ac9a0b122aa7497d42d81`, which is the commit recorded in the
`sha-a6965e90f3d9` tag name.

## Pull and verification

The `ddmt` Harbor project is public, so pulling needs no credentials. A local
helper, `tests/published_image_smoke.sh`, removes any local copy of the image,
pulls it fresh, asserts the platform and the digest against the registry
manifest, and then runs the full release gate against exactly that pulled
artifact with `HOLYCLAUDER_SKIP_BUILD=1`. It re-execs under `taskset -c 0-3`, so
pulls and every gate child inherit the four-vCPU cap.

### Fresh pull by tag

```bash
taskset -c 0-3 bash tests/published_image_smoke.sh \
  registry2.zarimpun.com/ddmt/holyclauder:sha-a6965e90f3d9
```

Result: exit 0.

- Registry pull digest: `sha256:2b620c7ee5e1a71b1fccbe9e200d224f59ae9a38bef3b32e5cdca04c69b488e2`
  (`Status: Downloaded newer image`).
- Pulled platform: `linux/amd64`.
- Pulled digest equals the registry manifest digest resolved with
  `docker buildx imagetools inspect`.
- OCI revision label: `<none>`. The workflow does not inject an
  `org.opencontainers.image.revision` label, so absence is expected and
  `HOLYCLAUDER_EXPECTED_REVISION` was deliberately not set.
- Release gate: `[release-verify] PASS: all suites and extra checks passed`
  (`[published-smoke] PASS`).
- Gate evidence report:
  `/home/coding/.claude/jobs/c8f3918f/tmp/issue27-evidence/release-verify-20261205T010710Z.txt`
  (evidence is kept outside the repository; `release-evidence/` is gitignored).

The gate ran all six black-box suites and the extra checks, all `PASS`:

1. `docker_lifecycle_smoke`
2. `toolchains_smoke`
3. `developer_tools_smoke`
4. `agy_session_smoke`
5. `host_integration_smoke`
6. `compose_contract_smoke`

plus image architecture/OS/size, Compose and runtime security stance, auth
endpoints, internal port isolation, healthcheck, toolchain versions, persistence
across `down`/`up` and force-recreate, and the stop/start/crash lifecycle. The
budget verdict was `pass` (10.75 GiB of a then-current 12 GiB image budget; build skipped
because the artifact was reused).

### Fresh pull by digest

Local references to the repository were removed, then the image was pulled by
digest:

```bash
docker rmi -f \
  registry2.zarimpun.com/ddmt/holyclauder:latest \
  registry2.zarimpun.com/ddmt/holyclauder:sha-a6965e90f3d9 \
  registry2.zarimpun.com/ddmt/holyclauder@sha256:2b620c7ee5e1a71b1fccbe9e200d224f59ae9a38bef3b32e5cdca04c69b488e2

docker pull \
  registry2.zarimpun.com/ddmt/holyclauder@sha256:2b620c7ee5e1a71b1fccbe9e200d224f59ae9a38bef3b32e5cdca04c69b488e2
```

Result: the pull reports the requested digest
(`Digest: sha256:2b620c7ee5e1a71b1fccbe9e200d224f59ae9a38bef3b32e5cdca04c69b488e2`),
the pulled image reports `linux/amd64`, its config ID is
`sha256:d75222a718cd3e59f67641837e54e271e55f9c47ea989197b71d03aa670b234a`, and
its `RepoDigests` contains exactly the requested digest. Because the tag run
already exercised the full gate against these same bytes, the digest pull was
verified for identity/platform rather than repeating the full gate.

## Secrets and rotation status

The workflow authenticates with the repository secrets `REGISTRY_USERNAME` and
`REGISTRY_PASSWORD`. Both secrets exist on the repository and were updated on
2026-12-05 (`REGISTRY_USERNAME` at 00:23:05Z, `REGISTRY_PASSWORD` at 00:23:07Z,
before the publish run). Their values are not readable and are not recorded
anywhere in this document or the repository.

The `REGISTRY_PASSWORD` secret now holds the operator-supplied credential used
for the publish. The agent did **not** change the password on the shared Harbor
account: that account is also used by other repositories, so credential rotation
is a coordinated operator action. If rotation has not already been performed
out-of-band, it remains an operator task; rotating it from this repository alone
would break the other consumers. No plaintext password or token is stored in the
repository.

## Reproducing the check

After any publish, verify the artifact the same way:

```bash
# by immutable tag (full pull + full release gate)
taskset -c 0-3 bash tests/published_image_smoke.sh \
  registry2.zarimpun.com/ddmt/holyclauder:sha-<commit>

# by digest (identity + platform)
docker pull \
  registry2.zarimpun.com/ddmt/holyclauder@sha256:<digest>
```

Set `HOLYCLAUDER_EXPECTED_REVISION=<full-sha>` once the workflow starts adding
the OCI revision label; until then leave it unset.
