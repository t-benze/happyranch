# Custody journal read-fault venue (B05 / P11c)

For rendered composers, real HTTP admission, Send/viewer and reload assertions,
use the [shipping-page browser group](shipping-attachment-page.md). That group
is separate from this diagnostic; its existence is not an executed PASS.

This is route (a): bundle the production custody module and its imports with
the existing locked Vite toolchain, then load that bundle in a fresh Node
process with a throwing storage stub. It avoids Node type stripping's
`ERR_MODULE_NOT_FOUND` on the extensionless `threadDraftSettlement` import.
It does not rewrite imports, mock production modules, or use Vitest.

The production journal uses **sessionStorage**, as specified in
[the attachment contract](../../specs/2026-12-04-large-thread-attachments.md).
The B05 brief's localStorage label is not the journal's storage API. The probe
installs separate, counted stubs for both stores before importing production
code; only reads of the custody key throw `DOMException(..., 'SecurityError')`.
The read counters identify which store was actually exercised.

## Prerequisites

- An authorized task worktree at the exact candidate SHA supplied to QA.
  Record `git rev-parse HEAD`; the maker baseline was
  `bb09ea71148797bb703ef766f34dcd07458603ee` on
  `task/TASK-20531-integration`. Final acceptance needs its own reviewed head.
- Node matching the repository `.nvmrc` (Node 24 at this baseline), npm, and
  the existing lockfile dependencies installed with `cd web && npm ci`.
  Use a HappyRanch job for installation if its duration is uncertain.
- A writable task-owned `TMPDIR`. No daemon, runtime copy, browser, display,
  network endpoint, credential, large fixture, or feature enablement is needed.

Run the following in **bash**, from that worktree's repository root. Keep the
same shell for setup, launch, and teardown. Bundles and generated scripts stay
in the private task scratch directory; nothing is written to `web/dist`.

## Exact launcher recipe

```bash
set -euo pipefail
: "${TMPDIR:?Use the current task TMPDIR}"
git rev-parse HEAD
node --version
umask 077
VENUE_DIR=$(mktemp -d "$TMPDIR/custody-read.XXXXXX")
export VENUE_DIR
cat > "$VENUE_DIR/launch.mjs" <<'JS'
import { mkdtemp } from 'node:fs/promises';
import { createRequire } from 'node:module';
import { dirname, join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const root = resolve(process.argv[2]);
const web = join(root, 'web');
const requireWeb = createRequire(join(web, 'package.json'));
const viteEsm = join(dirname(requireWeb.resolve('vite/package.json')), 'dist/node/index.js');
const { build } = await import(pathToFileURL(viteEsm).href);
const bundleDir = await mkdtemp(join(process.env.VENUE_DIR, 'bundle-'));
await build({
  configFile: false,
  envFile: false,
  root: web,
  publicDir: false,
  resolve: { alias: { '@': join(web, 'src') } },
  build: {
    outDir: bundleDir,
    emptyOutDir: false,
    minify: false,
    target: 'esnext',
    lib: {
      entry: join(web, 'src/shared/threads/unresolvedUploadCustody.ts'),
      formats: ['es'],
      fileName: () => 'custody.mjs',
    },
  },
});
console.log('B05_BUNDLE_READY');

const custodyKey = 'happyranch.threadUploadCustody.v1';
const calls = { sessionStorage: [], localStorage: [] };
for (const name of Object.keys(calls)) {
  const values = new Map();
  Object.defineProperty(globalThis, name, {
    configurable: true,
    value: {
      getItem(key) {
        calls[name].push({ method: 'getItem', key });
        if (key === custodyKey) {
          throw new DOMException('B05 synthetic custody read refusal', 'SecurityError');
        }
        return values.get(key) ?? null;
      },
      setItem(key, value) {
        calls[name].push({ method: 'setItem', key });
        values.set(key, String(value));
      },
      removeItem(key) {
        calls[name].push({ method: 'removeItem', key });
        values.delete(key);
      },
    },
  });
}
const { custodyJournal } = await import(pathToFileURL(join(bundleDir, 'custody.mjs')).href);
// ThreadUploadQueue calls records() at module load; reach that same journal
// read boundary without mounting a UI or fabricating a controller.
const records = custodyJournal.records();
console.log('B05_FIRST_ASSERTION_POINT', JSON.stringify({
  moduleLoaded: true,
  records,
  status: custodyJournal.status(),
  admitsNew: custodyJournal.admits('b05-new-controller'),
  calls,
}));

// Optional later QA observation; the maker smoke does not execute this branch.
if (process.argv.includes('--observe-after-write')) {
  custodyJournal.record('b05-synthetic-controller', {
    v: 1, instanceId: 'b05-synthetic-controller', slug: 'qa-only',
    scope: 'thread:THR-QA', identity: 'qa-target', send: null,
    rows: [{
      rowId: 'qa-row', name: 'synthetic.txt', sizeBytes: 1,
      operationId: 'qa-operation', state: 'unknown',
      destination: { kind: 'thread', thread_id: 'THR-QA', draft_id: 'qa-draft' },
    }],
  });
  console.log('B05_AFTER_WRITE_OBSERVATION', JSON.stringify({
    status: custodyJournal.status(),
    admitsNew: custodyJournal.admits('b05-new-controller'),
    calls,
  }));
}
JS
node "$VENUE_DIR/launch.mjs" "$PWD"
```

