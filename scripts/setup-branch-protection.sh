#!/usr/bin/env bash
# One-time GitHub setup: branch protection on `main`.
#
# Requires a PR, one approving review, code-owner review (.github/CODEOWNERS),
# stale-review dismissal, and no admin bypass — so no one (human or AI agent)
# can self-merge.
#
# Requires the `gh` CLI authenticated with admin on the repo:
#   gh auth login
#
# Re-runnable.

set -euo pipefail

REPO="${REPO:-fresh-minds/FreshStackableDataPlatform}"
BRANCH="${BRANCH:-main}"

echo "==> Repo:   ${REPO}"
echo "==> Branch: ${BRANCH}"

command -v gh >/dev/null 2>&1 || { echo "ERROR: gh CLI not found." >&2; exit 1; }
gh auth status >/dev/null 2>&1 || { echo "ERROR: run 'gh auth login' first." >&2; exit 1; }

# CODEOWNERS sanity check (gate 2 needs it).
if ! gh api "repos/${REPO}/contents/.github/CODEOWNERS" >/dev/null 2>&1; then
  echo "WARN: .github/CODEOWNERS not found on ${BRANCH} yet — commit it before"
  echo "      'require code-owner reviews' will have any effect."
fi

echo "==> Applying branch protection on '${BRANCH}'"
gh api -X PUT "repos/${REPO}/branches/${BRANCH}/protection" \
  -H "Accept: application/vnd.github+json" --input - >/dev/null <<'JSON'
{
  "required_status_checks": null,
  "enforce_admins": true,
  "required_pull_request_reviews": {
    "required_approving_review_count": 1,
    "require_code_owner_reviews": true,
    "dismiss_stale_reviews": true
  },
  "restrictions": null,
  "allow_force_pushes": false,
  "allow_deletions": false
}
JSON
echo "    ok — PR + 1 review + code-owner review required; no bypass."
echo "    (Add CI checks later via 'required_status_checks' once workflows are green.)"

echo
echo "Done. Branch protection is now enforced on '${BRANCH}'."
