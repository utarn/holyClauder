# Registry publish and pulled-artifact verification

This page describes how a HolyClauder image is verified after it is pulled back
from `registry2.zarimpun.com/ddmt/holyclauder`. The first `1.0.0` image was
published on 2026-12-11 by the GitHub Actions workflow on the self-hosted
`holyclauder-linux` runner and has been pull-verified against the published
digest. The earlier local pre-publish drill is retained below as history, and
the pre-`1.0.0` baseline publication is kept at the end.

## Current contract (`VERSION` `1.1.1`)

| Field | Value |
| --- | --- |
| Application version | `1.1.1` (from [VERSION](../VERSION)) |
| Default image | `registry2.zarimpun.com/ddmt/holyclauder:1.1.1` |
| Published tags | `1.1.1`, `v1.1.1`, `latest`, `sha-<12-char commit>` |
| Platform | `linux/amd64` only; no arm64 build or multi-platform manifest |
| Release gate budget | 20 GiB (raised explicitly in #15) |
| Measured LSP runtime set | 19,528,146,063 bytes (18.19 GiB) uncompressed |
| Verification suites | seven black-box suites plus image/OS/size, security stance, auth, port isolation, healthcheck, toolchain versions, persistence, and lifecycle |

The publish workflow builds a local `linux/amd64` image and pushes it; it does
not run the full release gate. Run the gate against the pulled artifact when you
need release-grade evidence.

## Published `1.0.0` artifact (2026-12-11)

| Field | Value |
| --- | --- |
| Source commit | `4eb8bb2e766a47d99d77621ef549cf09d8307e84` |
| CI run | [`48679499248`](https://github.com/utarn/holyClauder/actions/runs/48679499248) |
| Published tags | `1.0.0`, `v1.0.0`, `latest`, `sha-4eb8bb2e766a` |
| Image digest | `sha256:e3c44bd1886e4d45189d7abcfee2cd5c3e17d7cc1553298d3b343fac4cc0adbb` |
| Pulled size (Docker-reported) | 17,632,483,906 bytes (16.42 GiB) |
| Release gate on the pulled digest | PASS: six suites plus every image check (83 checks) |
| Pulled-artifact smoke | `[published-smoke] PASS` against the digest |

The digest is the registry manifest digest returned by `docker pull` and
matches the workflow's `Digest:` output. The full release gate was run against
the pulled digest with `HOLYCLAUDER_SKIP_BUILD=1`.

## Local pre-publish drill (2026-12-10, superseded)

The drill below predates the published artifact and is retained as history.

The `1.0.0` artifact was built from the committed tree and verified locally
without contacting the external registry:

| Field | Value |
| --- | --- |
| Source commit | `f36bb9ca6181c17c625d42604db77b2575d02b68` |
| Image ID | `sha256:d015956941dcdce66eea78425c7516c2bd0af4642ad0752ce5a8ca11fd76ab5f` |
| Size | 19,526,720,001 bytes (18.19 GiB) |
| Local tags | `1.0.0`, `v1.0.0`, `latest`, `sha-f36bb9ca6181` |
| Loopback registry digest | `sha256:7bd04d4729b3538782552e2a8ecb48458412716a24c8241a24f2d2067f8574a1` |
| Release gate | PASS (all suites and extra checks) |
| Pulled-stack checks | router 401/200, `/claude` 200, the removed legacy agent route 404, plugin catalog 29/13/16 with 0 errors |

The drill digest is the manifest digest served by a throwaway `registry:2` on
`127.0.0.1`; it is not the published registry digest. The published digest is
recorded in the `Published 1.0.0 artifact` section above.

## Republishing

The first `1.0.0` publish is complete and pull-verified. To publish a new
version or re-run the release:

1. Set or rotate the repository secrets `REGISTRY_USERNAME` and
   `REGISTRY_PASSWORD` for an account with push access to
   `registry2.zarimpun.com/ddmt/holyclauder`. No credential is committed to the
   repository.
2. Run `.github/workflows/publish-image.yml` from `main` with
   `workflow_dispatch`, push to `main`, or push a `v*.*.*` tag. The workflow
   logs in via `--password-stdin`, pushes the computed tags, and prints the
   digest in the run summary.
3. Record the new `Digest:` value in a published-artifact record.
4. Pull-verify the real artifact from a clean Docker state:

   ```bash
   taskset -c 0-3 bash tests/published_image_smoke.sh \
     registry2.zarimpun.com/ddmt/holyclauder:1.1.1
   ```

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

Expected results for a `1.1.1` artifact:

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
