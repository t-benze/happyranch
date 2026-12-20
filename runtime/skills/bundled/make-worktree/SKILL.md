---
name: make-worktree
description: Use this skill before any git commit, git checkout, or file edit inside repos/<name>/. Read-only exploration does not need a worktree. Manages a per-task git worktree at .claude/worktrees/<task_id>/ on branch task/<task_id>. Activates a worktree-root guard that prevents accidental primary-checkout edits.
---

# make-worktree

Use `$TMPDIR` for disposable payloads and browser profiles (shell fallback:
`${TMPDIR:-/tmp}`); linked worktrees still belong only in the canonical slot
below. Keep database data under `$TMPDIR` too; Unix socket path limits and the
permitted short socket-only fallback are documented in the start-task skill.

Per Claude Code convention, worktrees live inside the repo at `.claude/worktrees/<task_id>/` and use a branch named `task/<task_id>`. The read-only review recipe below may detach only after normal guard setup on that branch.

## When to invoke

Before any operation in `repos/<repo_name>/` that mutates state:
- `git commit`
- `git checkout`
- file edits (Write, Edit)

Use the selection steps below even for file-only reads. Read from the
verified object without creating a worktree.

## Setup

### Select the source, including for read-only work

Launch still attempts fast-forward refresh of existing clones. Neither that
result, the primary's bytes, folder name, upstream, FETCH_HEAD nor a tracking
ref proves the requested revision. Never pull, switch or reset the primary,
provision a missing clone or fall back to stale files here.

Start in the literal assigned workspace. Use Bash, Git and python3.
Require gh for GitHub PR checks and cmp for checkout comparisons. Take KEY
and the requested full ref or full commit from the authorized task. Check
the current principal's authoritative AgentDef.repos independently. Require
one literal key and one matching credential-free URL, with permission for
the operation. Set AUTH_KEY and URL from that entry. Require literal
agreement with any supplied destination. Reconfirm authority at handoff.
Never trace commands,
display raw config, diagnostics containing credentials or pass secrets as
inputs. Stop for missing tools, redirects/rewrites to another destination,
ambiguous input, unexpected Git environment overrides or uncertain access.
Use the applicable blocks together in one script, as standalone commands under
`set -e`, never inside a conditional that suppresses it. On any error stop,
preserve and report. Record nonsecret inputs, observations and full IDs
outside scratch. In another shell reload those exact values and definitions
and repeat checks, never infer pins from local refs.

Choose **one** source for each endpoint independently.

- Current branch: REF is the authorized full `refs/heads/...`, PIN is empty.
  Read the exact advertised row before fetch. If selecting from a short name
  requires guessing a namespace, stop for clarification.
- Exact commit: PIN is the supplied full commit, REF is empty. Fetch that
  object directly. No claim about current tip. If currency is also required,
  supply both and require equality.
- Selected same-repository PR: independently verify the PR below, then use
  its verified full head branch ref **and** selected PIN. Select the base
  separately. Never replace a selected SHA with a new tip.

