---
name: org-secrets
description: Find available org-secret names and use their environment variables safely in commands, without disclosing values.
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

Use `"$NAME"` inside the command that needs it. For example, with the actual
framed name, authorized service URL and SDK variable substituted:

```sh
curl --header "Authorization: Bearer $SERVICE_TOKEN" https://api.example.com/resource
SERVICE_API_KEY="$SERVICE_TOKEN" python3 client.py
git -c http.extraHeader="Authorization: Bearer $REPO_TOKEN" ls-remote https://git.example.com/team/repo.git
```

The Git header is command-scoped: never save it in Git config or put a value
in a remote URL. Keep shell tracing (`set -x`), verbose HTTP output and Git
tracing off. Do not print, echo, log or commit values; do not dump `env` or
`printenv`. Do not put values in files, URLs, thread posts, task output,
callbacks, job scripts or uploads. Pass variable references rather than
expanded values when authoring commands or scripts.

A missing secret is not set. Ask the founder to add it in **Settings →
Secrets**, then use a new session. Never ask for the value in a thread.
New/Replace/Delete affect new sessions only; running processes and their
existing descendants keep old copies.

## Coverage and limits

- Built-in executors and custom adapters receive the same org-secret
  environment on contained and direct launches. Values are never serialized
  into `AdapterInput`.
- Standalone local jobs receive no additional org-store injection. Inherited
  environment is not stripped or isolated by this policy. Do not assume that
  a session's secrets will be available in a job. `remote_jobs` promises no
  injection.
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
