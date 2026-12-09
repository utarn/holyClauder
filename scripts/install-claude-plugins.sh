#!/usr/bin/env bash
# ==============================================================================
# HolyClauder — install and verify pinned Claude Code CLI skills
#
# Downloads checksum-verified source archives of:
#   1. https://github.com/utarn/engineer-skills
#   2. https://github.com/obra/superpowers
#
# Stages every skill directory (preserving SKILL.md and all supporting scripts,
# references, prompts, templates, and metadata) into an image-owned flat
# directory (/usr/local/share/holyclauder/skills) so cross-skill relative
# references resolve cleanly, pre-seeds /home/dev/.claude/config/skills for
# runs without a bind mount, and validates every staged SKILL.md frontmatter
# at build time.
#
# Required environment variables (supplied via Dockerfile ARGs):
#   ENGINEER_SKILLS_VERSION, ENGINEER_SKILLS_COMMIT, ENGINEER_SKILLS_SHA256
#   SUPERPOWERS_VERSION, SUPERPOWERS_COMMIT, SUPERPOWERS_SHA256
# ==============================================================================
set -Eeuo pipefail

: "${ENGINEER_SKILLS_VERSION:?ENGINEER_SKILLS_VERSION is required}"
: "${ENGINEER_SKILLS_COMMIT:?ENGINEER_SKILLS_COMMIT is required}"
: "${ENGINEER_SKILLS_SHA256:?ENGINEER_SKILLS_SHA256 is required}"
: "${SUPERPOWERS_VERSION:?SUPERPOWERS_VERSION is required}"
: "${SUPERPOWERS_COMMIT:?SUPERPOWERS_COMMIT is required}"
: "${SUPERPOWERS_SHA256:?SUPERPOWERS_SHA256 is required}"

DOWNLOAD_SCRIPT="${HOLYCLAUDER_DOWNLOAD_SCRIPT:-/usr/local/bin/download.sh}"
if [ ! -x "$DOWNLOAD_SCRIPT" ]; then
  DOWNLOAD_SCRIPT="$(command -v download.sh || true)"
fi
[ -n "$DOWNLOAD_SCRIPT" ] && [ -x "$DOWNLOAD_SCRIPT" ] || {
  echo "[claude-skills] ERROR: download.sh not found; set HOLYCLAUDER_DOWNLOAD_SCRIPT" >&2
  exit 1
}

STAGE_DIR="${HOLYCLAUDER_SKILLS_STAGE_DIR:-/usr/local/share/holyclauder/skills}"
MANIFEST_PATH="${HOLYCLAUDER_SKILLS_MANIFEST:-/usr/local/share/holyclauder/skills-manifest.json}"
SEED_SCRIPT="${HOLYCLAUDER_SEED_SCRIPT:-/usr/local/bin/seed-claude-skills.sh}"
DEV_HOME="${HOLYCLAUDER_DEV_HOME:-/home/dev}"
DEV_USER="${HOLYCLAUDER_DEV_USER:-dev}"

TMP_DIR="$(mktemp -d "${TMPDIR:-/tmp}/holyclauder-skills.XXXXXX")"
# shellcheck disable=SC2329  # invoked via EXIT trap
cleanup() {
    rm -rf "$TMP_DIR"
}
trap cleanup EXIT

stage_repo_skills() {
    # $1 = source label, $2 = skills root inside extracted repo, $3 = list output file
    local label="$1"
    local skills_root="$2"
    local list_file="$3"
    local count=0

    [ -d "$skills_root" ] || {
        echo "[claude-skills] ERROR: ${label} skills directory missing at ${skills_root}" >&2
        exit 1
    }

    while IFS= read -r -d '' skill_md; do
        local src name dst
        src="$(dirname "$skill_md")"
        name="$(basename "$src")"
        dst="${STAGE_DIR}/${name}"
        if [ -e "$dst" ]; then
            echo "[claude-skills] ERROR: skill name collision for '${name}' while staging ${label}" >&2
            exit 1
        fi
        cp -a "$src" "$dst"
        printf '%s\n' "$name" >> "$list_file"
        count=$((count + 1))
    done < <(find "$skills_root" -name SKILL.md -not -path '*/node_modules/*' -not -path '*/deprecated/*' -print0 | LC_ALL=C sort -z)

    if [ "$count" -eq 0 ]; then
        echo "[claude-skills] ERROR: found 0 skills in ${label}" >&2
        exit 1
    fi
    printf '[claude-skills] staged %s skill(s) from %s\n' "$count" "$label"
}

