# Memory connection step

`MemoryConnectionForm` is the browser connection step for Settings → Memory.
There is no production mount in this slice. The future Settings owner must
resolve an available organization, apply the existing local owner access and
recovery fences, and render this component under `I18nProvider`. Pass the
resolved `slug` and an `onCancel` callback that leaves the step and returns
focus to the opener. Unmount it on exit or loss of access. A missing slug or
known remote host shows an access message. The daemon enforces authorization.

The initial selection is OpenAI Small. Qwen requires an explicit region.
Custom takes a public HTTPS base including any path prefix, plus a model ID.
The destination panel shows the final path. The server owns DNS, TLS, content
screening and the fixed sample. See the [connection contract](../../../../../docs/specs/2026-12-27-memory-connection.md).

Only activating Test or Retry calls `settings.testMemoryConnection`. Holding
Enter starts at most one attempt, even if the response arrives before release.
Each attempt uses the current password input, outside query and mutation caches.
The key stays in that masked field for manual retry at the same destination.
Changing provider, region or any part of the base clears it. Every edit
invalidates the result and aborts pending work. Cancel, Escape outside a
picker, page exit, unmount and organization changes discard the key.
Aborting cannot recall a sent request or prevent charges. Changing language
keeps the mounted draft and the same attempt.

A matching response width shows sample success. Never use that message as
authorization. No key, result or activation proof is returned to the parent.
The connection step performs no save, consent, indexing or lookup.
