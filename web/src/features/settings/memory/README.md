# Find memories by meaning

`MemorySettings` is an isolated Settings → Memory component. It has no
production mount. The Settings host must supply the resolved organization
`slug`, `available` and `owner` from existing local access and recovery
checks under `I18nProvider`. Pass unavailable context while resolving or
changing targets. Unmount on exit. The component refuses missing context
and known remote hosts. The daemon remains authoritative. A role assertion
alone cannot authorize a read or write.

The panel reads owner status and current identities for this org. It displays
current names, shows permanent IDs in the summary and binds only those IDs.
Refresh discards the snapshot. If the roster alone returns HTTP 500, the
owner can still confirm removal by enrolled ID or turn off sharing using
the revision from this read. New grants require a readable roster. Access
loss or a failed status read clears the controls.

An active agent whose name is unavailable keeps its grant. Show the ID
and offer a refresh. Only absent or inactive agents get removal guidance.
Only active agents with ready names appear in the selection list.
Unreadable storage does not mean off. The owner can retry the read or confirm
revocation of all grants, even when the key service is locked.

`MemoryConnectionForm` takes the current workspace from the panel. It starts
with OpenAI Small or the existing public selection for reconnection. Qwen
requires an explicit region. Custom takes a public HTTPS base including any
path prefix, plus a model ID. The destination panel shows the final path.
The server owns DNS, TLS, screening and the fixed sample. See the
[connection contract](../../../../../docs/specs/2026-12-27-memory-connection.md).

Only activating Test or Retry calls `settings.testMemoryConnection`. Holding
Enter starts at most one attempt, even if the response arrives before release.
Test uses the current revision and a dedicated key from the live password
control. No prefill, client persistence, query or mutation cache. A destination
change, including region or path, clears the key. Any edit invalidates review
and aborts pending Test. The key stays in the masked input for manual retry
or confirmation. The temporary proof stays in the mounted form. Cancel,
Escape outside a picker, page exit, unmount and changes in access or org
discard both. An abort cannot recall a request or undo a charge.
Changing language preserves the mounted draft, focus and action.

Review requires a successful Test with valid dimensions and proof. Width
alone cannot authorize sharing. Back permits editing. The server checks
the exact selection, key, proof, dimensions, expiry and revision on explicit
confirmation. Fresh setup and replacement start with no selected agents.
Adding agents uses a strict superset and preserves continuing grants.
Selecting more than 256 agents leaves focus on the checkbox. If the
submitted selection would exceed 16 KiB, focus moves to the limit message.
Both limits preserve the selection and prevent a write until corrected.
Removal and disable have separate confirmations. The last removal turns
sharing off. After uncertain writes the panel reads status again without
replaying the write. Earlier notes, even if edited later, require separate
per-agent consent. This component does not run indexing, history or lookup.