```bash
set -euo pipefail
export GIT_NO_REPLACE_OBJECTS=1 GIT_NO_LAZY_FETCH=1
unset CDPATH
WORKSPACE_ROOT=$(pwd -P)
[[ $KEY == "$AUTH_KEY" && $KEY =~ ^[A-Za-z0-9_-][A-Za-z0-9_.-]*$ && -n $URL ]]
PRIMARY_ROOT="$WORKSPACE_ROOT/repos/$KEY"
cd -P "$PRIMARY_ROOT"
[[ $PWD == "$PRIMARY_ROOT" && -d .git && ! -L .git ]]

check_origin() {
    python3 -I - "$URL" "$PRIMARY_ROOT" <<'PY'
import pathlib, subprocess, sys
url, root = sys.argv[1:]
def read(*args, optional=False):
    result = subprocess.run(["git", *args], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    if optional and result.returncode == 1 and not result.stdout:
        return None
    if result.returncode:
        sys.exit("Cannot verify repository")
    return result.stdout
def require(actual, expected):
    if actual != expected.encode() + b"\n":
        sys.exit("Repository identity mismatch")
common = pathlib.Path(root, ".git")
if common.is_symlink() or common.resolve(strict=True) != common or not url.isprintable():
    sys.exit("Invalid repository path or URL")
require(read("rev-parse", "--path-format=absolute", "--git-common-dir"), str(common))
require(read("rev-parse", "--show-toplevel"), str(pathlib.Path.cwd()))
require(read("config", "--local", "--get-all", "remote.origin.url"), url)
require(read("config", "--get-all", "remote.origin.url"), url)
push = read("config", "--get-all", "remote.origin.pushurl", optional=True)
if push is not None:
    require(push, url)
for flag in ([], ["--push"]):
    require(read("remote", "get-url", *flag, "--all", "origin"), url)
PY
}
check_origin
format=$(git rev-parse --show-object-format=storage)
case $format in
    sha1) width=40 ;;
    sha256) width=64 ;;
    *) exit 1 ;;
esac

advertised() {
    [[ $1 == refs/heads/* ]]
    git check-ref-format "$1"
    row=$(git -c http.followRedirects=false ls-remote --exit-code --refs origin "$1" 2>/dev/null)
    tip=${row%%$'\t'*}
    [[ $row == "$tip"$'\t'"$1" && $tip =~ ^[0-9a-f]+$ && ${#tip} == "$width" ]]
}
check_commit() {
    [[ $1 =~ ^[0-9a-f]+$ && ${#1} == "$width" ]]
    kind=$(git cat-file -t "$1")
    [[ $kind == commit ]]
    resolved=$(git rev-parse --verify "$1^{commit}")
    [[ $resolved == "$1" ]]
}
recheck() {
    check_origin
    check_commit "$1"
    if [[ -n $2 ]]; then
        advertised "$2"
        [[ $tip == "$1" ]]
    fi
}
select_source() {
    check_origin
    if [[ -n $REF ]]; then
        advertised "$REF"
        [[ -z $PIN || $PIN == "$tip" ]]
        OID=$tip
    else
        OID=$PIN
    fi
    [[ $OID =~ ^[0-9a-f]+$ && ${#OID} == "$width" ]]
    git -c http.followRedirects=false fetch --no-tags --no-prune --no-recurse-submodules \
        --refmap= origin "$OID" 2>/dev/null
    recheck "$OID" "$REF"
    SELECTED_REF=$REF
    printf 'Selected %s %s\n' "$REF" "$OID"
}
```

For a selected GitHub PR (canonical HTTPS or SSH examples), verify SLUG (owner/repo corresponding to URL),
NUMBER, BASE_BRANCH, BASE, BRANCH and HEAD_OID from the authorized handoff
against live GitHub. Require a single open same-repo PR, never a fork,
merge preview or a guessed branch. Run before selection, before dependent
work and at handoff, including after publication with the **new** HEAD_OID.

```bash
check_pr() {
    check_origin
    [[ $URL == "https://github.com/$SLUG.git" || $URL == "git@github.com:$SLUG.git" ]]
    [[ $SLUG =~ ^[a-zA-Z0-9_.-]+/[a-zA-Z0-9_.-]+$ && $NUMBER =~ ^[1-9][0-9]*$ ]]
    gh api --hostname github.com "repos/$SLUG/pulls/$NUMBER" 2>/dev/null |
        python3 -I -c '
import json, sys
p = json.load(sys.stdin)
repo, number, base, start, branch, head = sys.argv[1:]
if (p["state"] != "open" or str(p["number"]) != number or
    p["html_url"] != f"https://github.com/{repo}/pull/{number}" or
    any((p[k]["repo"]["full_name"], p[k]["ref"], p[k]["sha"]) != expected
        for k, expected in (("base", (repo, base, start)), ("head", (repo, branch, head))))):
    sys.exit("PR identity changed")' "$SLUG" "$NUMBER" "$BASE_BRANCH" "$BASE" "$BRANCH" "$HEAD_OID"
}
check_pr
REF="refs/heads/$BASE_BRANCH" PIN="$BASE" select_source
REF="refs/heads/$BRANCH" PIN="$HEAD_OID" select_source
```

For one source set REF and PIN as above, then run `select_source`. For
file-only reads no worktree is needed. Use a known literal tracked file
(FILE), check its expected blob against the bytes consumed and record its
digest. Check each endpoint again before use and reporting. Movement voids
currency. Repeat on a fresh pin only when authorized for current work,
otherwise stop for renewed selection. These are observations, never locks.