echo "[claude-skills] fetching pinned skill archives in parallel"
{
    printf '%s %s %s\n' \
        "https://github.com/utarn/engineer-skills/archive/${ENGINEER_SKILLS_COMMIT}.tar.gz" \
        "$ENGINEER_SKILLS_SHA256" "${TMP_DIR}/engineer-skills.tar.gz"
    printf '%s %s %s\n' \
        "https://github.com/obra/superpowers/archive/${SUPERPOWERS_COMMIT}.tar.gz" \
        "$SUPERPOWERS_SHA256" "${TMP_DIR}/superpowers.tar.gz"
} | "$DOWNLOAD_SCRIPT" --parallel
printf '[claude-skills] fetched engineer-skills %s and superpowers %s\n' \
    "$ENGINEER_SKILLS_VERSION" "$SUPERPOWERS_VERSION"

mkdir -p "${TMP_DIR}/engineer-skills" "${TMP_DIR}/superpowers"
tar -xzf "${TMP_DIR}/engineer-skills.tar.gz" -C "${TMP_DIR}/engineer-skills" --strip-components=1
tar -xzf "${TMP_DIR}/superpowers.tar.gz" -C "${TMP_DIR}/superpowers" --strip-components=1

# Verify extracted manifest versions match the pinned ARGs.
es_manifest_ver="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["version"])' "${TMP_DIR}/engineer-skills/.claude-plugin/plugin.json")"
test "$es_manifest_ver" = "$ENGINEER_SKILLS_VERSION" || {
    echo "[claude-skills] ERROR: engineer-skills version mismatch: expected ${ENGINEER_SKILLS_VERSION}, got ${es_manifest_ver}" >&2
    exit 1
}

sp_manifest_ver="$(python3 -c 'import json,sys; print(json.load(open(sys.argv[1], encoding="utf-8"))["version"])' "${TMP_DIR}/superpowers/.claude-plugin/plugin.json")"
test "$sp_manifest_ver" = "$SUPERPOWERS_VERSION" || {
    echo "[claude-skills] ERROR: superpowers version mismatch: expected ${SUPERPOWERS_VERSION}, got ${sp_manifest_ver}" >&2
    exit 1
}

rm -rf "$STAGE_DIR"
mkdir -p "$STAGE_DIR" "$(dirname "$MANIFEST_PATH")"

: > "${TMP_DIR}/engineer-skills.list"
: > "${TMP_DIR}/superpowers.list"

stage_repo_skills "utarn/engineer-skills" "${TMP_DIR}/engineer-skills/skills" "${TMP_DIR}/engineer-skills.list"
stage_repo_skills "obra/superpowers" "${TMP_DIR}/superpowers/skills" "${TMP_DIR}/superpowers.list"

# Ensure all staged skills are readable by any runtime PUID:PGID while
# preserving executable bits on bundled helper scripts.
chmod -R a+rX "$STAGE_DIR"

# Write a sibling manifest (outside STAGE_DIR so STAGE_DIR contains only skill dirs).
python3 - "$MANIFEST_PATH" \
    "$ENGINEER_SKILLS_VERSION" "$ENGINEER_SKILLS_COMMIT" "$ENGINEER_SKILLS_SHA256" "${TMP_DIR}/engineer-skills.list" \
    "$SUPERPOWERS_VERSION" "$SUPERPOWERS_COMMIT" "$SUPERPOWERS_SHA256" "${TMP_DIR}/superpowers.list" <<'PY'
import json
import sys
from pathlib import Path

manifest_path = Path(sys.argv[1])
es_ver, es_commit, es_sha, es_list_path = sys.argv[2:6]
sp_ver, sp_commit, sp_sha, sp_list_path = sys.argv[6:10]

es_skills = sorted(line.strip() for line in Path(es_list_path).read_text(encoding="utf-8").splitlines() if line.strip())
sp_skills = sorted(line.strip() for line in Path(sp_list_path).read_text(encoding="utf-8").splitlines() if line.strip())

manifest = {
    "sources": [
        {
            "repo": "https://github.com/utarn/engineer-skills",
            "version": es_ver,
            "commit": es_commit,
            "sha256": es_sha,
            "skill_count": len(es_skills),
            "skills": es_skills,
        },
        {
            "repo": "https://github.com/obra/superpowers",
            "version": sp_ver,
            "commit": sp_commit,
            "sha256": sp_sha,
            "skill_count": len(sp_skills),
            "skills": sp_skills,
        },
    ],
    "total_skills": len(es_skills) + len(sp_skills),
}
manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
PY
chmod 0644 "$MANIFEST_PATH"

# Build-time validation: verify every staged skill has valid SKILL.md YAML
# frontmatter (name + description), expected counts, and bundled helper files.
python3 - "$STAGE_DIR" "$MANIFEST_PATH" <<'PY'
import json
import os
import re
import sys
from pathlib import Path

stage_dir = Path(sys.argv[1])
manifest = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))

skill_dirs = sorted(p for p in stage_dir.iterdir() if p.is_dir())
expected_total = manifest["total_skills"]
if len(skill_dirs) != expected_total:
    raise SystemExit(f"[claude-skills] ERROR: staged {len(skill_dirs)} dirs, manifest expects {expected_total}")

