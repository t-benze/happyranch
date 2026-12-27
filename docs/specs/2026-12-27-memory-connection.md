# Memory Settings connection test

THR-438 #123–125 covers a server API for explicitly testing an embeddings service.
The feature remains off. There is no Memory Settings UI or change to keyword
recall, prompt construction, audit, telemetry or task startup.

## Before sending

Show the owner the exact destination, model and region. Explain that **Test
connection sends “The orchard opens at dawn.” to that service and may incur a
charge**, even if the test times out or the owner cancels after sending. The
provider also receives its dedicated key in the Bearer header. No note, task
brief or org identity is included. Only use a service the owner trusts with that
key. TLS verifies endpoint identity. Review the provider’s data handling separately.

## Request

Use one explicit `POST /api/v1/orgs/{slug}/settings/memory/test` with the existing
founder bearer and an available org. The current shared OS account and daemon
bearer do not distinguish people. Roles and session IDs grant no authority.

This browser API is local to the owner's machine. The Python gateway has no
allowlist entry for the POST. On macOS, `HomeConnector` uses `SurfaceAllowList`
to reject the POST with HTTP 403 before reading the daemon credential or
forwarding a request, even for a paired device. Remote Settings reads remain
available.

Submit a UTF-8 JSON object of at most 16 KiB. Supply `provider`, `model` and a
fresh dedicated `api_key` of 1–4096 visible ASCII characters without spaces.
Only Qwen takes `region`. Only Custom takes `base_url`. Duplicate or additional
fields, including sample overrides and activation requests, are refused.

| Provider | Model | Region | HTTPS base | Width |
| --- | --- | --- | --- | --- |
| `openai` | `text-embedding-3-small` | — | `api.openai.com/v1` | 1536 |
| `openai` | `text-embedding-3-large` | — | `api.openai.com/v1` | 3072 |
| `qwen` | `text-embedding-v4` | `beijing` | `dashscope.aliyuncs.com/compatible-mode/v1` | 1024 |
| `qwen` | `text-embedding-v4` | `singapore` | `dashscope-intl.aliyuncs.com/compatible-mode/v1` | 1024 |
| `qwen` | `text-embedding-v4` | `hong-kong` | `cn-hongkong.dashscope.aliyuncs.com/compatible-mode/v1` | 1024 |
| `custom` | Owner's model ID | — | Owner's full HTTPS base, including any path prefix | 1–8192 |

See the [OpenAI API](https://developers.openai.com/api/reference/resources/embeddings/methods/create/),
[default dimensions](https://developers.openai.com/api/docs/guides/embeddings/),
[Model Studio API](https://www.alibabacloud.com/help/en/model-studio/text-embedding-synchronous-api)
and [regional gateways](https://www.alibabacloud.com/help/en/model-studio/base-url).
Use a matching regional credential. For workspace-specific gateways, supply
the exact compatible base as Custom. There is no automatic substitution.

Custom accepts a public DNS name or public IP with an optional port and
unescaped path segments containing ASCII letters, digits, dot, underscore,
tilde or hyphen. Include `https://` and omit the final `/embeddings`. The base
is limited to 2048 characters. Userinfo, dot segments, query strings and
fragments are refused. Model IDs use 1–256 ASCII letters, digits or
`._:/@+-`. Check carefully before submitting a different host or path.
Supply the key anew on each request. A stateless API cannot tell whether
someone manually supplied the same value again.

## Exchange and outcome

Screen the destination, model, key and fixed text against current org secrets
before resolving the host. A locked unreadable snapshot or unavailable check
stops the test. A usable retained key still screens. Reject private or mixed
DNS answers. Connect once to one vetted numeric address, check the peer and
verify TLS against the chosen hostname with the packaged CA bundle. Ignore
environment proxies, credentials and CA overrides. No redirects or retries.

Append `/embeddings` to the base path, allowing one trailing slash. The POST
contains exactly `model`, the fixed string as `input` and `encoding_format` set
to `float`. The five-second request budget covers body reading, screening,
resolution, connection and response. A native resolver or store read may
finish after cancellation but cannot then initiate a send. The HTTP response
limit is 256 KiB including framing. Require HTTP 200, the selected model and
one data item with integer index zero and a finite numeric vector of the
expected width with finite nonzero norm.

Success returns only `{"dimensions": 1024}` with the observed width.
Responses use `Cache-Control: no-store`. On failure read `detail.code`.

| Code | Action |
| --- | --- |
| `unauthorized`, `not_found`, `org_unavailable`, `request_refused` | Check local owner access and the active organization. |
| `invalid_request`, `request_too_large`, `unsafe_destination` | Correct the fields, use a separate key and check the public HTTPS address. |
| `org_secret_content_refused`, `screening_unavailable` | Remove sensitive values or restore access to screening before testing again. |
| `invalid_key`, `quota` | Check the key and region, or review the provider's usage limits. |
| `incompatible_service` | Verify the embeddings path, model and response format. Chat support alone is insufficient. |
| `tls_error`, `connection_failed`, `service_unavailable`, `timeout`, `disconnected` | Check certificate trust, connectivity and service health before another explicit attempt. |

The test saves no credential, vector, configuration or consent. It never
issues an activation proof. Future enablement must independently enforce
server-side binding to installation, org, exact provider, region, base path,
model, width and tested credential version. History, indexing, lookup and
release evaluation remain separate.