```bash
recheck "$OID" "$SELECTED_REF"
blob=$(git rev-parse --verify "$OID:$FILE")
git cat-file blob "$blob"
recheck "$OID" "$SELECTED_REF"
```

For retained Coding @1/v2 only, compare the existing selected subject
(SELECTED_KEY, ORIGIN_DIGEST, SELECTED_BASE and, only if bound, SELECTED_HEAD)
before dependent use. Set ENDPOINT for this operation
(`base` for initial creation, `head` for continuation or review).

```bash
[[ $format == sha1 && $KEY == "$SELECTED_KEY" && $BASE == "$SELECTED_BASE" ]]
case $ENDPOINT in
    base) [[ $OID == "$SELECTED_BASE" ]] ;;
    head) [[ $OID == "$SELECTED_HEAD" && $OID == "$HEAD_OID" ]] ;;
    *) exit 1 ;;
esac
observed=$(printf %s "$URL" | python3 -I -c 'import hashlib, sys; print(hashlib.sha256(sys.stdin.buffer.read()).hexdigest())')
[[ $observed == "$ORIGIN_DIGEST" ]]
recheck "$SELECTED_BASE" ""
```

Retained Coding @1/v2 is restricted to the selected live principal, SID,
literal workspace/repos/key, SHA1, matching SHA-256 of the exact origin
UTF-8 bytes (no newline), bound base, scope and selected head. Keep original
resolve/preflight, repeated selection and positive subject COMMIT before
editing. A failed binding, wrong cwd or drift stops work. Keep Final's
literal repository and cwd checks (workspace, checkout or its allowed
worktree subtree), exact HEAD and live selected-manager-only transport.
This recipe supplies no proof, new start or entitlement. Generic @2/v3
uses its own independent Git checks and role duties in workflows, never
the retained transports.

### Create one guarded checkout

Use your actual TASK_ID and START (selected maker base, verified continuation
head or selected review/QA head) and START_REF (its full ref or empty for
exact only). Select that endpoint last and use
`START=$OID START_REF=$SELECTED_REF`. Inspect the complete registration list first. Refuse existing
folder, admin, branch, sibling ownership or unclear mapping. Preserve any
partial result. Require the original guard location and no pre-existing
marker. Set FILE to a known regular input file in this revision.
Run the following from the verified primary after selection.

