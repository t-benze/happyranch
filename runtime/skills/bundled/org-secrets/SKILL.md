---
name: org-secrets
description: Discover org-secret names and consume environment or on-demand values inside commands without disclosing them.
---

# Org secrets

Use this guidance whenever a command needs an org credential. The full rules
are in [org secrets](../../../../docs/agent-guides/org-secrets.md).

## Find names and use them

Session framing lists available environment-variable **names only**. Compare
those names with the credential the application needs. To check a framed name
without reading its value into output, use a presence check:

```sh
if [ "${SERVICE_TOKEN+x}" = x ]; then printf '%s\n' SERVICE_TOKEN; fi
```

Use `"$NAME"` when present inside the command that needs it. For example, with the actual
framed name, authorized service URL and SDK variable substituted:

```sh
curl --header "Authorization: Bearer $SERVICE_TOKEN" https://api.example.com/resource
SERVICE_API_KEY="$SERVICE_TOKEN" python3 client.py
git -c http.extraHeader="Authorization: Bearer $REPO_TOKEN" ls-remote https://git.example.com/team/repo.git
```

Some executors, such as dsh, scrub environment names containing
KEY/TOKEN/SECRET/PASSWORD. If the variable is absent, discover current names
with `happyranch secrets list`, then fetch **inside the consuming command**:

```sh
curl --header "Authorization: Bearer $(happyranch secrets get SERVICE_TOKEN)" https://api.example.com/resource
```

Never run `secrets get` by itself where its stdout becomes a tool result or
transcript. Shell substitution removes trailing newlines; Python preserves
exact bytes when the consumer needs them:

```python
import subprocess
credential = subprocess.check_output(["happyranch", "secrets", "get", "SERVICE_TOKEN"])
# Pass credential directly to the authorized SDK/consumer; never print it.
```

Get/list require the existing file bearer and a current task session or live
thread invocation. `--session-id` overrides the ambient runtime SID, including
when stale or empty; refusal never falls back. Optional `--org` asserts the
server-resolved org and cannot select a different tenant. List prints names
only (one per line), needs no decryption and creates no fetch audit. Get is
audited before release and reads the current store on every call.

Exits: 0 success (get adds no LF), 2 invalid/reserved/binding/org refusal,
3 unknown name, 4 locked/unavailable store or audit failure, 5 unavailable
daemon/transport/protocol. Failure stdout is empty and diagnostics name at
most the variable. Check the consumer's exit status; do not use an empty
credential after a failed fetch.

The Git header is command-scoped: never save it in Git config or put a value
in a remote URL. Keep shell tracing (`set -x`), verbose HTTP output and Git
tracing off. Do not print, echo, log or commit values; do not dump `env` or
`printenv`. Do not put values in files, URLs, thread posts, task output,
callbacks, job scripts or uploads. Pass variable references rather than
expanded values when authoring commands or scripts.

For an unknown name, ask the founder to add it in **Settings → Secrets**.
Never ask for the value in a thread. The next fetch sees New/Replace/Delete
in the same live session. Already inherited variables and existing descendants
keep their copies; a new session refreshes those variables.

## Coverage and limits

- Built-in executors and custom adapters receive the same org-secret
  environment on contained and direct launches. Values are never serialized
  into `AdapterInput`.
- Standalone local jobs receive no additional org-store injection. Inherited
  environment is not stripped or isolated by this policy. Do not assume that
  a session's secrets will be available in a job. `remote_jobs` promises no
  injection. Jobs cannot fetch: a job record supplies no live agent binding.
- Authored posts, callbacks, job scripts and uploads containing a currently
  stored value are refused with HTTP **409 `org_secret_content_refused`**.
  The error never echoes the content. Remove the sensitive text and deliberately
  resubmit. Every nonempty length matches: short/common values can collide
  with ordinary text; ask the founder to use **Replace** in Settings → Secrets.
- Runtime/launcher control names and prefixes are reserved. Choose application
  credential names; see the full name rule in the guide linked above.
- All code under the shared OS account can read these values. There is no
  isolation or use-only guarantee. Refusal and output masking are not
  permission to disclose a value.
- Automatic output masking retains launch-delivered values and current-store
  values. A value fetched after launch and later replaced/deleted may no longer
  be masked. Keep it out of all output throughout its lifetime.
