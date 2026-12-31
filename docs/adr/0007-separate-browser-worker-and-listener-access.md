# 7. Separate browser control, scoped workers, and listener access

Date: 2026-10-16
Status: Proposed; retrospective description of existing implementation.
Decision authority: Project maintainer; explicit acceptance pending.

## Context and scope

Browser control, remote analysis, announcer/live input, and public listening
have different authority. [ADR 4](0004-server-mix-bus-and-stream-mode.md) already
records removal of secret stream URLs; [ADR 5](0005-a-station-owns-its-playout-chain.md)
distinguishes shared and station routes. This record covers those trust
boundaries, not a new multi-user role system or unrestricted Internet hosting.

This record reconstructs the current boundary from the linked implementation,
tests, and operational docs. Original decision dates and deliberations are not
established. The options below are tradeoffs for review, not historical claims.

## Proposed decision and constraints

Keep browser pairing sessions, scoped machine credentials, and listener
surfaces separate. Apply the request policy before protected handlers consume
untrusted bodies or touch files.

- Anonymous loopback and authenticated LAN operation remain distinct modes.
  Non-loopback security requirements, Host/Origin validation, body limits,
  rate limits, TLS/proxy posture, and session rules are defined in the threat model.
- Paired browser control is server-wide. Analysis-worker credentials authorize
  only worker operations; announcer/live credentials are station-scoped where
  defined. A worker token must not become a browser-control credential.
- Public stream, status, player, request, and metadata routes expose only their
  configured listener capabilities; public listening does not grant control.
  Not every listener route is unconditionally enabled or anonymous.
- Route classification and station resolution must preserve the same security
  and request limits at default and named-station addresses.
- Audio decoding and uploaded names must stay inside supported local file/pipe
  boundaries; declarative PAL import must not execute uploaded text.

## Alternatives for review

- Separate credentials per capability: narrower authority and clearer
  revocation, with more policy paths to test.
- One shared token for control, workers, and listeners: simpler credential
  handling, but listeners or automation could gain station-changing authority.
- Full user/role infrastructure: could support independent operators, but adds
  identity and authorization requirements absent from the current product.

## Consequences and revisit conditions

New endpoints must declare their trust category and station/shared ownership.
Security fixes must consider aliases, WebSockets, uploads, and early rejection.
Revisit for independently authorized station operators or a changed deployment
boundary; do not infer either from the presence of multiple stations.

## Implementation and operational references