sources = {s["repo"]: s for s in manifest["sources"]}
es_count = sources["https://github.com/utarn/engineer-skills"]["skill_count"]
sp_count = sources["https://github.com/obra/superpowers"]["skill_count"]
if es_count < 50:
    raise SystemExit(f"[claude-skills] ERROR: unexpected engineer-skills count: {es_count}")
if sp_count < 14:
    raise SystemExit(f"[claude-skills] ERROR: unexpected superpowers count: {sp_count}")

required_skills = [
    # utarn/engineer-skills
    "ask-utarn",
    "codebase-design",
    "code-review",
    "diagnosing-bugs",
    "find-mismatch",
    "tdd",
    "work-on-issues",
    "writing-for-agents",
    # obra/superpowers
    "brainstorming",
    "executing-plans",
    "subagent-driven-development",
    "systematic-debugging",
    "test-driven-development",
    "using-superpowers",
    "verification-before-completion",
    "writing-plans",
]
present = {p.name for p in skill_dirs}
missing = [name for name in required_skills if name not in present]
if missing:
    raise SystemExit(f"[claude-skills] ERROR: missing expected skills: {missing}")

errors = []
for skill_dir in skill_dirs:
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.is_file():
        errors.append(f"{skill_dir.name}: missing SKILL.md")
        continue
    text = skill_md.read_text(encoding="utf-8")
    match = re.match(r"^---\r?\n(.*?)\r?\n---\r?\n", text, re.DOTALL)
    if not match:
        errors.append(f"{skill_dir.name}: missing YAML frontmatter block")
        continue
    fm = match.group(1)
    if not re.search(r"^name:\s*\S+", fm, re.MULTILINE):
        errors.append(f"{skill_dir.name}: frontmatter missing 'name'")
    if not re.search(r"^description:\s*(?:\S|\n\s+\S)", fm, re.MULTILINE):
        errors.append(f"{skill_dir.name}: frontmatter missing 'description'")

# Verify bundled helper files and executable scripts survived staging intact.
required_files = [
    ("using-superpowers/references/claude-tools.md", False),
    ("brainstorming/scripts/start-server.sh", True),
    ("executing-plans/scripts/task-start", True),
    ("executing-plans/scripts/task-done", True),
    ("subagent-driven-development/scripts/sdd-workspace", True),
    ("diagnosing-bugs/scripts/hitl-loop.template.sh", False),
    ("git-guardrails-claude-code/scripts/block-dangerous-git.sh", True),
]
for rel_path, must_exec in required_files:
    full = stage_dir / rel_path
    if not full.is_file():
        errors.append(f"missing helper file: {rel_path}")
    elif must_exec and not os.access(full, os.X_OK):
        errors.append(f"helper script is not executable: {rel_path}")

if errors:
    for err in errors:
        print(f"[claude-skills] ERROR: {err}", file=sys.stderr)
    sys.exit(1)

print(
    f"[claude-skills] validated {len(skill_dirs)} skills "
    f"(engineer-skills={es_count}, superpowers={sp_count}) and helper files"
)
PY

# Pre-seed DEV_HOME/.claude/config/skills at build time so skills are present
# even if the container runs without a bind mount on /home/dev/.claude.
if [ -d "$DEV_HOME" ]; then
    mkdir -p "${DEV_HOME}/.claude/config/skills"
    seed_args=(
        --stage-dir "$STAGE_DIR"
        --dest-dir "${DEV_HOME}/.claude/config/skills"
        --log-prefix "claude-skills"
    )
    if [ "$(id -u)" -eq 0 ] && id "$DEV_USER" >/dev/null 2>&1; then
        dev_uid="$(id -u "$DEV_USER")"
        dev_gid="$(id -g "$DEV_USER")"
        chown "${dev_uid}:${dev_gid}" "${DEV_HOME}/.claude" "${DEV_HOME}/.claude/config" "${DEV_HOME}/.claude/config/skills"
        seed_args+=(--owner "${dev_uid}:${dev_gid}" --check-user "$DEV_USER")
    fi
    bash "$SEED_SCRIPT" "${seed_args[@]}"

    # Verify non-root dev user can read every pre-seeded SKILL.md through its symlink.
    if [ "$(id -u)" -eq 0 ] && id "$DEV_USER" >/dev/null 2>&1; then
        # shellcheck disable=SC2016  # $HOME and $f are intentionally expanded by the dev subshell
        runuser -u "$DEV_USER" -- env HOME="$DEV_HOME" bash -ec '
            count=0
            for f in "$HOME"/.claude/config/skills/*/SKILL.md; do
                test -r "$f"
                count=$((count + 1))
            done
            test "$count" -ge 68
            printf "[claude-skills] verified dev user can read %s pre-seeded SKILL.md files\n" "$count"
        '
    fi
fi

echo "[claude-skills] complete: engineer-skills ${ENGINEER_SKILLS_VERSION} + superpowers ${SUPERPOWERS_VERSION}"
