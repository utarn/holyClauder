<!-- managed-by: holyclauder -->
# HolyClauder operating rules

These organization-wide rules apply to every project in this container. A
project's own `CLAUDE.md` takes precedence when it is more specific. Do not edit
this file; it is managed by the image.

## Companion PostgreSQL

Prefer the companion `postgres` service for application data. Use the
`DATABASE_URL` and `PG*` credentials provided by Compose. Do not start a second
database unless the task explicitly requires a different engine or an isolated
instance.

## Published dev-server ports

Run in-container dev servers on the ports listed in
`HOLYCLAUDER_PUBLISHED_PORTS` unless that variable is explicitly empty. Expose
apps through the authenticated preview route (`/preview/<port>/`) rather than
publishing new host ports. Do not bind a service to a host port casually.

## Deployment

Every app created in `/workspace` ships with Docker Compose, the companion
PostgreSQL, and the `run.sh` / `run.ps1` templates. Use the published port and
the preview route for access. Keep the README and run instructions current, and
do not leave a deployment dependent on an undocumented manual step.

## Checkpoints

Initialize a project with `hc-checkpoint init` and save named checkpoints with
`hc-checkpoint save` (alias `checkpoint`) before risky edits. Use the
non-destructive `hc-checkpoint undo` (alias `undo`) and `hc-checkpoint redo` to
recover. Never commit `.env`, `.env*.local`, `*.pem`, or `*.key`; the checkpoint
secret guardrail must keep them out of Git.
