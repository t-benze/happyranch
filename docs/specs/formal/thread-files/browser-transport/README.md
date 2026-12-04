# Browser attachment transport: ownership, retirement and hand-over

THR-413 P7. A finite model of one page with one Download key and one media key, the stream worker
that the browser may stop at any time, and one hand-over to a new worker version. TLC results are
review evidence under the
[coding practice rules](../../../../agent-guides/contracts/coding-practice-rules.md), outside
required CI (THR-291). Behavior: [browser attachment delivery](../../../../agent-guides/browser-attachment-delivery.md).

## Source correspondence

| Model | Shipping source |
| --- | --- |
| `Start`, `Continue`, `Register`, `Registered` | `web/src/lib/attachmentTransportBrowser.ts`: `startDownload` (`run`) and `registerMedia`. Each `phase` is one await: target, worker, identity, worker again, register reply |
| `owned`, `EarlyOwnership` | The `owned` map. `TRUE`: the entry is set in the call itself. `FALSE`: as at `bf220b69`, after the first await (Download) or after the register reply (media) |
| `Retire` | `cancel`, `retire`, `retireAll`, `pagehide` and a target change, which all end an owned entry and post `retire` once a register message was sent |
| `ReplyTimeout` | `askWorker` gives up after 10 s while the registration may exist |
| `AnswerBearer`, `AnswerRestore` | `answerBearer` (its last check and the reply are one step) and the `reregister` answer |
| `Receive` | The worker's `message` listener; page messages arrive in order |
| `Serve`, `AskRestore`, `Restore`, `AskBearer`, `Read`, `Refused`, `Finish` | `web/public/attachment-stream-worker.js`: `serve`, `serveDownload`, `serveMedia`, `askOwnerToRegister`, `bearer`, `readSlice`/`checkedBody`, `finish`. `Read(k, FALSE)` is any refused, short or wrong slice |
| `Expire`, `Stop` | The 30 s timer of an unused Download; the browser stopping the worker, which loses all its memory |
| `Yield`, `Activate`, `HoldEnds` | `yieldToUpdate` and `adoptUpdate`, then `skipWaiting` in the new version |

## Checked properties

- `ConsumedOnce`: a Download key is consumed at most once, also under replays and restarts.
- `NoAnswerAfterRetire`, `NoHandOverAfterRetire`: after its end a key gets no bearer, and its
  address is given to no frame or player.
- `NoReadAfterRetire`: no read starts once the worker has processed the retire message. A bearer
  answered before the end may still be used while that message is on its way.
- `NothingLeftBehind`: when its messages and exchanges are done, an ended key is registered nowhere.
  This includes a lost register reply and media restored while the page retires it.
- `DeliveredOnlyWhole`: `delivered` implies that every slice was verified, for a key consumed once.
- `UpdateOnlyWhenIdle`: a new version takes over only with nothing registered and nothing open.

## Abstractions

- Two slices stand for any file; bytes, headers, ETags and the 2 MiB bound are not modeled. Neither
  is what the browser writes to disk: after `Stop`, Firefox may keep a cut file as completed.
- One response per key and one page. Other tabs, the crash cleanup in `yieldToUpdate`, busy and 401
  retries, pings and real time are left out. `Expire`, `Stop` and timeouts may happen at any step.
- `Activate` and `HoldEnds` exclude each other: the model assumes that an activate message arrives
  while the old worker still refuses registrations. The page sends it at most 5 s into that 10 s hold.
- Safety only. There is no fairness and no claim that a transfer ends. This is not a refinement proof.

## Run TLC

Use the pinned TLC 2.19 / v1.7.4 jar and `/usr/bin/java` from the
[existing recipe](../../task-lifecycle/README.md#run-tlc). Jar SHA-256:
`936a262061c914694dfd669a543be24573c45d5aa0ff20a8b96b23d01e050e88`.
Keep the jar and the state directories in task scratch (`TASK_TMP`), outside the repo. From this directory:

```sh
/usr/bin/java -XX:+UseParallelGC -Xmx2g -cp "$TASK_TMP/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TASK_TMP/states-current" -config current.cfg BrowserTransport
/usr/bin/java -XX:+UseParallelGC -Xmx2g -cp "$TASK_TMP/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TASK_TMP/states-unsafe" -config unsafe-late-ownership.cfg BrowserTransport
```

`current.cfg` must exit 0 (12,519 distinct states). `unsafe-late-ownership.cfg` must exit 12 at
`NoAnswerAfterRetire`: media is retired while its register reply is on the way, the retirement is
lost, and the page then answers the bearer for it.
