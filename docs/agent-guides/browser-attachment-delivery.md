# Browser attachment delivery (THR-413 P7)

How the loopback web app plays or downloads a thread attachment of up to
1,000,000,000 bytes without holding the file in memory. Design:
[large thread attachments](../specs/2026-12-04-large-thread-attachments.md#browser-authentication-playback-and-download).
The thread attachment viewer uses it for files over 10 MiB (P9, see [The viewer](#the-viewer-p9)).

| File | Owns |
| --- | --- |
| `web/src/lib/attachmentTransport.ts` | The one interface screens call, and the seam a desktop adapter installs |
| `web/src/lib/attachmentTransportTypes.ts` | Sources, states and error codes |
| `web/src/lib/attachmentTransportBrowser.ts` | The owning page: registrations, bearer answers, transfer states |
| `web/public/attachment-stream-worker.js` | `/attachment-stream/<key>` only: bounded daemon reads, checked, then streamed |

## Boundaries

- **Origin.** Only the loopback web app (`http://127.0.0.1` or `localhost`), where browsers
  allow service workers. Elsewhere, or when the worker is missing or not in control, the
  transport reports unavailable. There is no cookie, URL bearer or Blob fallback.
- **Interception.** The worker has root scope so it controls the thread page, but it answers
  only same-origin `/attachment-stream/` requests. It never serves or caches the app, so an old
  worker cannot show an old app. It is registered on first use, never at startup and never in a
  desktop shell.
- **Server.** The daemon never serves that path: `web_static.py` answers 404, not the app page.
  Download navigates a hidden sandboxed frame, so a refusal cannot replace the app. (The Vite dev
  server answers unknown paths with its index page; the frame cannot run it and the page reports
  `not_intercepted`.) Browser pages carry no CSP, so no `worker-src` is needed; the shells' own
  CSP is unchanged.
- **Custody.** Registrations live in worker memory only. The worker asks the live owning page for
  the existing bearer before each daemon request; every daemon access check still runs.
- **Address.** The key is 256 random bits. It is local dispatch, not a credential.

## Reads

Every daemon request is one `Range` of at most 2 MiB with `If-Range`. The worker reads the slice
completely and checks 206, exact `Content-Range`, length and the strong ETag before passing any
byte on. The request is then over, so a paused player or a paused browser download holds none of
the daemon's four read slots, and at most one slice waits in the worker. One slice is in flight
per registration. A 429 is retried six times over about 20 seconds; a 401 gets one fresh bearer.
Nothing else is retried by the transport. On top of that, the P9 viewer retries a busy media
identity read twice more itself (after 2 s, then 4 s) and then shows Try again. A slice that closes early ends the body with an error, never an end of file.

## Download

A registration is consumed by its first matching navigation and expires after 30 seconds unused.
Browsers give that navigation no client ID, so it is not required. Chrome and Firefox add
`Sec-Fetch-Site` after the worker, so besides refusing `cross-site` when present the worker
requires a same-origin referrer; a refusal does not use the key up.

| State | What the UI may say |
| --- | --- |
| `preparing` | Preparing. The first read of a large file can take seconds |
| `started` | Download started |
| `delivered` | Handed to the browser. Never "Saved": the page cannot see the file being written |
| `saved` | Saved. Desktop adapters only, when they observed completion |
| `failed`, `interrupted` | It did not start, or it stopped part-way |
| `cancelled`, `unknown` | Stopped by the user, or contact was lost |

Closing a viewer keeps a Download. Leaving the page, or `retireAll()`, stops it.

**Retirement.** A Download, a media registration or an identity read belongs to the page from the
call that starts it, before its first await. `retireAll()`, leaving the page, a target change and
`cancel()` therefore also end work that is still being prepared: nothing is registered or navigated
afterwards, no bearer is answered, and a registration that already reached the worker is retired
there, also when its reply was lost. An ended `registerMedia` or `identify` rejects with `retired`.
Model: [browser transport](../specs/formal/thread-files/browser-transport/README.md).

**Long Downloads.** A browser may stop a worker that gets no event for a while, even during a
response. Three things prevent that while a Download is open: its fetch event stays open until the
body ends (`waitUntil`), the page answers the worker's ping every 15 seconds, and the page polls its
status as often. With none of them Firefox 161 stopped the worker after 60 seconds.

**If the browser kills the worker anyway.** The page reports `interrupted` with `worker_stopped` at
its next check, within about 16 seconds. Chrome marks the file failed. **Firefox can list the
partial file as complete**, under its final name: it ends the body like a normal end of file. Firefox
161 did so with and without `Content-Length`, as 200 or 206, chunked or gzip-encoded, and with byte,
transform and page-made streams. So the copy for `interrupted` must tell the user to delete that file.
Every other ending (cancel, retirement, reload, navigation, a closed tab, lost access, a changed
source, an early close, a stall) leaves no finished file in either browser.

## Media

A media address answers only its owning page (`clientId`), never a navigation, and supports
repeated `Range`, `If-Range` and `HEAD` until it is retired. A paused player lets the browser stop
the worker; on the next request the worker asks the requesting page, which registers its own live
media again. A Download key is never restored.

## Worker updates

A new version waits. Before each use the page asks the running worker to step aside, which it does
only when no tab has anything registered or open; then the new version takes over. A Download in
progress finishes on the old version. When page and worker protocol numbers differ the transport
reports `worker_version`; reload, or finish the transfers in the other tabs.

## The viewer (P9)

`web/src/features/threads/AttachmentViewer.tsx` is the only screen that calls the transport. It
imports only `attachmentTransport.ts`.

- **Which files.** Files over 10,485,760 bytes (`STREAM_THRESHOLD_BYTES` in
  `web/src/lib/attachmentPreview.ts`) play and download through the transport. Smaller files, and
  files whose size is unknown, keep the Phase 1 Blob paths and preview budgets unchanged. Large
  text, images and PDFs keep their Phase 1 bounded preview or "too large" notice with Download.
- **Media.** `availability()`, then `identify()` (the viewer shows "Preparing playback" while the
  daemon hashes a first read), then `registerMedia()`. The element gets the registered address
  with `preload="metadata"`; the viewer never calls `play()`, so seeks and Try again while paused
  stay paused. The address is retired on close, a source change and Retry. A failed read shows the
  reason with Try again, which reloads the element at the same position; the transport returns to
  `ready` after the next good read. A busy identity read is retried twice more by the viewer
  (2 s, 4 s) after the transport's own 429 retries, then shows Try again.
- **Download.** `startDownload()` runs in the click. The handle is kept in a page-level store
  keyed by org, thread and attachment, outside the viewer, so closing or reopening the viewer
  keeps and shows it. Closing the viewer or moving between pages of the same org keeps it.
- **Leaving the org.** `useAttachmentOrgOwner(routeOrg)` (exported by the viewer) is mounted by
  the app shell (`AppShell` in `web/src/routes.tsx`), which stays mounted across every org page and
  the org-less routes (`/`, `/onboarding`, `/settings`, not found); `routeOrg` is the URL's
  `/orgs/:slug` match, else `null`. When it changes away from an org, to another org or to an
  org-less route (including in-app Back), it calls `retireAll()`, so that org's Downloads (also
  one still preparing, which then never registers or navigates) and media addresses stop even when
  no viewer or Threads page is mounted. Re-entering the same org later resumes nothing. The shell
  itself unmounting retires too. Closing the viewer, same-org page changes and an `OrgLayout`
  re-render or remount for the same org do not. A viewer opened under an org that is not the
  active one never starts a new Download.
- **Refusals.** A streamed Download or a registered media read refused with `unauthorized`,
  `access_denied` or `not_found`, in the access generation it was launched in, ends that
  generation like a Phase 1 refusal: the pending preview is aborted and its late body dropped,
  the media address is retired, and the viewer shows the existing access state. For HTML the
  viewer removes Download and preview Retry. Other formats keep Download disabled. In either
  case an `interrupted` Download keeps its delete-and-download-again guidance. A refusal
  superseded by Retry or a source change, or arriving after the viewer closed, is dropped.

Download copy by state:

| State | Viewer copy |
| --- | --- |
| `preparing` | Preparing download, with Cancel |
| `started` | Download started, bytes of size, with Cancel |
| `delivered` | Handed to your browser; check its download list. Never "Saved" |
| `saved` | Saved (only a native adapter reports it) |
| `failed` | Did not start, with the reason and Try again (no button for 502 `attachment_response_too_large`, unavailable or reload reasons) |
| `interrupted` | Stopped part-way: the file is incomplete even if the browser lists it as finished; delete it and download again |
| `cancelled` | Download cancelled |
| `unknown` | Could not confirm; check that the saved file has the exact byte size |
| `failed` with `retired` | Nothing: the user left |

Reason copy: `insecure_origin` asks to open HappyRanch at 127.0.0.1 or localhost; `worker_version`
and `worker_updating` ask to let other tabs finish and reload; `busy` and `attachment_reads_busy`
say too many files are being read; `unauthorized`/`access_denied`, `not_found` and
`source_changed` have their own copy; everything else says the connection broke. The keys are
`threads.attachmentViewer.{stream,transfer,media}.*` in the en and zh-CN catalogs.

## Checking a change

`web/scripts/attachment-transport-browser-cases.mjs` drives the installed Chrome or Firefox
against the disposable daemon from `web/scripts/attachment-transport-venue.py`. It is not a
required check. Safari has not been tested.
