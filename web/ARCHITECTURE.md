# HappyRanch web — architecture notes

Localhost React SPA bundled into the FastAPI daemon. See
`docs/specs/2026-05-14-web-ui-design.md` for the full web-UI
design and `web/DESIGN_SYSTEM.md` for the design-system migration plan.

## Document workflow transport retirement

THR-336 cleanup B removes the legacy template, activation, selected-request,
handoff and revision API mirrors and their exclusive DTOs. Current sequential
definitions, runs, settings and addressed output views use their existing typed
clients below. Historical SQL bytes are retained without a legacy browser route.

## Task detail workflow groups (THR-336 PR A)

Task detail waits for the task GET's read-only `workflow_presentation` before
rendering task relationships or recall rows. The field classifies the native
subtree independently of workflow history/authority reads: unknown or missing
classification withholds the tree, never treats it as ordinary. Native children,
recall JSON and task ownership/storage are unchanged. Direct carrier detail URLs
return to the initiating task. Flat task lists are a separate follow-up.

`TaskWorkflowRuns` (`WorkflowRunRow`) draws each run as a row inside the task's
Subtasks list (THR-424 P8), placed where its carrier sits in the recall children
(`placeSubtaskSlots` in `lib/taskRunPresentation.ts`), and
`WorkflowRunSteps` is shared with generic and historical run detail. Visits stay
in ordinal order; attempts count visits to the declared node, including retries
and loop-backs. Unreached declared nodes have no fabricated task identity.
Progress uses the active/held node's declared position, never the visit count.
Terminal full progress requires a completed last declared step. Each run keeps
its own state, independently of the initiator and native step status.

Task detail collects all task-run cursor pages before sorting by `run_number`;
a later-page refusal discards the projection. Loading uses skeletons; unavailable
reads offer Retry and group the permitted native steps (found through hidden carrier
nodes) beneath the Unavailable row as a plain fallback, without run metadata, a false
empty-runs claim or loose Subtasks rows; the execution tree still promotes them.
Nested run reads also have explicit loading/error states. Runs are rows in the
Subtasks list (THR-424 P8): a single run opens by default, several start collapsed
unless a `?run=` deep link names one; open rows and Track disclosures are kept per
task in session storage. Collapse state and
focus survive locale changes. Step detail substitutes the initiator in the parent
lineage and shows the run/role/attempt breadcrumb. Run pages omit carrier links.

Held panels show the recorded cause, stopped role/agent and initiating agent as
recovery owner; recovery is explanatory text only. Retained @1 holds reuse the
historical cause translations and display their recorded next owner and action,
with an explicit notice that these historical runs cannot resume. They never
promise the @2 retry/rebrief/reassign options. **No hold timestamp is stored**:
the time-held line is omitted, with no placeholder or native-task-time substitute
(EM ruling for TASK-21376). Task Pause is explained separately. No engine, schema,
workflow write/control or authentication/authorization change accompanies this UI.
The run groups use semantic theme tokens, EN/zh-CN copy, h3/list regions, wrapping
mobile cards, 44px controls (including Expand all runs, the run disclosure and the run ID link in the Subtasks list), visible focus and polite state announcements.
Shared step rows keep their current/held fills and use stronger existing text
tokens locally for links and status badges so small text meets AA in both themes;
unreached steps use secondary text. Global badge tones are unchanged.
The recorded-visit Engine-authenticated label uses primary text on its existing
info fill for AA contrast in both themes.
Run status pills (including generic/historical run pages) and task-status labels
in detail headers, rails and lineage also use primary text on info fills; their
status words and shared global tones stay unchanged.

## Sequential Workflows (U8a/U8b)

`features/workflows/WorkflowsRoutes` mounts the Workflows tab (list, view,
create and edit in `features/workflows/authoring`, THR-424 v4) and the redirects
from the removed Runs and Setup sub-tabs. `features/workflows/SequentialWorkflowsPage`
keeps the read-only definition overview and run detail routes. `lib/workflowSequentialView`
is the pure recorded-facts model (definition parsing, exhaustion predicate,
per-node visits); `shared/workflows/SequentialRunPresentation` and
`SequentialTaskBanner` are shared with Task detail so run detail and banner render
the same facts. Reads go through the existing `DataContext.workflows` sequential
hooks; a refused read aborts, blanks and fences every sequential projection of the
org until a fresh read succeeds, and a network refresh failure keeps the last-loaded
data with `refreshFailed` (PRD F6). Run detail and the task banner consume the
nested admitted-definition read's own loading/error/`refreshFailed` state: a stale
definition keeps the derived process/exhaustion/assessments with a warning whose
Refresh refetches the definition, and any other definition error explains that the
original admitted definition is unavailable. No run control is mounted.

