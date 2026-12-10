# Registry publish and pulled-artifact verification

This page describes how a published HolyClauder image is verified after it is
pulled back from `registry2.zarimpun.com/ddmt/holyclauder`. It does **not** claim
that a `1.0.0` image has already been pushed and pull-verified: that first
tagged publish is tracked separately. The pre-`1.0.0` baseline publication is
retained at the end as history.

## Current contract (`VERSION` `1.0.0`)

| Field | Value |
| --- | --- |
| Application version | `1.0.0` (from [VERSION](../VERSION)) |
| Default image | `registry2.zarimpun.com/ddmt/holyclauder:1.0.0` |
| Published tags | `1.0.0`, `v1.0.0`, `latest`, `sha-<12-char commit>` |
| Platform | `linux/amd64` only; no arm64 build or multi-platform manifest |
| Release gate budget | 20 GiB (raised explicitly in #15) |
| Measured LSP runtime set | 19,528,146,063 bytes (18.19 GiB) uncompressed |
| Verification suites | six black-box suites plus image/OS/size, security stance, auth, port isolation, healthcheck, toolchain versions, persistence, and lifecycle |

The publish workflow builds a local `linux/amd64` image and pushes it; it does
not run the full release gate. Run the gate against the pulled artifact when you
need release-grade evidence.

## Publish workflow

`.github/workflows/publish-image.yml` publishes on the self-hosted runner labeled
`holyclauder-linux`. `scripts/compute-image-tags.mjs` derives the immutable
`sha-<12-char commit>` tag from the triggering commit, and a push to `main`
adds the version tags read from `VERSION` plus `latest`. The registry project is
public for pulls, but the workflow authenticates with the repository secrets
`REGISTRY_USERNAME` and `REGISTRY_PASSWORD`.

## Verify a pulled artifact

`tests/published_image_smoke.sh` removes any local copy of the image, pulls it
fresh, asserts the platform and digest against the registry manifest, and runs
the full release gate against exactly that pulled artifact with
`HOLYCLAUDER_SKIP_BUILD=1`. It re-execs under `taskset -c 0-3`, so pulls and
every gate child inherit the four-vCPU cap.

By immutable tag (full pull plus full release gate):

```bash
taskset -c 0-3 bash tests/published_image_smoke.sh \
  registry2.zarimpun.com/ddmt/holyclauder:sha-<commit>
```

By digest (identity and platform):

```bash
docker pull \
  registry2.zarimpun.com/ddmt/holyclauder@sha256:<digest>
```

Expected results for a `1.0.0` artifact:

- Registry pull reports `linux/amd64`.
- The pulled digest equals the registry manifest digest resolved with
  `docker buildx imagetools inspect`.
- The gate reports `[release-verify] PASS: all suites and extra checks passed`
  and `[published-smoke] PASS`.
- The image-size verdict is under the 20 GiB budget.

Set `HOLYCLAUDER_EXPECTED_REVISION=<full-sha>` only when the workflow starts
adding an `org.opencontainers.image.revision` label.

## Secrets and rotation

The workflow logs in with `--password-stdin` and never prints the password. No
plaintext registry password or token is stored in the repository, and no real
Claude credential is baked into the image. Rotating the shared Harbor credential
is a coordinated operator action because other repositories use the same
account; do not rotate it from this repository alone.

## Historical baseline record (2026-12-05)

The imported pre-`1.0.0` baseline was published once on 2026-12-05 and verified
by pulling it back:

| Field | Value |
| --- | --- |
| Source commit | `a6965e90f3d94947201ac9a0b122aa7497d42d81` |
| Tags | `latest`, `sha-a6965e90f3d9` |
| Manifest digest | `sha256:2b620c7ee5e1a71b1fccbe9e200d224f59ae9a38bef3b32e5cdca04c69b488e2` |
| Platform | `linux/amd64` |
| Compressed registry payload | 5,119,606,377 bytes |
| Uncompressed image size | 11,539,582,724 bytes (10.75 GiB), within the then-current 12 GiB gate |

That record belongs to the pre-Claude baseline. It is not evidence that a
`1.0.0` image passed the current gate; use the procedure above for that.