```bash
[[ $TASK_ID =~ ^[A-Za-z0-9_-]+$ ]]
WORKTREE_ROOT="$PRIMARY_ROOT/.claude/worktrees/$TASK_ID"
ADMIN="$PRIMARY_ROOT/.git/worktrees/$TASK_ID"
GUARD="$WORKSPACE_ROOT/.claude/skills/make-worktree/worktree_guard.py"
if [[ ! -f $GUARD ]]; then
    GUARD="$WORKSPACE_ROOT/.agents/skills/make-worktree/worktree_guard.py"
fi
[[ -f $GUARD ]]

registered() {
    [[ $PWD == "$WORKTREE_ROOT" && -f .git && ! -L .git ]]
    actual=$(git rev-parse --absolute-git-dir)
    [[ $actual == "$ADMIN" && ! -L $ADMIN ]]
    check_origin
    branch=$(git branch --show-current)
    actual=$(git rev-parse --verify HEAD)
    [[ $branch == "$2" && $actual == "$1" ]]
    git worktree list --porcelain -z | python3 -I -c '
import os, sys
root, head, branch = sys.argv[1:]
entry = [b"worktree " + os.fsencode(root), b"HEAD " + head.encode(),
         b"branch refs/heads/" + branch.encode() if branch else b"detached"]
rows = [r.split(b"\0") for r in sys.stdin.buffer.read().split(b"\0\0")]
if [r for r in rows if r[0] == entry[0]] != [entry]:
    sys.exit("Unexpected registration")' "$WORKTREE_ROOT" "$1" "$2"
}
clean_checkout() {
    changes=$(git status --porcelain --untracked-files=all --ignore-submodules=none)
    [[ -z $changes ]]
    git diff --exit-code --no-ext-diff "$1" -- >/dev/null
}
verify_owner() {
    registered "$1" "$2"
    [[ -f .worktree-guard.json && ! -L .worktree-guard.json ]]
    digest=$(git hash-object --no-filters .worktree-guard.json)
    [[ $digest == "$BASELINE" ]]
    python3 -I - "$TASK_ID" "$WORKTREE_ROOT" "$PRIMARY_ROOT" <<'PY'
import json, sys
with open(".worktree-guard.json") as f:
    guard = json.load(f)
if [guard[k] for k in ("task_id", "worktree_root", "primary_root")] != sys.argv[1:]:
    sys.exit("Guard owner mismatch")
PY
    python3 "$GUARD" verify --worktree-root "$WORKTREE_ROOT"
}
create_checkout() {
    [[ $PWD == "$PRIMARY_ROOT" && $START == "$OID" && $START_REF == "$SELECTED_REF" ]]
    git worktree list --porcelain
    for slot in "$WORKTREE_ROOT" "$ADMIN"; do
        [[ ! -e $slot && ! -L $slot ]]
    done
    [[ ! -L .claude && ! -L .claude/worktrees && ! -L .git/worktrees ]]
    mkdir -p .claude/worktrees
    recheck "$START" "$START_REF"
    git worktree add "$WORKTREE_ROOT" -b "task/$TASK_ID" "$START"
    cd -P "$WORKTREE_ROOT"
    registered "$START" "task/$TASK_ID"
    [[ ! -e .worktree-guard.json && ! -L .worktree-guard.json ]]
    clean_checkout "$START"
    python3 "$GUARD" setup --worktree-root "$WORKTREE_ROOT" \
        --primary-root "$PRIMARY_ROOT" --task-id "$TASK_ID"
    BASELINE=$(git hash-object --no-filters .worktree-guard.json)
    printf 'WORKTREE_ROOT=%s PRIMARY_ROOT=%s BASELINE=%s\n' "$WORKTREE_ROOT" "$PRIMARY_ROOT" "$BASELINE"
    verify_owner "$START" "task/$TASK_ID"
    clean_checkout "$START"
    git cat-file blob "$START:$FILE" | cmp - "$FILE"
    recheck "$START" "$START_REF"
}
create_checkout
```

Record BASELINE and roots at setup. **After setup primary file paths are
FORBIDDEN** for source operations. Run all commands from WORKTREE_ROOT.
Before dependent work, tests, commit and report run `verify_owner "$EXPECTED"
"task/$TASK_ID"` with the recorded full local head (initially START). Repeat
`recheck` for each selected endpoint. Compare actual input bytes, for example
`git cat-file blob "$EXPECTED:$FILE" | cmp - "$FILE"` for a regular source
file. Require complete ordinary checkouts, no sparse/hidden changes, ignored
overlays, symlink indirection or unverified filters affecting inputs.
For intentional maker edits inspect staged, unstaged and untracked contents
separately. After each normal commit record the new full HEAD, inspect the
whole diff from the pinned base and verify the clean result against that head.

### Ownership on retries and continuations

Same-task resume keeps the original slot, branch and baseline. Reload the
definitions (omit creation), enter the recorded root with `cd -P`, compare
the registration, roots, owner, expected HEAD and original marker digest
via verify_owner. Inspect pending work. Never repeat setup, repair or rename
to hide drift. A fresh task continuing a PR uses create_checkout with its
**own** ID and branch from the verified predecessor head. Never check out the
predecessor branch or use its ID for the folder or guard.

For an existing PR, BRANCH remains the verified publication destination
(`task/<predecessor_task_id>` for continuation). NEW is the exact local
commit to publish. Reconfirm authorization, PR and both endpoints immediately
before normal fast-forward push. Keep hooks. Use jobs when required.

```bash
verify_owner "$NEW" "task/$TASK_ID"
clean_checkout "$NEW"
git merge-base --is-ancestor "$HEAD_OID" "$NEW"
check_pr
recheck "$BASE" "refs/heads/$BASE_BRANCH"
recheck "$HEAD_OID" "refs/heads/$BRANCH"
git -c http.followRedirects=false push --no-follow-tags --recurse-submodules=no origin "$NEW:refs/heads/$BRANCH"
HEAD_OID=$NEW
recheck "$BASE" "refs/heads/$BASE_BRANCH"
recheck "$HEAD_OID" "refs/heads/$BRANCH"
check_pr
verify_owner "$NEW" "task/$TASK_ID"
```