`shared/workflows/SequentialSetup` (Settings → Organization → Workflow setup; the Workflows Setup tab is retired) manages fresh-run admission
through `useSequentialSettingsActions` / `useSequentialSettingsFence` provider
custody. Admission receipts and lookup outcomes stay in per-QueryClient memory
per org and definition identity (never persisted). Setup shows Coding only and picks
its latest version. There is no workflow choice and `?workflow=` is ignored.
After withdrawal an old `?workflow=draft-review` link opens the default view.
Fresh Setup writes for the withdrawn preset return definitive 409
`sequential_definition_conflict`. The provider keeps one send fence per org.
A fence whose identity has no
form here (an older browser's Draft → Review claim, or Coding while unlisted) locks the
form and shows a read-only "Check original operation" panel that only GETs that
original's lookup; a matching receipt releases only its claim and is filed under the
claim's own identity, never the Coding form's memory or cache. R2 unit (a) adds separate
Founder-authenticated Allow new runs / Disable new runs controls for fresh admission.
Limits are read-only on Setup; optional cap Save is API-only, starts no work
and preserves current admission (first Save initializes Disabled);
Disable affects only fresh admission and preserves already-admitted runs' immutable pins.
No repository, start or run control is mounted. See the
[R2 setup/admission contract](../docs/agent-guides/contracts/reusable-workflows.md#r2-unit-a-saved-defaults-and-new-run-admission).
The shared sequential read treats the settings read's 404
`sequential_settings_not_found` as "nothing saved yet" (no org fence); original-operation
lookup runs under the same org admission generation/abort/refusal policy, and Setup
never adopts a read older than its own committed generation, nor adopts
a conflict read below the known committed generation. For `generation_stale` the
read must be strictly newer than the refused basis; for `operation_conflict` it
may equal that basis (both also respect the committed floor). The former
Settings → Coding tab was removed (THR-336): `/orgs/:slug/settings/coding`
redirects to Settings → Organization, which hosts workflow Setup since THR-424 v4
(`/orgs/:slug/workflows/setup` redirects there too). Both clients keep the
query and open Workflow setup on the shared Settings page. Browser URLs
keep `organization#workflow-setup`. The app records the anchor as
`location.state.settingsPage` on the Organization entry so native calls see
a fragment-free document URI. Cleanup B also retires the old settings routes,
client/DTOs and original-key lookup; historical rows remain dormant. See
`docs/specs/2026-11-12-sequential-coding-u8.md`.

## Layers (strict)

1. **`src/lib/api/<X>.ts`** — Daemon route mirror. One TS module per
   `runtime/daemon/routes/<X>.py`. Pure functions over a shared `request()` helper.
   Returns typed objects. No React.
2. **`src/design-system/`** — Code-owned design system. Replaces the previous
   `src/components/` folder. Splits into:
   - **`tokens/tokens.css`** — single `@theme` block. Tailwind v4 derives all
     utilities from these CSS custom properties. It is the only raw-colour
     definition authority; the full production-tree scanner holds any legacy
     raw colour outside it to an exact, shrinking occurrence baseline.
   - **`primitives/`** — shadcn/ui-style components (Button, Dialog, …).
     Pure UI; allowed to import `@/lib/utils` only.
   - **`patterns/`** _(future)_ — composites of primitives (AgentChip,
     InboxRow, MessageBubble, …). Pure props in, JSX out.
   - **`layouts/`** _(future)_ — slot-based templates (AppShell, ThreadsLayout,
     DashboardLayout).
3. **`src/shared/<domain>/`** — Shared feature-safe modules. Hookful React
   components (dialogs, composers) that multiple feature folders need but
   that cannot live in `design-system/` (patterns are pure, no hooks) or
   `features/` (cross-feature imports forbidden). May import from
   `@/lib/`, `@/design-system/`, and `@/hooks/`. May NOT import from
   `@/features/`.
4. **`src/features/<domain>/`** — React feature folders. One folder per CLI
   domain. Owns pages, dialogs, and TanStack Query hooks. May import only from
   `@/lib/`, `@/design-system/`, `@/shared/`, and `@/hooks/`. **No
   cross-feature imports.**
5. **`src/lib/`** — Feature-neutral helpers, including `utils.ts` (`cn`) and
   `modelClassification.ts` (the canonical token-rollup model labels shared by
   Usage and Dashboard).

## Boundary rule

> Every browser-callable daemon route maps 1:1 to one TS function in
> `src/lib/api/`. Features compose those functions through TanStack Query
> hooks. Features may not call `fetch` directly. Cross-feature imports are
> forbidden — share through `@/shared/`, `@/design-system/`, or `@/lib/`.
>
> `@/shared/` modules may import hooks, lib, and design-system but never
> `@/features/`. Primitives may not import patterns, layouts, hooks, or
> `@/lib/api`. Patterns may import primitives but not layouts.

The repository-local `feature-boundaries/no-cross-feature-imports` ESLint rule
mechanically checks every static import and export-from declaration below
`src/features/<domain>/`. It resolves both `@/features/<domain>/...` aliases
and relative paths, allows same-domain and neutral-layer edges, and remains
active when a nearby comment disables `no-restricted-imports`. Type-only
imports are static declarations and are covered. Runtime `import()` expressions
are intentionally excluded because they are non-static loading; ordinary lint,
typecheck and build still cover their syntax and resolution.

## Build-time UI flags (THR-305)

Unfinished UI is hidden from release builds by named booleans fixed at build
or dev-server start. They control **UI visibility only**: they are not
authorization, they do not stop backend behaviour (the daemon scheduler, API,
CLI and stored settings are unchanged, including orgs that already enabled
Work Hours), and hidden code may still be present in the bundle and source maps.

| File | Role |
| --- | --- |
| `config/features.registry.json` | Every flag with `purpose`, `owner`, `removal_condition` |
| `config/features.development.json` | Complete development profile (`work_hours_ui: true`, `kb_compose_ui: false`, `task_attributes_ui: true`, `thread_guest_invite_ui: true`) |
| `config/features.production.json` | Complete production profile (`work_hours_ui: false`, `kb_compose_ui: false`, `task_attributes_ui: true`, `thread_guest_invite_ui: false`) |
| `config/features.local.example.json` | Example for the optional, gitignored `config/features.local.json` |
| `src/config/features.ts` | The ONLY consumer module: `import { features } from '@/config/features'` |

`vite.config.ts` picks the profile once per invocation and resolves
`@happyranch/feature-flags` with `resolve.alias` only. It adds no `define`,
injected env, plugin or config-time import for flag resolution. The Mac packaging
custody instrumentation is retired under THR104seq369. Profiles are read with
`fs`, so they are not config dependencies.

| Command | Profile |
| --- | --- |
| `scripts/build_web.sh --production`, `npm run build`, `npm run build -- --sourcemap`, Mac `build-app.sh`, any direct `vite build`, `build-storybook` | **production**: the checked-in production file only |
| `scripts/build_web.sh` (no arguments), `npm run build:local [-- --outDir <dir>]` | **local** |
| `npm run dev` (and Storybook dev) | **local** |
| Serve with the legacy test-profile environment selector | **test** |
| `npm run preview` | none: serves the existing `dist/` |

The shell wrapper defaults to `npm run build:local`; `--production` calls
`npm run build`. Both write `web/dist/` and install with `npm ci` first if
`node_modules` or its `.package-lock.json` is absent. Standalone `-h`/`--help`
prints usage; unknown or extra arguments fail before any install/build.
Mac packaging continues to invoke production npm directly.

- **local** = development defaults, then `config/features.local.json`, then an
  explicit `VITE_ENABLE_KB_COMPOSE`.
- **test** = development defaults, then an explicit `VITE_ENABLE_KB_COMPOSE`.
  The local file is ignored and named in the log.
- **production** never reads the local file or `VITE_ENABLE_KB_COMPOSE`. If
  either is present it is listed as `ignored:` in the log, and its value is
  never used. Vite mode, `NODE_ENV` and any ambient env cannot select
  local for a build.
- Only `npm run build:local` selects local for a build. Its script sets a
  process marker AND requires `npm_lifecycle_event=build:local`. Any other
  marker or lifecycle combination fails with `[features] unsupported selector`.

`VITE_ENABLE_KB_COMPOSE` is a compatibility input for `kb_compose_ui` only. It
is read through Vite's `loadEnv`: process env first, then `.env.[mode].local`,
`.env.[mode]`, `.env.local`, `.env`. The locked Vite also loads `.env.local` in
mode `test`. Only the literal `true` or `false` is accepted; empty or unset
means no opinion. **Any other value now fails startup.** Previously, values such
as `1`, `TRUE` or `yes` silently meant off. The legacy test profile still accepts
compatibility values from the process env or a `.env*` file; its selector is
preserved for compatibility, rather than assumed unreachable.

Each evaluation prints one line, for example
`[features] profile=local sources=development,features.local.json work_hours_ui=false(features.local.json) kb_compose_ui=false(development) task_attributes_ui=true(development) thread_guest_invite_ui=true(development)`.
These failures stop the build or startup with a `[features] …` message naming
the file and key or value class:

- a missing or unreadable file, bad JSON, or a non-object root;
- an unknown flag, a missing flag, or a non-boolean value;
- incomplete registry metadata;
- a malformed local file when local is selected.

The local and test profiles are written once to a content-addressed snapshot
under `.feature-flags/` (gitignored). Values never change while a dev server
runs: restart `npm run dev` after editing `config/features.local.json`, and
rebuild for a build. Vite itself restarts the dev server when a `.env*` file
changes, and that restart counts as a new startup.

`work_hours_ui` gates the whole Work Hours UI:

- the Sidebar item and the AppBar title;
- the `work-hours`, `work-hours?view=wakes` and `work-hours/:agent` routes and
  the legacy `schedule` redirect (when off, these URLs reach the existing
  not-found route and no Work Hours page mounts);
- the Organization Settings operating block: heading, explanatory link, saved
  and error feedback, switch, eligibility summary and editor, and the
  disable-confirm dialog.

Organization hooks stay unconditional, and the general Save never sends
`working_hours`. `kb_compose_ui` gates KB Compose.

`task_attributes_ui` (THR-390 PR6; development `true`; production `true`
since PR9, kept in the registry until the founder confirms v1 release
acceptance) gates Settings › Task attributes: the shared Organization group
lists it after Secrets and before Storage in browser and desktop. Turning
it off hides the entry and redirects `/orgs/:slug/settings/task-attributes`
to Capacity. Org-less Settings never lists it. The daemon task-attribute routes exist either way.

`thread_guest_invite_ui` gates **Invite external agent**, the guest invitation
dialog, **New code** on invited seats and the Desktop app guests setup section
in Organization Settings. When off, neither the dialog nor setup section mounts.
**Invite participant**, guest seats, transcript attribution and events, **Copy
nudge** and local **Revoke** remain available under their existing rules.

To add a flag, add a registry entry with all three metadata fields, add the key
to BOTH profiles (production `false` until release), and read it only through
`@/config/features`. To retire a flag, delete its reads, its registry entry and
both profile keys in one change.

Browser evidence for the profiles: `node scripts/w4a-browser-evidence.mjs
--slice feature-flags --dist <dist> --expect-profile
production|local|local-wh-off --build-log <that build's log>`. Harness slices
that exercise Work Hours need a `build:local` dist.

Historical Mac packaging custody of the production JSON module was only
source-reviewed (UNVERIFIED natively); that instrumentation is now retired.
Native confirmation of the simplified Mac build remains ROOT TASK12599-owned.
Ordinary WEB sourcemap build evidence retains its original source attribution.

**`task_attributes_ui` on the Tasks list (THR-390 PR8).** The same flag also
gates the Tasks list attribute filters
(`src/features/tasks/attributes/`). With the flag on, `TasksPage` reads every
list filter from the URL (`filterModel.ts`); the tasks provider sends the
repeatable `attr_*` through `lib/api/tasks.ts#listTaskRoots` and projects each
owner's `ApiError` as a bounded `TaskListStream.error`. Flag off renders the
component-state Status/Agent filter exactly as before.

## Internationalization (i18n)

The AppBar language selector beside the theme toggle is a controlled consumer
of `useI18n` (THR-118 seq88). It uses the existing Select primitive and catalog
endonyms English/简体中文 with native `lang` attributes; owned accessible names
and tooltips translate. Settings ▸ Preferences uses the same locale/setter.
No new state, adapter, storage listener or request path is introduced. Header
interaction moves focus to the selector; external changes preserve editable
focus/selection. Existing browser precedence/persistence/tab synchronization
and deferred native restart acceptance remain. The focused ordinary-build
header evidence extends the existing W4a CDP fixture and reuses W5 startup cases.

Ongoing delivery requires every new or changed app-owned string to ship en and
zh-CN in the same PR, including headings, actions, dialogs, tooltips, accessible
labels, validation, loading/empty/error states and generated narratives. Use
typed catalogs, named parameters, explicit plurals and locale-aware helpers;
pure shared UI receives localized props. Authored content, machine identifiers
and raw diagnostics remain verbatim. Both locale switch directions preserve
mounted nodes, drafts, focus, selection and original actions with zero
locale-triggered requests, mutations or transport restarts/messages.

The Web guide and PR template require affected-state evidence in both locales
at 390×844 and 1440×900, actual clipping-ancestor/text/control bounds and readable,
reachable Chinese layout. Untranslated owned copy or broken Chinese layout
requires `REQUEST_CHANGES`. Structural automation cannot assess translation
meaning or usability. Historical W1–W5 receipts and the finite accepted coverage
inventory retain their original scope; inventory is not rendering proof.

`owned-copy/no-untranslated-copy` uses the locked TypeScript AST to check JSX
children/static branches and visible text attributes, and known direct shared
UI mounts must pass their localized presentation props. Exceptions identify an
exact source path, declaration, slot, literal and reviewed raw/default reason;
ordinary lint applies those exceptions and preserves other rules. The retired
real-config test checked for stale or overbroad exceptions; that historical
coverage is no longer an executable check.

`scripts/i18n-source-inventory.mjs` reads shipping HTML and static configuration
without executing Vite's daemon reader. It supports the current single main
entry and aligned @/relative imports, reexports, literal lazy imports and static
JSX/render-return mounts. Route identity follows named and namespace imports and
reexports from `react-router-dom`, including parent paths across aliases. Root
`createRoot(...).render(...)` calls accept direct JSX or statically bound JSX
constants (including aliases and bound root handles); other arguments refuse
with their source before release. Uncalled declarations remain unmounted.
Entry/root/alias changes, computed route/lazy inputs and promoted test/story/catalog/prototype owners require explicit resolution.
Imports alone never qualify a dialog. The source inventory supplies actual
source sites for release assessment: new owners need exact qualified
identities, including index/wildcard collisions; release assessment must reject
every english-only namespace. Settings' outer wildcard owns loading/error copy while
its nested wildcard remains a copy-free redirect. Historical 21 translated/3
not-applicable namespaces remain an accepted subset with dynamic totals. The
scanner stays outside the browser barrel and makes no rendering/dataflow,
general bundler completeness, or translation-quality claim.

Current W5b browser contract: English and Simplified Chinese are available. The
entry selects full mode synchronously before the first React text and hands its
one resolution through App/AppShell. AppShell also selects full mode for later
storage changes, deletion, clear and invalid values. Saved en wins Chinese;
saved zh-CN wins English; otherwise ordered supported browser languages apply
(Chinese variants map to zh-CN, with English fallback). There is no startup
preference write or locale-keyed remount. API preview defaults and native
authority/acknowledgement sequencing are unchanged. W1–W4 receipts below retain
their historical builds and preview identities. W5a finite coverage (21 translated/
3 not-applicable inventory) is accepted with PR993; inventory is not exhaustive
rendering proof. Native N0/N1 remain deferred, deployment/live verification separate.

Web copy uses the first-party typed contract in `src/lib/i18n/` (`locale`,
`catalog`, `format`, `coverage`) plus the `I18nProvider` in `src/hooks/i18n.tsx`
(`<html lang>`, `setLocale`, `t`/`render`). English (`en`) and Simplified
Chinese (`zh-CN`) catalogs are static and co-loaded; keys are typed, parameters
are named, and plurals declare explicit per-locale forms with a parity check.

**W5a copy repair:** the mounted Jobs Run/Reject, Settings Capacity/Organization, Tasks Cancel/Revisit/Resolve, Threads Archive/Invite/RemoveParticipant and shared NewThread dialogs pass the existing `common.close` label to their built-in close control. Their actions and focus-return behavior are unchanged. `Markdown` accepts optional `mermaidLoadingLabel`, and `MessageBubble.labels.mermaidLoading` forwards it. KB, Task detail/recall, Threads supply `common.mermaidLoading`; omitted props retain “Rendering diagram…”. A private Markdown-local context carries only that string to the stable code renderer. Suspense remains per Mermaid block, and changing locale preserves loaded diagrams without another render. Authored Markdown/code and raw Mermaid failure source stay verbatim, including text equal to either loading label. Coverage markers remain inventory; W5a rendering acceptance requires the finite mounted-state/browser evidence. W5a finite mounted coverage is accepted (PR993); W5b enables full browser resolution and bilingual availability copy. Desktop N0/N1 remain deferred. Historical pending-import and SVG/error assertions used independent lazy-module instances before the web test retirement; those receipts do not establish current coverage.

**Remote content in rendered Markdown (THR-406):** shared `Markdown` (threads, KB, task detail/recall, dreams) renders an image as `<img>` only when it resolves to the page's own scheme and host (relative or same-origin). `data:` and `blob:` images are not shown: react-markdown's default URL transform empties their `src` first, so they render as an `<img src="">` that fetches nothing and shows only the alt text. Any other image, including protocol-relative `//host/x`, renders as an inert placeholder: the localized `remoteImageLabel` (`common.remoteImageBlocked`; `MessageBubble.labels.remoteImage` forwards it), the alt text, and the URL as an ordinary `rel="noopener noreferrer"` link. Nothing is fetched unless the user follows that link; inside an authored link the URL is plain text, so anchors never nest. react-markdown's default URL transform and its refusal to render raw HTML are unchanged. Mermaid label HTML may not contain `img`/media/embedding tags or `style` attributes, and a diagram is not rendered when its source could carry a flowchart image shape (`A@{ img: … }`): shape metadata needs a literal `@`, and mermaid rewrites the source before parsing it (removing `%%` directives/comments, normalizing HTML quotes after `<`, dropping the `;` of a `style…#…;` run), so any source containing `@` that also contains, anywhere, `%%`, `<`, `#`, a backslash or the letters `img` in any case falls back. Sources without `@`, including ordinary `%%{init}%%` theming and `#` colors, render as before. The same applies to a source with `themeCSS`, a fetching CSS function (`url(`, `image-set(`, `image(`, `cross-fade(`, `src(`), `@import`/`@font-face` or a CSS hex escape. Each falls back to the existing raw-source view. The daemon serves the app parent without a Content-Security-Policy. The fixed Thread viewer document has a separate policy.
**W5a Work Hours reachability:** the agent-detail reconciliation heading and local edit controls wrap within the page, including long raw agent/team names. The reconciliation and overview roster tables keep every column, value and provenance cell in a localized, named, keyboard-focusable horizontal scroll region; focus the region and use the arrow keys to reach the rightmost columns. Shared Button/AppShell and editor/action semantics are unchanged. The earlier 390px document-width checks did not establish child/control or column reachability: historical clipping captures remain failed evidence. The affected ordinary-build browser case is `web/scripts/w4a-browser-evidence.mjs --slice work-hours-reachability`, checking actual control bounds, readable headings and keyboard access to the final column in en/zh-CN at 390/1440, with mounted editor/draft/focus/navigation preservation. W5a finite coverage was independently reviewed, QA-verified and manager-accepted with PR993; W5b enables full browser locale resolution. Historical evidence keeps its original source/build identity. The tier editor now stacks field rows below the small-screen breakpoint, bounds grid children and field/control groups, wraps resets/day controls and full raw title/provenance/selected-timezone text, and allows the existing dialog to scroll vertically. Desktop retains the row hierarchy. Editor child and text-range bounds must be measured against actual dialog content and viewport after scrolling, with pointer hit testing and a real Tab cycle; page/table bounds alone do not establish editor readability. The affected browser cases include all three tiers, windowed/continuous and impact stages, long raw values, both locales at390/1440, and both-direction node/focus/selection/draft preservation with zero locale HTTP. Actual Save/PUT, reset-null and verbatim422 contracts require Product E2E evidence; historical mounted-test receipts and screenshots alone do not prove current writes.


The initial locale is resolved synchronously before the first React text
(`bootstrapDocumentLocale` in `src/main.tsx`) from the saved
`happyranch.ui.locale` value; production explicitly uses full mode, so absent/invalid saved choices follow
the ordered supported browser languages, then English. That one resolution
is handed through `App` → `AppShell` → `I18nProvider` (`initialResolution`) so
the provider never rereads a changed adapter snapshot. Storage failures degrade
to an in-memory session with an honest persistence result, and same-origin
`storage` events sync other tabs without write loops. Persistence
acknowledgements are sequenced, so a superseded write, an external change, or
unmount can never report a stale durable success.

Adapter ownership (`LocalePreferenceAdapter.authority`) decides who owns the
persisted choice: the browser adapter keeps `localStorage` authoritative and
consumes cross-tab events, while a `native` adapter's injected snapshot is
authoritative and browser values/events are ignored so a stale origin-scoped
value cannot override it.

`src/lib/format.ts` remains the canonical display formatter; the explicit-locale
interfaces in `src/lib/i18n/format.ts` delegate to it and do not fork a competing
implementation (`formatCount` takes an OPTIONAL locale so legacy callers keep
the host-default behaviour). An unexpected runtime gap renders the English
message with English grammar (`resolveMessage` reports the supplying catalog
locale), never a raw key. **W2a** translated the mounted shell (AppBar titles,
Sidebar nav/aria/org-switcher/account, root loading and NotFound, the
ErrorBoundary fallback copy, AddOrgDialog, and the shared help/palette
presentation; THR-372 later deleted the unreachable command palette) and added CJK-capable SYSTEM font fallbacks to the tokens.
**W2b** translated the onboarding route (`features/onboarding/OnboardingPage.tsx`,
`ConnectRuntimeStep.tsx`) and the shared `shared/connect/ConnectFlow.tsx`,
extracting the single `lib/addOrgError.ts` classifier consumed by both
AddOrgDialog and onboarding. Because ConnectFlow is shared, its Settings ▸
Executors mount is localized too. **W2c** translated the Settings surface
(`features/settings/SettingsPage.tsx` header/sub-nav/loading/error/panel copy and
Organization, Executors/custom-profiles/binaries and Daemon /
Capacity section bodies; raw daemon detail, identifiers, config keys and every
capacity number stay verbatim; the Work Hours-owned `EligibilityEditorDialog`
stayed English until W4 and is translated by W4b) and built the client-only Settings ▸ Preferences
language selector (`sections/PreferencesSection.tsx`). `SettingsPage` mounts the
`preferences` route OUTSIDE the `useSettings` loading/error/data gate, so it
works while the settings API is loading, failing or empty; the other panels
keep that gate. Until W3b-2 a `VITE_ENABLE_I18N_PREFERENCES` build gate
(`languagePreferenceGate.ts`, now removed) kept the selector out of ordinary
production builds.
**W3a** translated the mounted Dashboard and Threads route families (`features/dashboard/**`, `features/threads/**` list/detail/composer/strips/dialogs and the shared `shared/threads/NewThreadDialog.tsx` it mounts); pure design-system patterns (Composer, ThreadHeader, InboxRow, StatValue, CrescentMoonBadge, RecipientsInput, MentionTextarea, …) take optional localized label props with English defaults, so their other callers are unchanged. Thread errors are held as locale-neutral `ThreadErrorView` descriptors (`lib/threadErrors.ts`: mapped catalog key/params, or `raw` text rendered byte-for-byte even when empty or equal to a catalog string) and rendered at render time. Authored thread titles, message Markdown, names, IDs, filenames/hrefs, raw delivery payloads and machine values stay verbatim; a locale switch keeps drafts, attachments, selection, open dialogs and focus and issues no request. W3a browser evidence runs `scripts/w3a-core-browser-evidence.mjs` against the ORDINARY dist only (storage-event switching, no in-app instrumentation); since W3b-2 its gate case G asserts the ordinary bundle contains the Preferences selector, `/settings/preferences` renders it, and historically an unset Chinese navigator stayed English. W5b ordinary activation cases establish Chinese fallback; the former preview-dist positive control is gone with the flag.
**W3b-1** translated the mounted Tasks route family (`features/tasks/**`: list/detail panes, filters, status/rollup/fan-out presentation, states and the owned Cancel/Revisit/ResolveEscalation dialogs). `StatusBadge` takes an optional localized `waitingLabels` prop with an English default (Jobs/TaskCard callers unchanged). Dialog errors are `TaskErrorView` descriptors (`features/tasks/strings.ts`: mapped key; an unmapped daemon code or, with no code, a non-empty string diagnostic rendered verbatim; otherwise the localized fallback) rendered at render time; briefs, notes, names, IDs, machine values, unknown flavors/work-status states and raw event actions/payloads stay verbatim, and group/lineage React keys are locale-neutral so a switch keeps rows, dialogs, drafts and focus with no request. Browser evidence: `scripts/w3b-tasks-browser-evidence.mjs` against the ORDINARY dist.
**W3b-2** translated the mounted Jobs route family (`features/jobs/**`: list chrome/status groups/callout/columns/relative age, detail states/actions/command card/cascade/gated notice/rail/output, and the owned Run/Reject dialogs). Daemon values (IDs, titles, script text, rationale, agent names, status tokens, `exit <code>`, stdout/stderr, reasons) stay verbatim. Run/Reject/Stop errors are `JobErrorView` descriptors (`features/jobs/strings.ts` `classifyJobError`, the same boundary as `classifyTaskError`). W3b-2 also enabled the opt-in language preview: Settings ▸ Preferences ▸ Language is mounted in ordinary builds, at that historical stage an unset preference stayed English and the selector disclosed untranslated secondary pages. W5b supersedes both with full browser resolution and bilingual availability copy. Browser evidence: `scripts/w3b-jobs-browser-evidence.mjs` against the ORDINARY dist.

**W4a-1** translated the mounted Runtime Health and Dreams routes (`features/health/HealthPage.tsx`: header, history-window toggle, stat cards, uptime/relative-age units, loop and HTTP-latency tables, trends; `features/dreams/**`: header eyebrow plural, feed, status pills, counts, quiet state, overview rail and the dream detail drawer with its candidate review gate). Daemon values (loop names, route templates, dream IDs, agent names, local dates, summaries, transcripts, error text, candidate title/slug/topic/rationale/body, KB slugs, unknown status tokens) stay verbatim. Accept/Dismiss errors are `DreamErrorView` descriptors (`features/dreams/strings.ts` `classifyDreamError`, the same F1 boundary as `classifyJobError`); `DREAM_STRINGS` is replaced by `dreams.*` catalog keys. Browser evidence: `scripts/w4a-browser-evidence.mjs` against the ORDINARY dist; its `API_ROUTES`/`VIEW_ROUTES`/`SWITCH_ROUTES` tables are extended by later W4 slices (W4c Agents/Skills and W4d-1 KB shipped; Usage presentation W4d-2).

**W4b** translated the mounted Todos (`features/todos/**`: list, detail, status pills, rows, recurrence/timezone presentation, Confirm/Edit dialogs), Work Hours (`features/work-hours-config/**`: overview, wakes, agent detail, TierEditorDialog; plus the Work Hours-owned `shared/work-hours/EligibilityEditorDialog.tsx` that Settings ▸ Organization mounts and its `ErrorPanel`) and Audit (`features/audit/**`: page, timeline, filters and the narrative, whose sentences are catalog templates with interpolation) route families. Agent names, task/schedule IDs, actions, timezones, cron/recurrence values and raw payload/error values stay verbatim; every visible date/time goes through `lib/i18n/format.ts` (`formatDateShapeFor` named shapes; feature-local `Intl.DateTimeFormat('en-US' | 'en-CA')` remains only for timezone-conversion parsing and `<input>` values, historically checked by the retired format source scan). Count-bearing Todos/Audit copy uses per-locale plural objects selected by a numeric `count`, and the two Work Hours dialogs pass `closeLabel={t('common.close')}`. Error sites use the same F1 boundary through feature-local `strings.ts` classifiers. Browser evidence: route-table rows added to `scripts/w4a-browser-evidence.mjs`.

**W4c** translated the mounted Agents (`features/agents/**`: roster list, agent detail pane/drawer, pending enrollments, AddAgentDialog, TeamEscalationPolicyPage/Card) and Skills (`features/skills/**`: catalog, validation, skill detail + assignment panel, custom-skill list/create/detail) route families. User/daemon values (agent names, roles and team identifiers without translation or title-casing, team-policy bodies, contract ids, digests, skill names/slugs/descriptions/SKILL.md bodies, versions, provenance values) stay verbatim; visible dates/times, including policy release/activation history and custom-skill purge completion, use named shapes in `lib/i18n/format.ts` (`dateTime` for those timestamps; historical en/zh-CN rendered-state regressions complemented the source scan, which rejected direct locale-formatting calls before the THR-343 test retirement; current web behavior evidence belongs to Product E2E), count-bearing copy uses plural objects, in-scope dialogs pass `closeLabel={t('common.close')}`, and error sites use the F1 boundary through `classifyAgentError` / `classifySkillError`. Below `md` the Agents roster stacks above the detail pane (height-capped, internally scrolling) instead of a fixed 244px rail, so the detail is not squeezed at 390px. The outer `AgentsPage` page column (`overflow-y-auto` at all widths) is the single scroll owner (THR-376 A13): below `md` the two-pane body and the detail `<main>` no longer clip to the leftover height, so the page column scrolls to the detail pane; `md` and up is unchanged. Browser evidence: route-table rows added to `scripts/w4a-browser-evidence.mjs`.

The Agents pane is mounted on desktop and mobile; the retained drawer component shares `SystemPromptEditor` without a routing change. Prompt drafts freeze their base revision and captured org/target; the providers expose prompt-only PUT and explicit uncached roster readback for that identity. Saved requires matching receipt body and exact revision, never query invalidation alone. Validated uncached prompt observations reconcile only the captured org/target prompt and revision in the roster cache, so leaving and returning preserves that observed base. Unrelated fields and agents stay unchanged; a newer prompt observed during readback wins and requires another explicit inspection instead of Saved. Ordinary reads already in flight are cancelled without reverting cached observations before reconciliation. PUT plus readback disables draft controls. Errors retain the authored draft until local discard or explicit fresh inspection/reapply, and late results are isolated by identity. Prompt errors are locale-neutral descriptors and raw diagnostics remain verbatim; locale changes preserve the same node/body/focus/selection.

System Assistant copy is retired (THR-294). The mount-time coverage
inventory lives in `src/lib/i18n/coverage.ts`: it separates copy-bearing routes
(root shell `index`, the `*` NotFound catch-all and onboarding — now
`translated`) from
copy-free redirects, disambiguates colliding tokens with `<scope>:<token>`
qualified identities, and lists the ACTUAL mounted dialog components so
fallback is never mistaken for coverage. Foundation browser evidence runs the
isolated `src/design-system/i18n/I18nFoundation.stories.tsx` story and the real
`main.tsx` startup through `scripts/i18n-browser-evidence.mjs` (headless Chrome
over CDP, no new dependency). W2a shell evidence runs the same real startup
through `scripts/w2a-shell-browser-evidence.mjs` under an independent
`I18N_W2A_EVIDENCE` build gate, and W2b onboarding evidence drives the real
`/onboarding` route through `scripts/w2b-onboarding-browser-evidence.mjs`
against the ORDINARY build with NO evidence-only instrumentation — locale
switches use the supported `localStorage` preference + same-origin `storage`
event because there was no public selector at that time. W2c Preferences evidence runs
`scripts/w2c-preferences-browser-evidence.mjs` against two builds of the head
(`--preview-dist` for cases B–I and `--dist`; since W3b-2 removed the
`VITE_ENABLE_I18N_PREFERENCES` flag both are ordinary builds). Its case A
asserts the W3b-2 contract on the ordinary dist — the bundle contains the
Preferences markers, `/settings/preferences` renders the panel, both radios and
the sub-nav link, and historically an unset preference stayed English (before
W3b-2 it asserted the redirect and omission; W5b full-mode cases supersede that default); it drives the real radios with CDP input and records focus, node
identity, `<html lang>`, persistence status and a zero-request switch window,
plus causal negatives for a wrong locale, a remount and an API write. It also
drives Settings ▸ Organization and ▸ Executors: an already-visible Work Hours
success banner must re-translate on a second-tab `storage` switch in both
directions (same banner/switch/dirty-input nodes, value, focus, one PUT, zero
switch-window requests), and raw executor diagnostics byte-equal to the English
fallback must stay verbatim. With `--defect-dist` (a preview build of a head
that stored the pre-translated banner) the same banner predicate must fail;
an injected translated diagnostic must fail the raw predicate. Every page installs and asserts the real
`navigator.language`/`navigator.languages` before app modules; the W1
production path is built with `I18N_BROWSER_EVIDENCE` so `vite.config.ts`
injects the test-only `src/test/i18n-evidence-consumer.tsx` next to
`<AppRoutes />`, and the W2a path injects
`src/test/w2a-shell-evidence-consumer.tsx` plus a test-only error trigger inside
the real boundary. The W2a first-commit record is
read from the ACTUAL committed
Sidebar/AppBar DOM (a layout-effect capture that is frozen on first connection
and never overwritten by a later locale correction), together with `<html lang>`
and the real navigator read-back; `I18N_W2A_EVIDENCE=negative` additionally
hands the provider a deliberately mismatched locale and corrects it afterwards,
so the same positive predicate must reject the first shell (causal negative
control). The W2b harness needs no consumer: it reads the onboarding DOM and
generated prompt directly. S4-S6 and S8-S10 retain actual focus, stable
test-only node identity, open phase/mode and raw values across both switch
directions; every immediately scoped switch window proves zero
settings/org/connect/mint mutations and zero `/api/` requests. A
backward-compatible optional `DialogContent.closeLabel` supplies the
localized accessible name for the built-in close control (defaulting to the
legacy English `Close`); AddOrgDialog passes it from its caller and the
patterns/primitives stay prop-driven with no locale hook import. The browser
harness covers AddOrg (S12 wide-light; S17
zh-narrow-light/en-narrow-dark/zh-wide-dark) states across the
observed 1440x900/390x844 light/dark combinations in both switch directions,
recording the actual `document.activeElement`, retained node identity, open state
and selection/value before and after each switch plus precisely scoped
switch-window request assertions (positive receipt 375/375 assertions, 30 PNGs,
recorded before THR-372 removed the help-drawer S6/S11/S16 cases and then the
dead command palette with its test-only probe and S9/S13/S18/S19 scenarios).
Both env gates are no-ops for every ordinary build. See
`docs/specs/2026-09-20-web-i18n-design.md`.


**W4d-1** translates KB chrome, including list/detail/candidates,
search/filter/breadcrumb/empty/loading/error/Retry, gated KB Compose labels and
its supported DialogContent close control. `VITE_ENABLE_KB_COMPOSE` remains
unchanged. Candidate/Compose errors are pure F1 category/raw descriptors rendered
through the current translator, so generated messages retranslate without
repeating a mutation; unknown codes and nonblank raw diagnostics remain verbatim,
while absent/blank diagnostics use the localized fallback. KB authored content,
type/topic/tags/slug/names/IDs remain byte-verbatim. Counts use explicit-locale
display plus plural objects. KB card/detail share relative-age rounding and
catalog units, with explicit unavailable display for invalid dates. Invalid KB
age displays `Age unavailable` instead of `NaNd`; F1 replaces synthetic HTTP
action failures with raw diagnostics or localized fallbacks. DrawerContent has no
closeLabel/control; Compose's DialogContent does, and is localized. The KB drawer
fits below 640px without changing desktop width. At that narrow breakpoint the
scrollable filter rail stacks above the feed, and the header actions stack below
the title so list copy stays readable; desktop retains the side rail and header
layout. Raw KB type badges retain their stored case (for example, `sop` rather
than `SOP`) in both locales instead of applying a CSS uppercase transform. `kb`
coverage is translated; `usage` is translated by W4d-2. W5b supersedes the
historical preview default with full browser resolution and bilingual
availability disclosure; native N0/N1 remain deferred. Browser evidence retains
representative KB list/detail/candidates rows in
`web/scripts/w4a-browser-evidence.mjs`. Final-head evidence is recorded in the
task handoff.

The standalone Shared Artifacts browsing page was removed under THR-392.
Legacy `/orgs/:slug/artifacts` URLs redirect to that org's Threads; bare
`/artifacts` URLs use the normal home/org selection. Shared upload/download/list
APIs and the CLI remain available. Thread artifact attachments continue using
`lib/api/artifacts.ts`; removing the browsing page does not change those links.

Shared Artifacts retention in threads (THR-417): a shared attachment
(`artifact_name`, no `thread_attachment_id`) shows its lifecycle from the list
route (`GET …/artifacts?prefix=`, exact name kept) in the attachment viewer
(`features/threads/SharedArtifactLifecycle.tsx`, with the pure presentation model
in `features/threads/sharedArtifactLifecycleModel.ts`; distinct module basenames
keep imports unambiguous on case-insensitive filesystems), on message chips and in the
rail Attachments list: expiry date, legacy 180-day grace, recoverable/deleted
and held `publication_pending` states, with only server-returned dates. The
viewer explains the 7-day recovery window and offers explicit Renew (active)
or Restore (recoverable) forms that POST `…/renew` / `…/restore` attributed to
`ARTIFACT_WRITE_AGENT`. Viewing, listing and Download never call either. Remote
targets show "renew/restore on {host}" copy because the remote surface denies
those routes. When the viewer's own file read is refused as expired/deleted
(410; a GET can move an active file to recoverable), the notice re-reads every
lifecycle projection for the org and offers no action until a read newer than
the refusal arrives. Success text is kept as data (action + expiry) and
translated at render. After a confirmed local Restore of expired HTML, the
viewer asks the user to close and reopen the file. Other formats retain
the existing access retry. Artifact byte reads use `cache: 'no-cache'` so the
fresh attempt reaches the daemon after a 410. Task-scoped thread attachments are unchanged.
When a projection carries `automatic_cleanup: false` the notice and chips say
automatic cleanup is off (the stored date is shown as metadata only) and the
recoverable copy promises no deletion date. Settings ▸ Organization ▸ Storage
(`features/settings/sections/SharedArtifactsCleanupStatus.tsx`) shows the org
toggle's status and dry-run visibility.


### Usage presentation locales (THR-118 W4d-2)

The Usage v1 page translates app-owned Workload/Efficiency labels, columns,
run types, statuses, comparison/coverage explanations, help, retry/stale/empty
copy, ARIA, counts and units through `usage.*`. Raw agents, CLIs, model names,
authored values and timezone identifiers remain verbatim. Window `*_local`
parts already describe org-local wall-clock time and never shift with viewer
TZ; UTC instants use the response timezone and explicit locale. Invalid-format
fallbacks keep their original behavior. Compare/cohort/default/manual selection
and all query/refetch/server metric semantics are unchanged; locale changes
preserve nodes, focus and selection without new API calls. Usage is translated. W5b enables full browser-language defaults; native N0/N1 remain deferred. Browser evidence:
`web/scripts/w4a-browser-evidence.mjs --slice usage` (ordinary bundle).

Settings uses four sub-nav links above the panel below640px, wrapping
without changing routes, labels, icons or active state. At640px and wider it
retains the rail/panel layout. Preferences uses local minimum sizing, wrapping
and narrow-screen padding; all copy remains visible and the API-independent
route/state/persistence contracts are unchanged.

## What is intentionally not in here

- Agent-callback endpoints (`/report-completion`, `/manage-agent`,
  `/manage-repo`, `/dispatch`, `/learning add|update|promote`, thread
  `/reply`, `/decline`, `/dispatch`, `/close-out`). Those are agent-subprocess
  only and would be a privilege-escalation if exposed in the browser.
- `--as-founder` impersonation surface for KB deletes. Stays TTY-gated in CLI.
- Multi-user concerns: login screens, account model, RBAC. Localhost only.

### Retired System Assistant

System Assistant is retired (THR-294): no dock, settings, API domain or Cmd/Ctrl-K
binding. Legacy files remain inert. Shared Composer and TypingBubble remain for
ordinary threads.

## Attachment transport ownership (THR-413)

`src/lib/attachmentTransport.ts` is the only entry for streaming a thread attachment to a media
element or a Download. Features never register the service worker, build an
`/attachment-stream/` address or hold file-sized Blobs for it. Transfers belong to the page, not
to the component that started them: a feature subscribes to a handle, retires its media address on
unmount, and leaves Downloads running. `public/attachment-stream-worker.js` is plain JavaScript
served as is; its protocol number must change together with `attachmentTransportBrowser.ts`.
Desktop shells install their own adapter and never register the worker. See the
[browser delivery contract](../docs/agent-guides/browser-attachment-delivery.md).

## Thread list cache ownership (THR-289)

`useThreadsInfiniteList` observes committed page data under each provider's existing thread-list key family; legacy `useThreadsList` remains available. Real keys include org/status/page size, and the prototype uses its isolated provider client/module store. Shared request ownership is scoped to the QueryClient/key and survives multiple mounted consumers. Refresh stages to prior depth outside the query cache and commits the replacement together. Optimistic pin retains shape and metadata and fences paging until authoritative reconciliation. No change to transcript queries or other domain caches.

Loaded inbox rows keep the newest accepted projection for each repeated thread ID, then use the complete active bucket comparator before literal subject-or-ID filtering. Open uses pin/numeric-ID/start/ID rank; Archived uses archive-or-start/ID rank; All uses global start/ID rank. This projection preserves each committed page’s authoritative totals, sample, cursor and termination metadata. Live movement can repeat IDs; only quiescent refresh/traversal promises the complete current set.


## Root-task Pause/Resume frontend (THR-292 PR2)

`hooks/tasks` forwards Pause and Resume to `DataContext.TasksApi`. Real providers
use the shipped tasks client; prototypes show unavailable evidence and refuse
mutations instead of simulating enforcement. The real detail selector preserves
the envelope's authoritative pause projection, falling back only to an actually
supplied record projection. Missing or unsafe frontend generation is unavailable,
never a synthesized unheld generation0.

All pause UI lives on Task detail only (founder THR-292 seq41/seq45). The Tasks
page mounts no standalone pause overview and its list rows render no pause
controls, state labels, drain evidence, blockers or inherited-root explanation;
the JSON/API list projection still carries `pause`, and the org-scoped
`GET /tasks/pause-overview` stays a supported API/CLI/TS-client contract with no
rendered web consumer. On detail, controls render only for actual NULL-parent
eligible roots beside the existing lifecycle/action area. Descendants link their
actual projected root; terminal drain diagnostics remain visible without terminal
control revival. Each deliberate action posts its displayed generation with the
selected org and actual root ID; a shared pending mutation key suppresses repeats.
The provider does not retry mutations or send an opposite action; success/refusal
invalidation refreshes all task-list families and all task details in the
originating org. Existing shared HTTP authentication recovery remains unchanged;
a401 can bootstrap and retry once at that transport boundary.

English and Simplified Chinese ship together. Locale changes keep stable nodes,
query keys and mutation ownership. UI/transport fixtures and browser screenshots
prove their observed boundary only, never backend Pause enforcement or safe restart.

## Task attribute definitions (THR-390 PR6)

Settings › Task attributes (`features/settings/task-attributes/`, behind
`task_attributes_ui`) manages org-defined task attribute definitions over the
PR2 client `lib/api/taskAttributes.ts`. Data flows through the `taskAttributes`
`DataContext` slice (`_real-task-attributes.ts`, `_mock-task-attributes.ts` with
the type-only fixtures in `_task-attribute-fixtures.ts`) and
`hooks/task-attributes.ts`. Query keys are `[org, 'task-attributes', …]`; none
of these reads has a `refetchInterval`. The section sits in its own
`NativeRecoveryFence`, which keeps it mounted but hidden during a native
recovery state; the list read and the per-row definition reads are disabled
while that state is active (no definitions request, also when a cached list is
still loaded) and run once Retry clears it.

- **Authority is server-reported only.** The list's top-level `editability`
  decides whether row actions are offered; each row's own
  `GET …/definitions/{id}` (at most 4 in flight) then enables or disables its
  Edit/Archive. Dialogs re-read the definition on open and gate Save/Archive on
  that read being a settled success (MEM-300). `archived` and `first_used_at`
  drive badges, tabs and counts only, never a control.
- **Stable keys (PR10).** Create sends name/type/optional description and
  constraints, never `key`. The create API type permits an explicit key for
  backward compatibility; the stored Definition still requires it. Edit renders
  one read-only key row in both structural-editability states and never sends
  `key`. Renaming the display name never changes the key. The advanced
  pre-first-use explicit API key-change exception remains server-owned.
- **Write outcomes.** Definite responses render the PR2 envelope; name-key
  generation exhaustion points to the visible name input. Stable-ID edit and
  archive keep full-field/version reconciliation. A keyless create lost or
  unreadable response, or any 5xx (including post-forward 502 `incomplete_body`),
  stays unknown: no 5xx status/code alone proves no effect. Native owner
  admission refusal remains retryable because it occurs before the write
  callback runs; validation 4xx handling is unchanged. The list can never attribute Saved or
  Not saved, even with identical rows, metadata changes or a delayed POST.
  Save/Enter/Retry are blocked. Check list displays the current definitions
  without changing that outcome. After successful observation in this unknown
  episode, explicit Acknowledge and close forgets only this owner without a
  saved/failed claim and closes the editor. Failed/cancelled checks keep the hold.
  A new deliberate create after acknowledgement may duplicate an unknown commit;
  no idempotency is promised.
- **Owner custody.** Every create/edit/archive uses `owner.track` and native
  admission. Only the keyless-create owner opts into typed acknowledgement.
  The registry binds successful Check list to its unknown ticket/episode;
  acknowledgement deletes that owner rather than reconciling it as saved or
  not_saved. Shared hold-panel handlers expose the same Check list and
  Acknowledge actions. `NativeOwnersBridge` already routes close/Quit through
  this gate and re-reads remaining owners before answering; schema-2 counts
  and all other owners' semantics stay unchanged. Own late success before
  acknowledgement settles its retained unknown ticket; after acknowledgement
  ticket/check settlement cannot resurrect it, and the editor suppresses a
  late success notice while refreshing the list. No list-based create
  reconciliation helper remains. See the finite
  [safety model](../docs/specs/formal/attribute-keyless-create/README.md).
- **Exact numeric bounds.** A whole-number bound outside the JS safe-integer
  range is refused in the editor before sending (it would round), whether
  newly typed or an unchanged existing bound that a structural edit would
  re-send; a name/description-only edit leaves such a bound untouched.
- **Version actor contract.** PR2 definition writes are human-only
  (`_require_human`) and the store audits every version with actor `founder`,
  so the definition-version actor is derived from that contract and rendered
  with `useIdentityPresentation().label('founder')` (never a literal name;
  the hook falls back to the canonical `founder` ID). If agent-authored
  definition writes are ever allowed, the server must add an actor field to
  version reads **first**. Residual for PR7/PR8.

## Task attribute values (THR-390 PR7)

Task detail › Attributes (`features/tasks/attributes/`, behind
`task_attributes_ui`) is a card in the `TaskStatusCard` rail, mounted only
inside a loaded task and given the task ID, never its status. Data flows
through the `taskAttributeValues` `DataContext` slice
(`_real-task-attribute-values.ts`; `_mock-task-attribute-values.ts` with the
type-only SYNTHETIC fixtures in `_task-attribute-value-fixtures.ts`) and
`hooks/task-attribute-values.ts`, over the PR2 client
`getAttributes`/`saveAttributes`. The query key is
`[org, 'task-attribute-values', taskId]`, disjoint from PR6's definition keys;
it has no `refetchInterval` and waits during a native recovery state. One
`GET /tasks/{id}/attributes` snapshot feeds the card, the editor and the
history; the separate history endpoint is not used.

- **Rows.** The card lists every item in `attributes[]`: all active
  definitions, plus archived ones the server includes because they have
  evidence. Unset rows read "Not set" with the server `provenance`
  (`definition_added_later` is never relabelled "not supplied before
  dispatch"). `timing_unknown` has no badge and leaves the saved value visible.
  An empty list reads "This org has no task attributes."
- **Authority is server-reported only** (`model.ts`). The task-level and
  per-field `editability` decide every control; refusal copy is keyed only by
  `refusal_reason.code` and is the same on the card, at editor entry and after
  a refused save. There is no status-derived rule. Archived fields are
  read-only rows.
- **Editor.** Re-reads on mount and gates Save on that read being a settled
  success (MEM-300), rechecked at the callback. One Save sends one PUT with
  only the changed writable fields, each with its read `expected_version` and
  `expected_revision` (per-field CAS; PR2 has no task-wide revision). Numeric
  text, trimmed of outer whitespace, must be plain decimal (no `0x`/`0b`/`0o`,
  `Infinity`, `NaN`, `_` or inner spaces) and is only parsed; other text, and
  text that a JS number cannot hold exactly (for example `9007199254740993`),
  is refused before sending with a per-field error and the draft kept; the server's 422 is the validation authority. Outcomes:
  409 keeps the draft, names the actor/time of the latest event for a value
  revision conflict, uses neutral copy for a definition change, and keeps a
  newly archived field read-only with "Your draft · not saved" until the dialog
  closes; Reload latest adopts the fresh read and keeps drafts whose field
  revision did not move. 422 maps `changes.<i>.value` to fields with an error
  summary; 403 switches to the server refusal; 5xx is a definite failure with
  Try again; a lost response is "Save outcome unknown" until Refresh to check.
  The editor is a `tasks.attributes` config owner, so writes go through
  `owner.track` and closing/navigation asks the owner gate. The card is keyed
  on org + task, and the editor baseline is bound to the identity it was read
  for, so no card/dialog state, baseline or draft survives a task change
  (for example browser Back between cached tasks).
- **History.** Per-field append-only events (When, Who, Attribute, Old, New,
  Rubric version, optional Note), the admission ("Before first dispatch")
  table and Original/Current pairs. Who uses `identity(actor_id, kind)` with
  the kind and the "(Founder)" suffix taken only from `actor_kind`. For
  `timing_unknown`, the en/zh-CN catalog explains that the value's timing before
  dispatch cannot be confirmed, including unavailable-history states.

### Sequential run list pages (D34)

`hooks/workflows.ts` keeps one current 32-run page for Runs/task banners, with
opaque cursor in the query selection. Next replaces the page; Refresh resets to
page1; org/task changes reset navigation and abort/evict old queries. Every page
uses the existing sequential admission/refusal generation and late-org guards.
There is no total count or historical snapshot; the banner count names this page.
Settings and original-operation receipt parsers keep their exact-key contracts.
