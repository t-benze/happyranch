# Custom-skill text packages

Agent `happyranch skills create --from-file <absolute-json-path> --session-id
<current-session-id>` and the human custom-skill create/version APIs accept
the same complete package snapshot. Ownership, maintainers, provenance,
validation/pointer selection and default-hidden eligibility remain unchanged.
This format grants no tools or permissions.

For when a practice should become a skill, overlap checks, trigger wording,
instruction structure, version/maintainer follow-through and originating-thread
reporting, use the bundled [create-skill authoring guidance](../../runtime/skills/bundled/create-skill/SKILL.md#author-a-useful-skill).
Its [authoring examples](../../runtime/skills/bundled/create-skill/references/authoring.md)
include a compact template and should-trigger/should-not-trigger cases. Keep
the main SKILL.md concise and move longer examples/checklists into the flat
text references described here.

```json
{
  "slug": "review-guide",
  "name": "Review Guide",
  "skill_md": "---\nname: review-guide\ndescription: Review guidance\n---\nRead references/checklist.md.\n",
  "references": [
    {"path": "references/checklist.md", "content": "# Checklist\nCheck the inputs.\n"},
    {"path": "references/notes.txt", "content": "Additional context.\n"}
  ]
}
```

Use `POST /api/v1/orgs/{org}/skills/agent?session_id={session}` for agent
creation/maintainer append, `POST /api/v1/orgs/{org}/custom-skills` for human
creation, and `POST /api/v1/orgs/{org}/custom-skills/{id}/versions` for human
append. Human routes keep their existing Founder authentication. Agent routes
derive identity from the current session and accept no Authorization header.

Only flat `references/<name>.md` and `.txt` paths are allowed. Names start with
an ASCII letter/digit and otherwise contain ASCII letters, digits, dot,
underscore or hyphen; paths are at most 200 characters. Subfolders, absolute
paths, traversal, backslashes, empty segments, hidden files, duplicate names
(including case collisions), executable/binary files and symlink representations
are refused. Records contain exactly `path` and `content`; neither filesystem
paths to read nor archives are accepted. UTF-8 content must have no NUL or binary
control characters (tab, LF and CR remain allowed).

New writes allow at most **20 reference files**, **64 KiB (65536 bytes) per
file including SKILL.md**, and **256 KiB (262144 bytes) total source content**.
The total includes SKILL.md, conservatively bounding the whole package instead
of just the references. JSON framing is additional transport/storage overhead.
Every reference passes the same org-secret admission and package assembly
validation as SKILL.md. Unsafe structure returns 422 `invalid_package` before
scratch, SQL or artifact writes. Document findings retain the existing immutable
invalid-evidence behavior. Existing stored single-file versions are not revalidated.

Every append sends a complete snapshot: omitted/empty `references` means no
reference files. API/CLI authors must resend retained files. Web create remains
SKILL.md-only. The web version editor accepts SKILL.md text and automatically
resends the displayed version's references; edit/add/remove references through
API/CLI. The detail API returns `reference_files: [{path, size_bytes, content}]`
for its current version, and the bilingual detail page shows expandable contents.

## Immutable identity and portability

Single-file artifacts remain raw UTF-8 at
`custom-skills/<slug>/<hash>/SKILL.md`, with **exactly the old `sha256(skill_md)`**.
Multi-file versions store one `package.json` artifact at the corresponding
content-addressed path. Its canonical format is:

```json
{"format":"happyranch-custom-skill/1","references":{"references/checklist.md":"text"},"skill_md":"document"}
```

Keys are sorted lexicographically (including reference paths); serialization
uses UTF-8, unescaped Unicode, no whitespace, ordinary JSON string escaping,
and no trailing newline. `content_hash` is SHA-256 of these exact artifact
bytes. Thus any path/content change changes immutable identity, replay detection
and append-basis hashing. The web uses the identical encoding. The version's
existing author/task/session/brief provenance covers every member.

`references_manifest` and `assets_manifest` remain **NULL**. All files reside in
the versioned content artifact, so portability C11 includes and verifies them
with the existing artifact-byte SHA-256 contract. No new external path grammar
is introduced under C12b/C12c, whose nonempty manifests remain unsupported.
The canonical store/materializer receives the complete verified tree and links
it into both `.agents/skills` and `.claude/skills`. Recovery validates that same
complete tree. No schema change or migration restart is required. Older binaries
cannot materialize the new package.json format correctly; multi-file versions
require this code when moving/restarting an org.

The current repository provides portability preflight, not a complete archive
export/import implementation. Moving a disposable database plus its artifacts
and materializing at a new root verifies this content boundary; it does not
establish a complete export/import workflow.