For initial publication verify the destination is vacant. For a current
branch base use the following (for exact-only use an empty base ref).

```bash
verify_owner "$NEW" "task/$TASK_ID"
clean_checkout "$NEW"
git merge-base --is-ancestor "$BASE" "$NEW"
recheck "$BASE" "$BASE_REF"
dest="refs/heads/task/$TASK_ID"
existing=$(git -c http.followRedirects=false ls-remote --refs origin "$dest" 2>/dev/null)
[[ -z $existing ]]
git -c http.followRedirects=false push --no-follow-tags --recurse-submodules=no origin "$NEW:$dest"
recheck "$NEW" "$dest"
```

Open the PR and verify its complete identity and advertised refs as above.
A normal push cannot atomically protect against remote movement between
observation and update. On hook failure, drift, rejection or uncertain effect
preserve and report, never force, bypass or blindly repeat. Any changed head
needs both independent gates renewed.

## Verify (before test, commit, and report)

Before running tests, committing, or reporting completion, verify that
no accidental primary-checkout edits have occurred:

```bash
python3 "$GUARD" verify --worktree-root "$WORKTREE_ROOT"
```

A successful verification prints `GUARD PASS`. A failure prints a loud
diagnostic naming the primary root, the task worktree root, every
changed tracked, staged or non-ignored untracked primary-checkout path;
gitignored files are not checked. Preservation-first recovery instructions use
`git diff --binary HEAD` and `git apply --3way` with a patch stored in the
worktree alongside the untracked-file tarball. Remove the recovery patch after
successful application and inspection so it is not committed — no destructive
`git checkout`, `git reset`, or `rm` commands are ever suggested.

The guard does NOT inspect the task worktree diff — a zero-diff task
passes when the primary checkout is unchanged. Edits in the task
worktree are expected and never falsely accused.

On setup, the guard writer best-effort adds the exact root-only rule
`/.worktree-guard.json` to the clone's shared Git common-dir `info/exclude`,
creating `info/` when needed and preserving existing content. Repeated setup
does not duplicate the rule. This makes an untracked root guard invisible to
Git status and non-force worktree removal. Modified tracked or staged guards,
a `.gitignore` negation, subdirectory guards and other untracked files still
count as dirty. If the exclude cannot be written, setup still records and
verifies the guard; without another ignore rule the file remains dirty.
Aliased or unsafe excludes warn and are skipped without changing target bytes:
a symlinked/non-directory `info` parent, a symlinked or multiply linked final
file, or any non-regular final file. Setup and guard enforcement continue.

## Repository Git process

Guard setup and verification do not configure Git hooks. `setup` also clears a
legacy worktree `core.hooksPath` if present. Follow each repository's documented
Git-hook and publication-process requirements.
`git push --no-verify` remains prohibited by engineering policy, and GitHub CI
remains the authoritative clean-environment / matrix gate.

## Concurrency

Two sessions on the same agent role may try to create different worktrees simultaneously. If `git worktree add` fails because of a stale lock, retry once after 1 second only after repeating identity, currency and vacancy checks. Preserve any partial result.

## Temporary review, QA, and scratch worktrees

Use the reviewing task's **own** canonical worktree slot, not the author's task
ID or a `<task>-<sha>` suffix. This recipe requires the actual owning ID to be
`TASK-<digits>`; never relabel another ID to fit the sweeper's filter. Never use
`/tmp` or `.happyranch/task-tmp` for a linked worktree. A registered worktree in
task-tmp prevents that scratch root's removal.

A reviewer task normally has no maker worktree. If it already has one, preserve
it and report the conflict; do not detach it, reset it, re-snapshot its guard or
allocate a second suffixed slot. An existing branch or admin entry also means
stop and report, even if the folder is absent. Inspect `git worktree list
--porcelain` first; any unavailable ownership evidence means stop.

Each reviewer and QA owner independently selects and verifies both PR
endpoints and creates the guarded checkout above while attached. Only
then detach. Check the original guard, clean HEAD, registration and file
bytes before and after each check and again at handoff.

