# Original operation GETs

`OriginalCheck` models one invocation of the Save or Setup receipt lookup in
`web/src/lib/api/workflowSequential.ts`. The pin is the generation observed at
entry. Zero represents an unknown generation. A switch can occur during the
journal read, bootstrap, response or status refresh. Each switch uses a fresh
generation, including when returning to a previous selection.

`Dispatch` represents the last generation check and the fetch in
`web/src/lib/api/client.ts`. Only operation GETs enter `sends`. `Reply` covers
the first 401 refresh in `request` and the native transient replies in
`schemeFetch`. A native 409 also enters `Status`. `OriginalOnly` requires every
send to match the entry pin and permits a second send only after a first 401.

This finite safety check covers one key and up to three generation changes.
It assumes the caller has selected the original. It makes no claims about
issuer identity, authorization, settlement or liveness. The Node bridge tests
check exact counts, routes, receipt handling and unrelated read behavior.

With the [pinned TLC jar](../../task-lifecycle/README.md#run-tlc) in task scratch,
copy the model and config into a fresh scratch directory and run there.

```sh
/usr/bin/java -XX:+UseParallelGC -Xmx512m -cp "$TMPDIR/tla2tools.jar" tlc2.TLC -workers 1 -fp 0 -seed 1 -metadir "$TMPDIR/states-current" -config current.cfg OriginalCheck
```

TLC 2.19 checked 95 generated states, 48 distinct, depth 7, exit 0.
For negative controls, change `Fault` in a scratch config and use a fresh
state directory each time. With `"refetch"`, a 429 permitted a second GET.
With `"repin"`, the first GET went to the replacement generation.
Both violated `OriginalOnly` with exit 12.