The smoke stops at `B05_FIRST_ASSERTION_POINT`. Its exit code reports whether
the launcher reached the observation boundary; it does **not** assert product
correctness. Preserve stdout, stderr, exit code, Node version, and candidate SHA.
An import/build error or missing marker is a venue failure, not an oracle pass.
Do not count the previous unbundled Node import failure as regression evidence.

Expected marker and raw observation at the maker baseline (Vite also prints
build progress and dependency warnings):

```text
B05_BUNDLE_READY
B05_FIRST_ASSERTION_POINT {"moduleLoaded":true,"records":[],"status":"unsaved","admitsNew":false,"calls":{"sessionStorage":[{"method":"getItem","key":"happyranch.threadUploadCustody.v1"}],"localStorage":[]}}
```

These values are observations to assess against the contract in independent
QA. There is no product PASS/FAIL assertion in this diagnostic launcher.

## Oracle reach and later QA

| Required oracle | What this route can observe | Limit |
| --- | --- | --- |
| Module/read load survives SecurityError | Production module import and its public `records()` load boundary reach the first marker with a counted throwing read. | Does not import or mount the shipping queue/page. |
| No restored/fabricated custody | Raw journal records returned after the refused read. | Does not exercise controller restoration or visible queue rows. |
| Live-queue warning and conservative admission | Raw journal `status()` and `admits()` decision. | Rendered `upload-custody-refused` warning, controller Begin/send fence, and actual request absence need the shipping browser venue; NOT RUN here. |
| Later successful write leaves unsaved sticky | The optional command below reports a completed stub `setItem`, status, and admission after the initial failed read. | Diagnostic journal observation only; no browser persistence or real upload. NOT RUN by the maker smoke. |

For separately authorized QA of the last row, use the **same route**, in a fresh
Node process, retaining the first and after-write observations:

```bash
node "$VENUE_DIR/launch.mjs" "$PWD" --observe-after-write
```

QA must inspect that `sessionStorage` actually received `setItem` before
interpreting the second status. The synthetic record stays in the in-process
stub only. This recipe supplies no rendered-warning or HTTP-admission proof;
those cells remain NOT RUN for this Node probe. The shipping-page group provides
the real-app execution path; retain its own per-case receipts.
Large uploads remain OFF in every live org. Do not start/restart a live daemon,
change its configuration, run Product E2E ad hoc, or post to THR-413 for this probe.

## Teardown and known limits

After saving the bounded transcript outside scratch, remove only this invocation's
generated directory, in the same shell:

```bash
rm -r -- "$VENUE_DIR"
unset VENUE_DIR
```

No process survives the Node command; stubs and journal state die with it.
Each launch creates a new bundle and fresh module state. Missing locked Vite
dependencies must be reported or installed by the documented `npm ci`; do not
use `npx` to fetch an alternate toolchain. Vite config/env-file loading is
disabled for this diagnostic build, with the production `@/` alias supplied
explicitly. This is not the shipping web build, a browser environment, a
cross-tab/reload test, a positive control, or integrated P11c acceptance.