```bash
check_pr
recheck "$BASE" "refs/heads/$BASE_BRANCH"
recheck "$HEAD_OID" "refs/heads/$BRANCH"
verify_owner "$HEAD_OID" "task/$TASK_ID"
clean_checkout "$HEAD_OID"
git checkout --detach "$HEAD_OID"
verify_owner "$HEAD_OID" ""
clean_checkout "$HEAD_OID"
git cat-file blob "$HEAD_OID:$FILE" | cmp - "$FILE"
git diff --no-ext-diff --no-textconv "$BASE" "$HEAD_OID" --
```

Never edit or commit in detached review. Use `verify_owner "$HEAD_OID" ""`,
`clean_checkout "$HEAD_OID"`, both rechecks and check_pr again after checks.
Keep the original guard. Any failure or movement invalidates dependent
claims. Preserve and report, never re-snapshot or substitute another slot.

The existing nightly sweeper can consider this canonical worktree only after
the reviewing task and its own structural root have ended, with matching
assigned/session workspace evidence and no active root job. Detached HEAD is
supported, but clean status, reachability from a kept branch/remote, recursive
one-hour age (current outside-shared payload uses mtime only; directories and
unshared files use mtime+ctime, with no formerly-shared exemption), registration,
containment and native-writer/hold gates still
apply. End-of-task maker assessment follows Cleanup below; a task-like name or
Unix ownership alone grants no removal authority.

Legacy `.happyranch/scratch/worktrees/<task>-<sha>` checkouts are not nightly
candidates and are not moved or deleted by this change. A valid stable legacy
registration present at discovery does not itself hold the clone; a new
non-TASK admin name during or after discovery can hold the clone. Unsafe or
uncertain legacy metadata can also hold discovery. Any later exact-path owner
removal must satisfy existing cleanup authority and preservation checks. Never
prune or scan legacy worktrees as part of this recipe.

## Cleanup

Before the final completion callback — including blocker/error paths — assess
the exact task-owned worktree. Preserve it when it is dirty, staged, untracked,
committed but not present in a durable remote ref, associated with an open or
closed-unmerged PR,
still referenced by a live session/control/process/fd, explicitly deferred, or
when any identity, ownership, probe, or deadline fact is unavailable or
uncertain. Do not infer eligibility from a task-like directory name.

Reverify the exact registration, owner, original guard and HEAD. Confirm
publication by fresh remote evidence of exact commit containment at the
verified destination. Local tracking alone is insufficient. Check complete
PR history for both own and actual destination branches against the verified
repository. Truncated results or uncertain publication, ignored value,
ownership or permitted live-use evidence require deferral. Leave no unique
work in scratch. These initial probes alone cannot authorize removal:

```bash
changes=$(git -C "$WORKTREE_ROOT" status --porcelain)
[[ -z $changes ]]
contains=$(git -C "$WORKTREE_ROOT" branch -r --contains HEAD)
[[ -n $contains ]]
gh pr list --repo "$SLUG" --head "task/$TASK_ID" --state all --json state,mergedAt
```

For a continuation, also query the existing PR's destination branch
`task/<predecessor_task_id>`; it carries the PR even though your local branch
is `task/<own_task_id>`.

An open PR or a closed PR without `mergedAt` requires preservation. These
probes do not establish the other preservation facts above. Any fact you cannot
observe means defer with a specific reason.

Only after every preservation check succeeds, change to the primary checkout
and remove that exact registered path without force:

```bash
cd -P "$PRIMARY_ROOT" || exit 1
git worktree remove "$WORKTREE_ROOT" || exit 1
```

Confirm absence and unregistration with the branch preserved. Never delete the task branch. If a preservation check fails or removal returns
nonzero, leave the worktree and branch intact and add
`worktree-deferred: <reason>` to the `risks` array in the completion JSON file
(the server stores it as `risks_flagged`). Make one bounded attempt only; do not
schedule or perform a retry, force removal, historical scan or cache sweep.
Neither this skill nor the sweeper/cleanup contract authorizes `git worktree prune`.

## Later root-terminal reconsideration

A recorded deferral may later be reconsidered by the runtime; this gives you no extra cleanup authority.
