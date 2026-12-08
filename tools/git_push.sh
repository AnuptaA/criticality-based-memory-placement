#!/usr/bin/env bash
# Commit the given paths (default: results figures docs scripts/pagelists)
# and push with retries. Refuses to commit any file over 50 MB.
#   tools/git_push.sh "message" [paths...]
#
# Never blocks on a prompt (runs unattended in tmux): no credential prompts,
# SSH in BatchMode, GitHub host key accepted on first use. Deploy key: set
# HNSW_DEPLOY_KEY=/path/to/key, or configure it in ~/.ssh/config for github.com.
set -uo pipefail
cd "$(dirname "$0")/.."
export GIT_TERMINAL_PROMPT=0
if [ -z "${GIT_SSH_COMMAND:-}" ]; then
  GIT_SSH_COMMAND="ssh -o BatchMode=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=20"
  [ -n "${HNSW_DEPLOY_KEY:-}" ] && GIT_SSH_COMMAND="$GIT_SSH_COMMAND -i $HNSW_DEPLOY_KEY -o IdentitiesOnly=yes"
  export GIT_SSH_COMMAND
fi
# serialize with the background push loop in scripts/run_all.sh
exec 9>"$(git rev-parse --git-dir)/push.lock"; command -v flock >/dev/null && flock 9
msg="${1:-auto: progress}"; shift || true
paths=("$@"); [ ${#paths[@]} -eq 0 ] && paths=(results figures docs scripts/pagelists)
existing=(); for p in "${paths[@]}"; do [ -e "$p" ] && existing+=("$p"); done
[ ${#existing[@]} -gt 0 ] && git add -- "${existing[@]}"
big=$(git diff --cached --name-only -z | xargs -0 -I{} sh -c '[ -f "{}" ] && [ $(wc -c < "{}") -gt 52428800 ] && echo "{}"' 2>/dev/null)
if [ -n "$big" ]; then
  echo "git_push: refusing files over 50 MB:" >&2; echo "$big" >&2
  echo "$big" | xargs -I{} git reset -q -- "{}"
fi
if ! git diff --cached --quiet; then
  git -c user.name="${GIT_AUTHOR_NAME:-$(git config user.name || echo hnsw-runner)}" \
      -c user.email="${GIT_AUTHOR_EMAIL:-$(git config user.email || echo runner@localhost)}" \
      commit -q -m "$msg" || true
fi
for i in 1 2 3 4 5; do
  if git push -q origin HEAD 2>/dev/null; then echo "git_push: pushed ($msg)"; exit 0; fi
  git pull -q --rebase --autostash origin "$(git rev-parse --abbrev-ref HEAD)" 2>/dev/null || true
  sleep $((i * 10))
done
echo "git_push: WARN push failed after retries; commits are local" >&2
exit 0