- [Threat model](../../THREAT_MODEL.md) is the detailed security policy and
  [operations](../operations.md#local-network-access) documents supported deployment.
- [Middleware](../../src/autodj/security.py), [pairing](../../src/autodj/pairing.py),
  [machine tokens](../../src/autodj/machine_tokens.py), and [station routes](../../src/autodj/station_routes.py).
- [Worker API](../../src/autodj/worker_api.py), [announcer breaks](../../src/autodj/breaks_api.py),
  [live routes](../../src/autodj/live_routes.py), and [decoder](../../src/autodj/stereo.py).
- [Public pages and requests](../operations.md#public-pages) and
  [announcer integration](../operations.md#announcer-breaks-dj-breaks-news-and-weather).

This documentation pass adds no runtime dependency, configuration switch, or
migration. Any future change to this boundary needs its own affected-path and
compatibility assessment.

## Current contracts

IDs are stable and are never recycled. Automated means an existing regression
test is mapped; structural validation does not execute it, prove platform
coverage, or accept this ADR. Manual and gap rows remain explicit obligations
or evidence limits. Narrative above retains rationale and scope.

| ID | Constraint | Method | Evidence |
| --- | --- | --- | --- |
| `ADR-0007-01` | Revoking a paired device removes its control authority without a server restart. | automated | `tests/integration/test_pairing_server.py::test_revoked_device_loses_api_access_without_server_restart`; `tests/unit/test_pairing.py::test_external_revoke_visible_while_wal_reader_holds_snapshot` |
| `ADR-0007-02` | Worker credentials stay worker-scoped; announcer tokens stay station-scoped. | automated | `tests/unit/test_worker_api.py::test_a_machine_token_opens_nothing_but_the_worker_routes`; `tests/unit/test_machine_tokens.py::test_an_announcer_token_is_bound_to_one_station` |
| `ADR-0007-03` | Pairing rejects untrusted origins and oversized bodies before creating a session. | automated | `tests/integration/test_pairing_server.py::test_pairing_rejects_untrusted_browser_origin`; `tests/integration/test_pairing_server.py::test_pairing_rejects_oversized_body_before_json_parsing` |
| `ADR-0007-04` | Default/named station route aliases preserve security and body limits. | automated | `tests/integration/test_station_routes.py::test_station_paths_security_matrix`; `tests/integration/test_station_routes.py::test_station_paths_keep_their_body_limits` |
| `ADR-0007-05` | A new deployment topology must respect the supported TLS/proxy and public-listener boundary. | manual | Review the threat model and deployment configuration: proxy secret configured, client identity and secret headers stripped at the gateway, backend not published, browser HTTPS and protected inter-host transport. Endpoint tests do not certify third-party proxy behavior. |
| `ADR-0007-06` | Trusted-proxy control registers an identified browser without code pairing; its cookie is not native device authority. | automated | `tests/integration/test_trusted_proxy_server.py::test_sso_registers_browser_without_pairing` |
| `ADR-0007-07` | Only the asserted owner can manage their SSO browser records. | automated | `tests/integration/test_trusted_proxy_server.py::test_sso_browser_management_is_scoped_to_owner` |
| `ADR-0007-08` | Missing proxy identity rejects control without making configured public metadata private. | automated | `tests/integration/test_trusted_proxy_server.py::test_sso_rejects_missing_identity_and_preserves_public_metadata` |
| `ADR-0007-09` | SSO control WebSockets require asserted identity without native pairing. | automated | `tests/integration/test_trusted_proxy_server.py::test_sso_websocket_needs_identity_but_no_pairing` |
| `ADR-0007-10` | Proxy identity requires exactly one matching shared-secret header over HTTP and WebSocket; startup refuses an absent secret. | automated | `tests/unit/test_trusted_proxy_security.py::test_proxy_secret_is_required_for_http_identity`; `tests/integration/test_trusted_proxy_server.py::test_sso_websocket_rejects_identity_without_single_proxy_secret`; `tests/integration/test_trusted_proxy_server.py::test_sso_app_refuses_startup_without_proxy_secret` |
| `ADR-0007-11` | SSO control and microphone sockets expire after the shorter of 900 seconds and the configured session TTL. | automated | `tests/integration/test_trusted_proxy_server.py::test_sso_control_socket_expires_and_requires_a_new_proxy_handshake`; `tests/unit/test_trusted_proxy_security.py::test_sso_microphone_rejects_frames_after_socket_age_limit` |
| `ADR-0007-12` | Direct and file proxy-secret sources are mutually exclusive; a shared-readable secret file cannot authorize startup. | automated | `tests/unit/test_trusted_proxy_security.py::test_proxy_secret_sources_are_mutually_exclusive`; `tests/unit/test_trusted_proxy_security.py::test_proxy_secret_file_rejects_other_readers` |
| `ADR-0007-13` | Non-loopback trusted-proxy startup without AutoDJ TLS warns once about exposing the secret. | automated | `tests/integration/test_trusted_proxy_server.py::test_proxy_plaintext_network_bind_warns_once` |
| `ADR-0007-14` | A worker pairing code is made only by a paired browser, works once for ten minutes, follows the browser pairing's per-client and server-wide wrong-code limits, and is traded only by a program (no Origin) over HTTPS or loopback for an analysis-worker token. A worker token opens neither the pairing-code nor the worker-settings routes. | automated | `tests/unit/test_worker_api.py::test_a_pairing_code_trades_once_for_an_analysis_worker_token`; `tests/unit/test_worker_api.py::test_a_pairing_code_expires_and_a_new_one_replaces_it`; `tests/unit/test_worker_api.py::test_wrong_pairing_codes_lock_out_a_client`; `tests/unit/test_worker_api.py::test_many_wrong_pairing_codes_burn_the_code`; `tests/unit/test_worker_api.py::test_the_pairing_route_takes_only_programs_over_https`; `tests/unit/test_worker_api.py::test_a_worker_token_cannot_manage_workers_or_make_pairing_codes` |
| `ADR-0007-15` | A paired worker keeps its token only in a per-user file readable by its owner alone, one entry per server, refuses a file others can read, and never combines `--pair` with a given token. | automated | `tests/unit/test_worker.py::test_pair_with_server_trades_a_code_for_a_token`; `tests/unit/test_worker.py::test_saved_worker_tokens_are_private_and_kept_per_server`; `tests/unit/test_worker.py::test_worker_pair_saves_the_token_and_later_runs_use_it` |
| `ADR-0007-16` | Native browser pairings default to until revoked or may expire after 1, 7, 30 or 90 days of inactivity; authenticated use renews finite deadlines, an explicit session TTL caps pairings when created or migrated, and only a valid unexpired legacy cookie can migrate its device to a rolling pairing. | automated | `tests/integration/test_pairing_server.py::test_pairing_duration_is_strict_and_sets_device_deadline`; `tests/integration/test_pairing_server.py::test_pairing_defaults_to_until_revoked_cookie_and_device_expiry`; `tests/integration/test_pairing_server.py::test_pairing_rejects_invalid_duration_without_using_code`; `tests/integration/test_pairing_server.py::test_finite_pairing_expiry_slides_with_authenticated_use`; `tests/integration/test_pairing_server.py::test_finite_pairing_expires_after_inactivity`; `tests/integration/test_server_security.py::test_legacy_fixed_session_upgrades_on_auth_status_without_changing_device`; `tests/integration/test_server_security.py::test_explicit_session_ttl_caps_default_pairing_idle_duration`; `tests/integration/test_server_security.py::test_pairing_status_logout_cookie_contract`; `tests/integration/test_pairing_server.py::test_default_pairing_survives_91_days_and_restart_until_revoked`; `tests/integration/test_server_security.py::test_expired_legacy_session_is_not_upgraded_or_authenticated`; `tests/integration/test_server_security.py::test_legacy_seven_day_session_keeps_its_window_after_ttl_removal` |
| `ADR-0007-17` | SQLite lock contention during HTTP machine-token authentication, browser session renewal or `/api/auth/status` returns 503 with `Retry-After: 5` and `X-Request-ID`, with no `Set-Cookie` header. Other authentication `sqlite3.OperationalError` failures return 500 without `Retry-After`. | automated | `tests/integration/test_server_security.py::test_locked_auth_returns_retry_after`; `tests/integration/test_server_security.py::test_non_contention_auth_error_does_not_request_retry`; `tests/unit/test_machine_tokens.py::test_rejected_credential_stays_refused_while_refusal_write_is_locked` |
| `ADR-0007-18` | Asking for a browser pairing code opens a pairing request, so it is `POST /api/pairing-code` behind the Origin check for unsafe methods; a GET is not answered. | automated | `tests/integration/test_pairing_server.py::test_showing_the_pairing_code_needs_post_from_a_trusted_origin` |
| `ADR-0007-19` | Each pairing request has a random nonce that its codes are derived from, and pairing consumes the request only with that nonce, in one transaction with recording the device. A used code does not pair again when a new request opens inside its window. | automated | `tests/integration/test_pairing_server.py::test_used_code_does_not_pair_again_when_a_new_code_is_asked_for`; `tests/unit/test_pairing.py::test_used_code_does_not_match_a_request_reopened_in_its_window`; `tests/unit/test_pairing.py::test_asking_again_keeps_the_open_request_and_its_codes`; `tests/unit/test_pairing.py::test_redeemed_codes_are_reserved_until_their_own_expiry` |
| `ADR-0007-20` | A startup pairing code is printed only when stderr is a terminal outside a container; captured output gets instructions instead, and the log file never holds a code. | automated | `tests/unit/test_serve_lan.py::test_serve_without_a_terminal_prints_how_to_pair_not_a_code`; `tests/integration/test_server.py::TestServeFunction::test_startup_without_a_terminal_says_how_to_get_a_code`; `tests/unit/test_serve_lan.py::test_serve_keeps_the_pairing_code_out_of_the_log_file`; `tests/unit/test_serve_lan.py::test_container_serve_shows_addresses_without_a_pairing_code` |

## Verification

Run the following checks for affected changes and record results and platform
limits in the relevant PR. Test links do not establish execution or change this
record's Proposed status.

- [ ] Verify browser session/origin/body-limit policy with
  [security tests](../../tests/integration/test_server_security.py) and
  [pairing tests](../../tests/integration/test_pairing_server.py).
- [ ] Verify worker-only authority and station-bound tokens with
  [worker API tests](../../tests/unit/test_worker_api.py) and
  [token tests](../../tests/unit/test_machine_tokens.py).
- [ ] Verify security parity for route aliases with
  [station route tests](../../tests/integration/test_station_routes.py).
- [ ] Verify listener and live-source boundaries with
  [request-page tests](../../tests/integration/test_request_page_server.py) and
  [live-source tests](../../tests/integration/test_live_source.py).

## Evidence gaps

The threat model contains deployment assumptions and known limitations;
these are not erased by passing endpoint tests. Acceptance of this reconstructed
boundary is pending. This review does not certify third-party proxies or perform
a penetration test.

## Amendment 2026-10-18: Provider-neutral browser SSO

Status remains Proposed; this amendment records the operator-approved implementation
scope without accepting the retrospective record as a whole. Requiring a separate
pairing code after gateway authorization duplicates the access ceremony. Reusing
code-paired authority for automatically registered SSO browsers would also leak
permissions when switching back to native mode.

Explicitly select `server.auth_mode = "native"` (default) or `"trusted_proxy"`
per instance. Native mode preserves ordinary loopback access and existing
code-entry pairing and revocation. Trusted-proxy mode requires the proxy shared
secret described in the 2026-10-19 amendment below, plus the stable
`X-AutoDJ-User-ID` header for control, accepts optional `X-AutoDJ-User-Name` as
label only, and never falls back to native pairing. The proxy owns authentication
and application authorization; AutoDJ adds no provider SDK, groups or application
roles. Fixed neutral headers make provider-specific mapping an operator concern.
A direct OIDC client was rejected for this scope because it adds provider/session
machinery already supplied by the gateway.

Automatically register SSO browsers in a separate table in the existing registry
database. Its cookie is identification only, always bound to the asserted user.
The owner may list, rename or forget their records; account switching creates a
separate record. Forgetting does not revoke access. Native paired-device records
remain intact and SSO records never confer native authority after a mode switch.
Keep the public-listener and scoped-machine-credential boundaries unchanged.

The deployment proxy must strip client identity and proxy-secret headers before
inserting verified values and its secret. Direct requests without that secret are
unauthenticated even when they assert an identity. Preserve exact Host/Origin policy
and body limits. Optional `server.sso_logout_url` provides generic “Sign out through
SSO”; its shared-session effects belong to the provider. Open WebSockets may
survive sign-out or revocation until their bounded connection age expires.
Per-action user auditing,
immediate socket revocation and passkey classification are deferred. Provider
migration requires deliberate stable-ID mapping.

Affected paths are server configuration, request middleware, the browser registry,
access endpoints and browser-access UI. Operations and the threat model define the
proxy contract and verification. Tests must exercise native compatibility, missing
identity, separate browser ownership, account switching, unit-level credential
separation when switching modes, protected
WebSockets and anonymous listener routes. Third-party proxy and interactive login
verification remain deployment evidence, not claims established by unit tests.

## Amendment 2026-10-19: Require proxy proof and bound SSO authority

Status remains Proposed. PR #489 security remediation corrects the earlier
network-only trust assumption. Require `server.trusted_proxy_secret`, supplied
through private configuration, `AUTODJ_TRUSTED_PROXY_SECRET`, or an owner-only file
selected by `server.trusted_proxy_secret_file` or `AUTODJ_TRUSTED_PROXY_SECRET_FILE`.
Use the existing secret-file reader and private-file writer described in
[ADR 10](0010-preserve-state-through-atomic-writes-and-recovery.md). Keep the secret
outside ordinary station backups. A direct secret and a secret file are mutually
exclusive, including when supplied through different configuration layers.

Refuse startup without at least 32 printable ASCII secret bytes without spaces,
on loopback as well as LAN binds. Require exactly one `X-AutoDJ-Proxy-Auth` and
compare it in constant time before reading proxy identity. Identity headers alone
grant no access. Strip client copies of all three headers at the gateway and
send the secret only to AutoDJ after authorization. Keep the backend unpublished,
browser HTTPS enabled and inter-host connections protected with TLS.

Bound control and microphone sockets to the shorter of `session_ttl_seconds` and
900 seconds on a monotonic clock, then close with 4401. Reconnection returns through
the gateway for fresh authorization. This does not promise immediate revocation
or override provider session policy. Bound browser inventory to 20 records per
user, evicting the least recently seen record atomically before a new insertion.
Forgetting a record remains housekeeping and never revokes authentication.

### Security re-review clarification 2026-10-19

Reject ambiguous direct/file secret sources instead of choosing one silently.
Resolve file contents into the private request-policy snapshot without replacing
the operator's source settings, so repeated startup validation remains safe.
Check permissions on the same opened file before reading: reject POSIX group/other
permission bits and Windows access grants to accounts other than the account
running AutoDJ. Other secret readers retain their existing policy unless they
request this private-file check.

Warn once at application startup for a non-loopback trusted-proxy bind without
AutoDJ TLS. Keep same-host container operation available; the warning cannot
establish whether the proxy hop stays on that host. Use TLS between hosts.
SSO network failures keep the existing WebSocket retry path. Only explicit
authentication rejection or a gateway sign-in redirect triggers reauthentication.
Native microphone sessions retain one validity check per frame; SSO also checks
after receiving to reject frames that arrive after its connection-age limit.

## Amendment 2026-10-23: Worker pairing codes

Status remains Proposed. Issue #554 adds a way to give a worker its own token without copying it.
A paired browser asks `POST /api/machine-tokens/pairing-code` for an 8-digit code, optionally
naming the token. The code is random, kept only in the server's memory, works once for ten minutes
(the longest a browser pairing code lives), and a new code replaces it. A restart drops it.

`autodj worker --pair` trades the code at `POST /api/worker-pair` for a new analysis-worker token
named by the operator or by the worker's host name. That route needs no session and no token, but
the middleware treats it like a machine route: it refuses a request with an `Origin` header and a
plain-HTTP request from another machine. Wrong codes follow the browser pairing limits: ten from one
client address lock that client out until the code ends, and fifty in all burn the code. Nothing is
counted while no code is open, so the counts stay bounded. Code creation and the exchange are
audited like other unsafe requests, and neither logs the code or the token.

The worker saves the token in a per-user file readable only by its owner (mode 0600, or an access
list for the current user alone on Windows), one entry per server address, and refuses to read a
file others can read. An explicit `--token` or `AUTODJ_WORKER_TOKEN` wins over the file; `--pair`
refuses to run with either. Contracts ADR-0007-14 and ADR-0007-15 cover this amendment.

## Amendment 2026-11-30: Native pairing inactivity lifetime

Status remains Proposed. The operator-approved amendment gives native pairing an explicit idle
lifetime selected in the **Pair this browser** dialog: until revoked, or 1, 7, 30 or 90 days.
Authenticated HTTP requests and the active page's pairing heartbeat renew finite lifetimes.
Receiving WebSocket updates alone does not renew the pairing.
Settings > Global > Server reports the current browser's last use and expiry or until-revoked
status. It does not report other devices' expiry. Revocation invalidates the device for subsequent
authorization checks, including checks on open sockets. Clearing a browser
cookie requires pairing again even if the device entry remains valid. The until-revoked cookie is
valid for up to 400 days from issue and refreshed on authenticated use, subject to browser storage policies.

An explicitly configured `[server] session_ttl_seconds` caps each native pairing's idle duration
when created or migrated, including the until-revoked choice. It is unset by default and otherwise
imposes no extra cap. SSO retains its separate 90-day default identification cookie; its control
and microphone sockets keep the shorter-of-900-seconds-and-configured-TTL connection limit.

For compatibility, a signed, unexpired prior 90-day or previously configured native session may
convert its existing device to a rolling timed pairing on its next authenticated visit. Expired
or revoked cookies do not qualify. Migration preserves the device identity. The relevant runtime
and operational changes are in `src/autodj/pairing.py`, the native session API, and
[network operations](../guides/operations/network.md#paired-devices). This amendment records the
operator-approved evolution and preserves this record's Proposed status.

## Amendment 2026-12-30: SQLite contention during HTTP authentication

Concurrent HTTP requests can exhaust the SQLite busy timeout while verifying a
machine token or establishing, checking or renewing a browser session. Return
HTTP 503 with `Retry-After: 5` and `X-Request-ID` so clients can retry. Send no
cookie on that response. Other `sqlite3.OperationalError` exceptions remain HTTP
500 without a retry hint. This applies to authentication in the
[request policy](../../src/autodj/security.py) and in
[HTTP handlers](../../src/autodj/server.py), including `/api/auth/status`.

A credential already rejected stays HTTP 401 when recording its refusal hits
the same contention, so a known token ID cannot be told from an unknown one.
Auth stores use `synchronous=FULL` so an acknowledged revocation survives power
loss. Native microphone and local-programme WebSockets check their session off
the event loop.

## Amendment 2026-12-30: Pairing requests bound to codes

Status remains Proposed. Three gaps in browser pairing are closed.

Asking for a pairing code opens a pairing request, which is a state change.
`GET /api/pairing-code` skipped the Origin check that unsafe methods get, so a
page on another origin could open a request with a paired browser's cookie.
The route is now `POST /api/pairing-code`, and the web page sends a POST
(`ADR-0007-18`).

A request was tied only to a deadline, so a code already used could pair a
second device when someone opened a new request before that code expired. Each
request now has a random nonce, and codes are derived from the server secret,
the time window and that nonce. Asking again while a request is open keeps its
nonce, so the code a page is showing stays valid. A request opened after a
device paired gets a new nonce. Pairing deletes the request only when its nonce
matches, in the same transaction that records the device (`ADR-0007-19`). A
request left open by an older version has no nonce and matches no code.

Start-up printed the live code to the console even when that output was
captured, for example by `docker logs`, which keeps it. The code is now
printed only when stderr is a terminal outside a container. Otherwise start-up
says how to get a code and opens no request (`ADR-0007-20`).

## Amendment 2026-12-31: Reserve redeemed pairing codes

Status remains Proposed. To enforce `ADR-0007-19`, the device registry reserves
the redeemed eight digits until their original expiry, including the grace
window. Consuming the request, reserving the digits and registering the device
commit together. A new request retries with a fresh nonce if any code it could
accept during that time matches a reservation. The CLI and server share these
reservations across restarts and prune expired ones when issuing a code.
