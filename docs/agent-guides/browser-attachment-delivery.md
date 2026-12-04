# Browser attachment delivery (THR-413 P7)

How the loopback web app plays or downloads a thread attachment of up to
1,000,000,000 bytes without holding the file in memory. Design:
[large thread attachments](../specs/2026-12-04-large-thread-attachments.md#browser-authentication-playback-and-download).
No screen uses this yet; the attachment viewer keeps its existing Blob path until P9.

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
Nothing else is retried. A slice that closes early ends the body with an error, never an end of file.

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

**Long Downloads.** A browser may stop a worker that gets no event for a while, even during a
response. Two things send it one about every 15 seconds while a response is open: the page's
answer to the worker's ping, and the page's own status poll for a Download. In a 470-second Download with
slices of up to four minutes, Firefox 161 needed one of the two (either was enough) and Chrome 151
finished even without both. If a browser stops it anyway the page reports
`interrupted`. Chrome also marks the file failed. **Firefox lists the cut-off file as
completed**, so `interrupted` copy must tell the user to delete that file.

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

## Checking a change

`web/scripts/attachment-transport-browser-cases.mjs` drives the installed Chrome or Firefox
against the disposable daemon from `web/scripts/attachment-transport-venue.py`. It is not a
required check. Safari has not been tested.
