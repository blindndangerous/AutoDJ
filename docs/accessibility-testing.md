# Accessibility testing

`npm run audit:settings` exercises Save/Discard, navigation, revision conflicts,
browser-preference migration and relay creation on stopped stations. Run it only
against a disposable server: it creates stations and a disabled relay with dummy
credentials. Select the server with `AUTODJ_URL` and browser engines with
`AUTODJ_BROWSERS`; the report is `settings_audit.json`. It also runs in `audit:ci`.
This is automated functional evidence, not a screen-reader or audible-output sample.

Speech studio checks must include keyboard-only connection setup, adding and
comparing voices, one failed provider beside a playable sample, explicit retry,
saving versus assigning a liner, station switching during generation and preview,
and reviewing/activating generated time checks. Opening or refreshing the studio
must never submit synthesis. Preview audio must remain browser-local and stop on
station change or authentication expiry. Preserve focus and typed names while
results update; announce outcomes once. Functional browser tests are separate from
manual screen-reader and listening evidence; record both and their limits.

The [Proposed accessibility ADR](adr/0011-verify-accessibility-with-browser-and-speech-evidence.md)
connects these existing contracts to implementation and tests. Its acceptance
is pending; the detailed interaction and release-sampling rules remain here.

AutoDJ uses automated checks and requires a screen-reader sample before release to catch accessibility regressions. The results apply only to the paths that the checks exercise. They do not certify the whole application.

Required fields in the control UI use `aria-required="true"`; forms validate on
Save or Submit so untouched blank fields are announced as required rather than
invalid. `fieldValidationMessage` in `modules/dom-helpers.js` checks required
values and preserves browser checks for type, pattern, range and step constraints.
`validateFormFields` uses the existing field-error helpers to associate the first
error and focus its control. Settings drafts and programme review use the same
value checks; domain rules such as date ordering remain in their forms. Verify
that blank required values prevent submission, valid zero values remain usable,
and correcting a field clears its error. Check initial entry and failed submission
with Firefox/NVDA as well as the automated form tests.

Each dialog starts with an H1 title referenced by its `aria-labelledby`.
Verify level-one heading navigation inside the dialog as well as its initial field focus.

Guarded dialogs keep the background page in place while their backdrop is visible.
Their overflowing contents remain scrollable, including when dialogs are stacked.
`node tests/playwright/dialog_scroll_audit.mjs` checks wheel gestures, scroll
boundaries, nested dismissal and focus return in Chromium, Firefox and WebKit.
This regression also runs as part of the visual audit.

## Selection-driven updates

Use the shared 500 ms delay for new information beyond a native selection:
Browse Type/Folder say only the track count, Cart page says the occupied cart
count, and Hour preview and Category/Clockwheel conditions say their results.
Sort, Voice tracks Song change and Listener statistics Show do not repeat the
selected value. Rapid changes cancel obsolete feedback. Preserve focus and
explicit-action results; passive refreshes stay quiet. Record actual NVDA speech
separately from DOM timing checks.

Broadcast recording progress stays readable, but neither the live regions nor
the focused Record button's description should repeat its filename or size on
state pushes. Confirm pressed/unpressed state, one start/stop result, and real
error/recovery notifications.

## Confirmations with NVDA

The shared confirmation (Clear queue, Delete profile, Restart AutoDJ and the
rest, in `modules/confirm-dialog.js`) opens with `show()` and `aria-modal="true"`,
not `showModal()`. A backdrop keeps the page out of reach, Cancel is its last
button, and its form is not exposed as a landmark. Behind a `showModal()` dialog
the browser hides the page from assistive technology, so NVDA lost its place on
the page and read "Skip to main content" as the dialog closed
([#602](https://github.com/blindndangerous/AutoDJ/issues/602)). This also
resolves D14 from the 0.18.0 sample for these dialogs. NVDA reads a new dialog
through and leaves its cursor on the last button, so Enter pressed the confirm
button when it came last
([#627](https://github.com/blindndangerous/AutoDJ/issues/627)). The page is not
made inert or `aria-hidden`, which would hide it from NVDA again, so a screen reader
can still read it behind the dialog. A click, press, Enter, Space, submission or typed
input aimed at the page while the dialog is open is stopped before the page sees it,
so a screen reader that ignores `aria-modal` (TalkBack, Narrator) cannot activate a
page control under the confirmation. Opened over another modal dialog, such as an
editor's discard question, the confirmation is modal and lets go of focus before it
closes, as other modal dialogs do (#385); the expectations below do not apply.

Expected with NVDA in browse mode, in Chrome and Firefox:

- Opening reads the title, the message and both buttons, with focus on Cancel.
- Enter straight after opening cancels.
- Tab and Shift+Tab move only between the two buttons. A click outside the
  dialog, or a page control activated from the screen reader's own cursor,
  does nothing and leaves focus on Cancel.
- Escape or Cancel returns focus to the opener, or its grid cell for a table row
  action. NVDA
  reads that control twice, first as the line at its browse-mode cursor (for
  example "button Restart AutoDJ"), then as the focus ("Restart AutoDJ button").
  It never reads "Skip to main content" or another line from the top of the page.

To check, open a confirmation by keyboard, for example Restart AutoDJ in
**Settings**, **Updates** or Clear queue in **Queue & Search**. Listen to the
opening speech, then press Enter and confirm that nothing happened. Open it again
and close it with Escape, then again with Cancel; the first thing read each time
must be the control that opened it. Record the revision, browser and NVDA
versions, and whether a person listened, as for any sample. The record of the
first check is in
[ADR 0011](adr/0011-verify-accessibility-with-browser-and-speech-evidence.md#amendment-2026-10-28-the-confirmation-opens-without-showmodal).

## Other dialogs with NVDA

Known NVDA behavior (2026-10-31, NVDA 2026.2 with Edge): opening an editor
can speak its title, short help and form landmark twice before the first field.
The supplied reviewer trace contains both copies within one NVDA event and one
DOM focus transition; the same behavior occurs on the baseline. Keep the short
description, which prevents reading the complete form as the description, and
the direct first-field focus. The owner accepted this remaining speech behavior;
it is not evidence of two page focus calls. Browser focus traces cannot by
themselves establish what NVDA speaks.

Every other dialog the page opens works the same way, through
`modules/dialog-guard.js`
([#631](https://github.com/blindndangerous/AutoDJ/issues/631)): `show()` and
`aria-modal="true"`, a backdrop, Tab and Shift+Tab kept in the dialog, Escape
firing its cancel event, the button that changes nothing last, and focus going
straight back to the control that opened it, or its grid cell for table actions.
A dialog opened from another, such
as Browse… in an editor or the discard question over an editor, sits above it,
and only the top one keeps the keys. Check each with NVDA in browse mode, in
Chrome and Firefox:

- **Browse…**: in **Library tools**, **Folders**,
  press Browse… after **Folder path**. Select this folder comes before Cancel.
  Enter straight after NVDA reads the dialog must not choose a folder or change
  the field. Escape and Cancel return to Browse…. Also try Browse… on a
  clockwheel's track step and on a folder condition, where it opens over an
  editor.
- **Track info, unsaved changes**: in **Track info**, change a cue point, then
  press Track info on another song in **Queue & Search**. The buttons are
  Save, Discard and Keep editing, in that order. Escape keeps
  editing and returns to the control that asked.
- **Rename a paired device**: in **Settings**, **Global**, **Server**,
  **Browser access**, press Rename on a device. Save comes before Cancel.
  Escape and Cancel return to the Rename action cell; a save returns to it too.
- **Editors**: Add event in **Settings**, **Schedule**; Add spot and Add ad
  break in **Ads**; Add category, a clockwheel's New step, and Add intro rule in
  **Library tools**. Escape on an unchanged editor returns to the opening control
  or action cell; on a changed one it asks before discarding. Its initial
  description gives only short help, not the complete form's field text.
- **Keyboard shortcuts**: press `?` or the **Keyboard shortcuts** button. Tab
  stays on Close; Escape, Close or `?` return to where focus was.
- **Pairing**: open the page in a browser that is not paired. Tab goes round
  the two fields and Pair browser; Escape does not close it.

For each, closing must read the control focus returns to, never "Skip to main
content" or another line from the top of the page. NVDA reads that control
twice, as for a confirmation. Record the results under `ADR-0011-09` in
[ADR 0011](adr/0011-verify-accessibility-with-browser-and-speech-evidence.md).

## Tab entry with NVDA

With **Library tools** or **Settings** selected, use browse-mode Ctrl+Home,
then Tab. Focus must enter the main tab strip on the selected tab, even if
NVDA's buffer first targets an unselected tab with `tabindex="-1"`. Browser-native
Tab alone does not exercise that path. The visual audit also sends focus directly
to an unselected tab from outside its group; this models the focus path without
claiming a new speech sample.

Repeat within Settings' **Profile**, **Station** and **Global** groups. Enter
on the group's selected tab, or its first visible tab if another group owns the
selection. Entry alone must not select a different panel. Check Arrow keys,
Home and End within the group, pointer clicks, and browse-mode Enter on another
tab. Enter's focus-then-click sequence must still activate the original tab.
Record speech and versions under `ADR-0011-10` in
[ADR 11](adr/0011-verify-accessibility-with-browser-and-speech-evidence.md).

## Disposable SSO browser audit

`npm run audit:sso` is a separate manual audit, outside `audit:ci`. It checks
automatic browser registration, names, ownership housekeeping and local logout
cleanup. It does not test an identity provider or establish screen-reader speech.

Use an unused checkout with Python and Node dependencies and Caddy installed.
Keep playback stopped. Create `local/sso-audit/config.toml` with:

```toml
[index]
index_dir = "local/sso-audit/index"
model_dir = "local/sso-audit/models"

[server]
host = "127.0.0.1"
port = 2892
auth_mode = "trusted_proxy"
allowed_hosts = ["127.0.0.1"]
allowed_origins = ["http://127.0.0.1:2891"]
sso_logout_url = "/sso-audit-logged-out"
```

Create `local/sso-audit/Caddyfile` with the following disposable test gateway.
Its fixed account admits every local caller. Keep it on loopback, never deploy
it as authentication, and use the [Authentik tutorial](tutorials/sso-authentik-caddy.md)
for real authorization and browser HTTPS.

```caddyfile
http://127.0.0.1:2891 {
    route {
        respond /sso-audit-logged-out "Audit signed out" 200
        request_header -X-AutoDJ-User-ID
        request_header -X-AutoDJ-User-Name
        request_header -X-AutoDJ-Proxy-Auth
        reverse_proxy 127.0.0.1:2892 {
            header_up X-AutoDJ-User-ID audit-user
            header_up X-AutoDJ-User-Name "Audit user"
            header_up X-AutoDJ-Proxy-Auth {env.AUTODJ_TRUSTED_PROXY_SECRET}
        }
    }
}
```

From the checkout in Bash, disable shell tracing and start both processes with
the same random secret. These commands create only disposable state under `local/`:

```bash
set +x
export AUTODJ_TRUSTED_PROXY_SECRET="$(openssl rand -hex 32)"
uv run --frozen --no-sync autodj --config local/sso-audit/config.toml serve &
autodj_audit_pid=$!
caddy run --config local/sso-audit/Caddyfile --adapter caddyfile &
caddy_audit_pid=$!
```

Wait for both servers to report readiness. Verify that a direct forged identity
returns 401, then run the browser audit in the same shell:

```bash
curl -sS -o /dev/null -w '%{http_code}\n' \
  -H 'X-AutoDJ-User-ID: forged-user' http://127.0.0.1:2892/api/status
AUTODJ_URL=http://127.0.0.1:2891 AUTODJ_BROWSERS=chromium npm run audit:sso
kill "$caddy_audit_pid" "$autodj_audit_pid"
wait "$caddy_audit_pid" "$autodj_audit_pid"
unset AUTODJ_TRUSTED_PROXY_SECRET
```

Record browser versions, results and `sso_audit.json` separately from provider
login and manual keyboard/speech evidence. The generated index and browser
records remain under `local/sso-audit/`; remove that directory when finished.

## Published evidence

For 0.22.0, the release sample is recorded in [accessibility-samples/0.22.0.md](accessibility-samples/0.22.0.md).
It was taken on 2026-10-23 on master at f8660479, the commit the release branch starts from, on
Windows 11 with NVDA 2026.2 and Mozilla Firefox 158.0.1 (all the flows listed below and the new
0.22.0 Settings pages), over HTTPS with a self-signed certificate. Chrome, Edge and Narrator were
not sampled. No person listened: an automated agent sent every key through NVDA and read its
speech through the screen-reader-testing bridge. The record starts with a summary of what 0.22.0
ships with, lists the flows with a pass or fail, fifteen defects (D1, moderate, in the Save
changes and Discard changes feedback, fixed before release and rechecked; D2 to D15 open, none a
blocker) and the limits of the method. It covers only that pairing and those flows.

For 0.21.0, the release sample is recorded in [accessibility-samples/0.21.0.md](accessibility-samples/0.21.0.md).
It was taken on 2026-10-14 on the release branch at b895fdef with the fix for its one blocker
applied, on Windows 11 with NVDA 2026.2 and Google Chrome 155.0.8059.79 (all the flows listed
below), Microsoft Edge 155.0.4283.45 and Mozilla Firefox 157.0.1 (a subset of flows), over HTTPS
with a self-signed certificate. Narrator was not sampled. No person listened: an automated agent
drove the browsers and read NVDA's speech through the screen-reader-testing bridge, with keys
sent to the page in Chrome and Edge and through NVDA in Firefox. The record starts with a summary
of what 0.21.0 ships with, lists the flows with a pass or fail per browser, eighteen defects (D1,
a blocker in the listener request page, fixed before release; D2 to D18 open) and the limits of
the method. It covers only those pairings and flows.

For 0.19.0, the release sample is recorded in [accessibility-samples/0.19.0.md](accessibility-samples/0.19.0.md).
It was taken on 2026-09-29 on the release commit b437a2c, on Windows 11 with NVDA 2026.2 and Google
Chrome 154.0.8037.58 (all thirteen flows listed below), Mozilla Firefox 156.0.1 and Microsoft Edge
154.0.4258.37 (a subset of flows), each in a temporary profile, over HTTPS with a self-signed
certificate. Narrator was not sampled. No person listened: an automated agent sent real key presses
and read what NVDA spoke from NVDA's own log. The record starts with a summary of what 0.19.0 ships
with, lists the flows with a pass or fail per browser, the checks of playback made by reading the
page's audio state behind a zero-gain stage, five new defects (D1 to D5, none a blocker) and the
limits of the method. It covers only those pairings and flows.

For 0.18.0, the release sample is recorded in [accessibility-samples/0.18.0.md](accessibility-samples/0.18.0.md).
It was taken on 2026-09-27 and 2026-09-28 on Windows 11 with NVDA 2026.2 and Google Chrome
153.0.8010.53 (the twelve flows listed at the time; Settings, Browser access was added later), Mozilla Firefox 156.0.1 and Microsoft Edge 154.0.4258.37
(a subset of flows). Narrator was not sampled. No person listened: an automated agent sent keys to
the page and captured NVDA's speech through the screen-reader-testing MCP server, in place of
sampling by hand. The record lists the flows sampled with a pass or fail per browser, eighteen
defects with their status after four later runs on 2026-09-28 that checked the fixes (the last
on master cfb3ac7), and the limits of that method. The step-by-step speech transcripts are in the
git history of that file. It starts with a summary of what 0.18.0 ships
with: D4 (the pairing dialog's name read twice) is accepted, and D14 (NVDA reads a stray line
from the top of the page when the page's confirmation dialog closes) is accepted as a known NVDA and Chrome quirk.
It covers only those pairings and flows. This repository has no sampling record for earlier
releases.

## Prepared-edition rehearsal

The operator will run Windows/Google Chrome/NVDA and listening checks **after both
OVC and G05 PRs are submitted**. Keep the feature tracking open pending that
evidence; PR publication does not establish manual acceptance. Use the exact G05
candidate, which includes the linked OVC base, and record both commits. A combined
rehearsal can supply both features' evidence when its inputs, configuration,
environment and required workflow coverage match; identify the covered rows for
each feature rather than assuming all prior evidence transfers.

Follow [Prepared show editions](guides/operations/prepared-editions.md). Use copied
known audio, a Show with repeated songs and saved cues, one short microphone take,
and an externally edited interview up to 30:00. Keep another station playing and
use a distinguishable private preview device. Avoid live provider requests; no
provider is needed for recording/import or local approved playout.

| Step | Expected observation |
| --- | --- |
| With the target station stopped, create a named edition from a Show and reorder repeated occurrences. | Edition, song positions and recording targets are independently understandable with NVDA; repeated songs remain distinct; station stays stopped. |
| Record, stop, listen privately and save an opening, transition and closing take; cancel/discard and re-record. | Microphone permission/failure is actionable; 3:00 bound is visible; tracks stop on leaving/signing out; previous saved recordings survive cancellation or failure. Listening preserves an unsaved recording; decline replacement/discard confirmations and verify it remains saveable. |
| Import a long standalone interview, including a 30:00 boundary sample; try an invalid or oversized copy. | Valid segment is a primary item; duration and Needs review status are readable; refusal preserves the last edition. Record actual decode time, disk use and any limit reached without claiming general performance. |
| Explicitly review a pending short take and the full long target; navigate and listen, then return and approve. | Target remains complete above the ordinary shortening threshold; song middles may shorten; joins, speech and ducking sound intact. Listening does not approve; explicit approval changes only the selected take. |
| Try to approve a shortened ordinary interview review or a review containing missing/placeholder target material. | Actionable refusal; source recordings and prior review audio remain available. |
| Move an intact bound pair, edit an unrelated item, then change an adjacent occurrence/cue or replace the take. | First changes preserve relevant approval; relevant changes expose Needs review without losing audio. Stale/conflicting saves do not overwrite another page. |
| Edit a relevant take before a prepared transition, then repeat close to its commit boundary. | Future uncommitted audio is rebuilt. If audio was already committed, the saved result visibly reports and announces that prior approved audio continues for the current occurrence while changes apply to future audio. |
| Schedule or start a previously aired edition, first declining and then confirming. | Speech-may-have-aired warning and explicit confirmation are usable; declining leaves the schedule/queue unchanged. |
| Air approved short takes and a long segment using server/stream output; leave another take pending or unavailable. | Correct occurrence gets the take, normal-speed interview stays complete, unusable speech is reported/skipped while music continues; no provider access or private-preview leakage. |
| Interrupt with a hard event and restart AutoDJ during a prepared edition; choose a resume item explicitly. | Automation returns; Interrupted stays visible even after stopping another Show; no automatic edition resume. The saved occurrence is selected when available, an operator choice survives refresh, and a removed choice requires another explicit selection. Selected resume starts only after explicit action. Confirm ordinary saved Show automatic resume still works separately. |
| Back up, restore to an isolated station and reopen the edition. | Source recordings and approval state survive; derived reviews are excluded; restored playback does not start by itself. |
| Switch station or sign out during recording, import, review and approval. | Microphone/audio stop; delayed replies do not populate or modify the new station context; focus and error announcements remain usable. |

Use the evidence form under [Programme review rehearsal](#programme-review-rehearsal),
adding edition IDs/occurrence positions, full-target duration, explicit approval
results, recovery/backup steps and measured resource observations. Report each
omitted step and failure. Browser automation, waveform checks and a successful
export do not replace actual hearing or NVDA speech/focus observations.

## Programme review rehearsal

Programme review requires a separate Windows/Google Chrome/NVDA rehearsal and
actual listening evidence before its feature issue closes. The operator will run
this from the PR instructions. The steps below are a procedure, not an executed
result; the published release samples above do not verify this new workflow.

Use the exact PR candidate commit and a test station with a saved Show containing
known songs, a repeated song, saved segue cues and a short automatic voice clip.
Prepare a copied non-song interview clip longer than five minutes when checking
long-clip shortening. Configure the existing default TTS command for the
placeholder cases; no live provider is required if a local command is used.
Keep a previously completed review for failure/recovery comparisons. Start a
second station playing when checking isolation and use a distinguishable private
preview device when testing output routing.

Perform every essential action with keyboard and NVDA; record speech and focus
observations, not just whether the control responded. Follow
[Programme review and export](guides/operations/programme-review.md#programme-review-and-export) for the
exact controls.

| Step | Expected observation |
| --- | --- |
| With the target station stopped, open Programme review; refresh, choose Saved show and generate. | Start/range hints are associated with their inputs; Keyboard focus moves from Generate to Cancel before Generate is disabled. Completion returns focus to Generate only when focus remains on Cancel; focus elsewhere is preserved. The station stays stopped; one completion announcement and no automatic playback. |
| Select a saved result and press Load review; play it and tab through item buttons, Previous item and Next item. | Loading moves focus to Review result; labels identify items and both time axes; keyboard seeks retain usable focus; short clips and the actual joins/ducking sound complete. |
| Review a range that cuts a join or short clip. | Effective range explains expansion; no clipped speech or repeated overlapping section. |
| Change opening/ending and tone duration; generate again, then review a long interview. | Song/long-clip middles are omitted, short clips stay complete, skip tones are distinctive and follow the chosen duration. |
| Download MP3 and WAV and play both outside the page. | Both contain the same ordered sections, joins, skip tones and placeholders as the reviewed result; audible codec quality is acceptable. |
| Generate Current queue and Forecast reviews with automatic clips/time checks eligible at the intended start. | Automatic content follows full programme time; current station playback and the other station remain unaffected. |
| Change a test source cue; press Refresh reviews, reload the old result, then generate again. | Out of date is available in text; old audio stays unchanged; explicit regeneration creates a separate result. |
| Temporarily rename a copied test source file; generate with configured TTS, then restore the source. | Incomplete result names the omission and speaks a placeholder; unknown downstream programme times are identified honestly. |
| Repeat the missing-input case with default TTS unavailable; cancel another generation. | Actionable failure/cancellation is announced once; prior review remains available; retry works after repair. |
| Switch stations during a request and while preview audio is playing. | Old audio stops and delayed results do not populate the new station; download addresses follow the selected station. |
| Use a separate preview output, then exercise an unavailable-device fallback. | Sound reaches the chosen private device; actual routing and fallback announcements match the settings and hearing observations. |
| Restart AutoDJ, load a completed review, cancel its deletion, then delete an unwanted review. | Completed audio/exports survive restart without starting broadcast; confirmation identifies the selected date and warns that reviews are excluded from backups; focus starts on Cancel; cancellation keeps the result; confirmed deletion removes only that result and leaves no replacement selected. |

Record the evidence in the PR using this form. Fill in the candidate commit at
execution; do not reuse a prior revision's result after a relevant change.

```text
Candidate commit:
Date/time and tester:
Windows version:
Google Chrome version:
NVDA version and relevant settings:
Playback output mode and devices:
Private preview device and fallback tested:
Test station/show and automatic-content setup:
Rows completed, expected/actual results:
NVDA speech/focus observations:
Listening findings (joins, ducking, tone, placeholder, MP3/WAV):
Failures, omitted steps and remaining limitations:
Evidence attachments or recordings:
```

Browser automation and synthetic audio checks are separate evidence. They do not
prove NVDA speech, actual device routing or audible quality. Missing required
manual/listening evidence keeps `autodj-ovc` open; publishing implementation for
the operator to rehearse does not waive that closure gate.

For the focused Linux/WSL browser journey, with development dependencies and
Playwright Chromium installed, run `npm run audit:reviews`. Set
`PLAYWRIGHT_BROWSERS_PATH` when the browser lives outside its default cache;
`AUTODJ_PYTHON` can select the development Python interpreter. The report is
`.coord/programme_review_audit.json` by default (`AUTODJ_REVIEW_AUDIT_REPORT`
overrides it). This starts a local synthetic station fixture with native review
routes, source capture, jobs and rendering. It checks real controls and downloads,
with deterministic local TTS audio and injected cancellation delay. It bypasses
normal model/hardware startup and does not establish normal-startup, physical
output-routing, speech or Windows/NVDA evidence.

## Collection tables

[ADR 21](adr/0021-unify-collection-tables.md) establishes one collection pattern.
Schedule events, Upcoming and Runs, saved Clockwheels and clockwheel steps,
Shows and songs, prepared occurrences and takes, the queue, listener requests
and voice-track bookings, categories, intro rules, matched intros, liner files,
ad spots and breaks, profiles and browser access use this pattern. Settings also uses
row menus for stations, DJ accounts, relays, certificates and saved setups, workers,
refusals, tokens, listeners, bans, webhooks, voice packs and source folders.
In a source folder's Analysis select, check that Up and Down change its native
selection, Escape returns to cell navigation and Right reaches Options.
From Options, open **Move to library** for a source folder. With NVDA,
check that the dialog names the source folder and both libraries, the preview
counts and any affected station references are readable, Tab stays in the
dialog, and Escape returns to the initiating cell.
Ad delivery reports and aggregate listener statistics use native report tables. Do not treat a passing
audit as evidence for flows or platforms it did not exercise.

Run `node tests/playwright/collections_audit.mjs` for the focused headless
Chromium collection audit. It starts its own loopback static server, loads the actual
index markup, styles and panel modules, and supplies in-memory API replies.
Set `AUTODJ_BROWSERS=firefox` to repeat it in an installed Playwright Firefox;
in PowerShell, use `$env:AUTODJ_BROWSERS = 'firefox'` before the command.
It checks both themes, keyboard/menu/editor journeys, axe, minimum targets,
including 44-pixel minimum height for collection buttons and menu items,
computed button-text and focus-ring contrast, 320-pixel reflow and emulated forced
colors. The report retains axe incomplete nodes. A shown row menu sits inside
its cell, so axe's label-content-name-mismatch rule counts the menu items' words
as that cell's visible label. The audit sets aside only that case, where the
cell's name is exactly its own words (its Options button's name, or its text),
and lists it under `reviewed` in the report; any other node still fails. Hidden popup references are
checked directly against the DOM; computed contrast supplements overlap cases
that axe cannot resolve. Results go to
`.codex-tmp/collections-audit.json`; `AUTODJ_COLLECTIONS_REPORT` overrides the
path, and `AUTODJ_BROWSERS` can select additional installed engines. This fixture
does not verify the live backend, persistence or screen-reader speech. Use the
procedure below for the remaining visual and platform evidence.

Use `collection-table.js`, the `.collection-table` class, `tableRow` and
`installTableNavigation`. Each native table has a native `<caption>` naming it
(WCAG technique H39) rather than `aria-label`, real column headings, plain
grid cells and one Tab stop. The caption is visually hidden only where a
heading just above the table already says the same; otherwise it stays visible.
Every other table in the page has a caption the same way. Preserve cell focus rather than moving onto an
ordinary action button: the established NVDA behavior avoids duplicate cell and
button speech. Do not introduce row headers. Empty collections contain one
`.no-results` row spanning all columns, including the Actions column.
NVDA says no table headings in focus mode, so `table-navigation.js` names the
cell an arrow key moves to until focus leaves it (#712): its text, then the
column heading when the column changed, then the row's name cell when the row
changed, for example "3:00, Length" or "Second artist, Second song". A cell
holding a button, input or select keeps its control's own name and gets no
label. Clear the temporary name on focusout. While a row's menu is shown inside
its Actions cell, that cell is named by its Options button alone, never by the
button and the menu. What NVDA speaks depends on its
configuration, notably the Document Formatting table headers setting, and an
earlier sample heard headings twice with a different rule. Issue #712 chose
this rule; record that NVDA setting with every future speech sample.

Each row with actions ends in one **Actions** column holding only its **Options
for <row name>** button. Its menu holds every row command. If the row has a
primary command, it comes first. Test Enter from a data cell away from the
name, then check the same command through Options. On track rows both paths
open Track info. On a row without a primary command, Enter on data leaves
focus in place. Tables without row commands have no Actions column.
Shift+F10, the Applications (Menu) key and right-click on any cell of a row
open that row's menu through one `contextmenu` listener on the table body; the
browser's own menu remains on rows without actions. `row-actions-menu.js` implements the
menu-button contract: `aria-haspopup="menu"`, `aria-expanded`, `aria-controls`,
`role="menu"` and `menuitem` children. Enter/Space opens from the grid cell.
When the button itself receives focus, Enter, Space or Down opens on the first
item and Up opens on the last. Grid-cell arrows keep their existing navigation.
Inside the popup, Up/Down, Home/End and type-ahead move through choices. Enter
activates. Escape closes and returns to the cell the menu opened from: the
Actions cell from its button, the focused cell for Shift+F10 or the Applications
key, the clicked cell for right-click. That cell remains the table's only Tab
stop; arrows immediately continue table navigation. An action that does not
move focus restores this cell too. An action that opens an editor or
confirmation moves focus straight from the menu, and cancelling returns to the
Actions cell. Standalone menus return to their button. Tab closes and leaves the menu. Disabled actions remain present
and reachable with `aria-disabled`. A useful reason is linked with
`aria-describedby`, and activation announces it without performing the action.
Obvious first/last-step movement boundaries use `aria-disabled` alone.

A column that turns its row on or off, such as a schedule event's **Enabled**,
holds a native checkbox built by the shared table's `toggle` column option.
Arrow navigation enters that cell on the checkbox, and Space turns the row on or
off in place with one request. The checkbox keeps focus, is marked busy
through `withDisabled` without `aria-disabled`, ignores a second press while
saving, then shows the server's current state (its previous state when the
change fails) and announces the
result through the panel's status region. Its name is the action and the row,
"Enable <event name>", so it is not the column heading again. An ended event
that is off has no checkbox: its cell says "No, ended, no runs left". One still
on keeps its checked checkbox, described by a visible "Ended, no runs left"
note, so it can be turned off. The menu has no
Enable or Disable.

Keep keyed rows and controls mounted during refresh. The shared table reuses
the focus-preserving placement from `dom-helpers`. Removing a focused row moves
focus to a usable nearby row or panel fallback and announces the new destination
through `announceStatus`. Quiet refreshes do not announce unchanged rows.
Action outcomes, disabled reasons and validation announcements also use the
shared status helper, with the editor's region while a dialog is open.

Use `createEditorDialog` for add/edit and `collection-delete.js` for removal.
The removal helper calls `confirmAction` unless Undo is available. Clockwheel
steps retain Undo and their Alt+Up/Down, Delete and Ctrl+Z accelerators. Do not
add a step-delete confirmation. Read-only tables use the shared class and
navigation without a menu. The cart wall and text-only lists remain exceptions
as specified by ADR 21.

For each migrated panel, verify these paths in a real browser with populated
and empty data:

1. Tab into and out of each table. Check exactly one table stop, arrow movement,
   Home/End and Ctrl+Home/End. Confirm no extra stops on row buttons or closed
   menu items. Read data and column headings in browse mode as well as focus mode.
   In focus mode, move horizontally: hear the cell's text, then its column
   heading. Move vertically between differently named rows: hear the text, then
   the destination row's name. Leave the cell and check no stale label remains.
   Record NVDA's Document Formatting table headers setting with the sample.
2. Open Options with Enter/Space from its cell, then test the focused button's
   Down/Up keys. From a data cell, open the same row's menu with Shift+F10 and
   with the Applications key, and by right-clicking another row; each opens the
   intended row's menu. Right-click a read-only table and check the browser's
   own menu appears. Space on the button opens on release and must not immediately
   close the popup or reopen it after activating an item. Check first/last item
   focus, arrows, Home/End and type-ahead.
   Activate one enabled item with Enter. Activate a disabled item and verify
   its reason is announced without mutation. Check that `aria-describedby`
   resolves to the same restriction before activation.
   On a schedule event's **Enabled** checkbox, press Space: check that it is
   announced as **Enable <event name>**, checkbox, with its state, that one
   request turns the event off or on, that focus stays on the checkbox and the
   result is announced once. Make the server refuse (for example an event whose
   dates have passed) and check that the checkbox returns and the reason is said.
   Stop the station while an event menu is open. Run now must stay focusable,
   send no request on mouse, Enter, Space or type-ahead followed by Enter, and
   announce "Start the station to run this event now" on each attempt.
3. Escape from an open menu. Check focus returns directly to the cell it opened
   from (the Actions cell, the focused cell or the clicked cell) and the expanded
   state becomes false. In NVDA, check that opening says only the menu and its
   first item, without the Actions cell or button name (if NVDA names the cell,
   it says **Options for <row name>** once, never followed by the menu's name), that NVDA's focus ends on
   that item rather than the menu, and that a single Escape closes the menu
   without switching to browse mode. Press Left and Right immediately and
   confirm cell movement without toggling NVDA mode. Repeat after cancelling
   Delete and after a completed menu action. Tab and Shift+Tab must close the menu without
   trapping focus or exposing its hidden items in the page Tab sequence.
   An outside click closes it; opening another row's menu leaves only one open.
4. Open an editor, cancel it, reopen it and save. Check field labels, dirty-edit
   confirmation, error focus, pending-save guards and direct return to the row's
   action cell. Opening should focus the requested first field directly, without
   an intermediate field, dialog or form focus and repeated opening announcement.
   Its opening description should contain short help,
   never read all field labels, options, buttons or status text together. Repeat
   after another update removes the original row.
5. Refresh and reorder rows with a cell focused, and again with a menu open.
   Check preserved focus and current action data. Remove the focused row and
   then the final row; verify the destination and exactly one status announcement.
6. In saved Clockwheels, act on a row while another wheel is open. Verify the
   selected row owns Duplicate, Rename, Activate/Turn off and Delete. With unsaved
   work open, Duplicate must name that wheel in its discard confirmation;
   declining must preserve the working copy. Create a wheel and verify its row
   says Not saved. Its Options, Delete must ask before discarding it and must
   not send a DELETE request for an unsaved file. In steps,
   test Alt+Up/Down, Delete and Undo, including deletion of the last step. Check
   Ctrl+Z still edits text normally in fields. Check **New clockwheel name** has
   short help naming both Create and Import .PAL; Create prefills its editable
   Name dialog. Clear the panel's name, open a saved wheel, and check it stays
   empty. Type a new name and repeat; preserve the exact text after Open, Save,
   Create, Import .PAL, Duplicate and Rename. Duplicate starts with its own empty
   Name; Rename starts with the selected saved wheel's name. Check saved
   wheels show Name, Active and Actions, and steps show Step and Actions. Each
   Step cell reads its number and full sentence, such as "1. music from Rock,
   least recently played", with track and preset targets, ad-break spot and
   seconds limits, picking mode, rules and hours when they apply.
7. Repeat in Light and Dark. Run axe's WCAG 2.2 A/AA rules; measure collection
   button/menu targets at least 24 CSS pixels wide and 44 CSS pixels high,
   text/control contrast and visible, unobscured focus.
   Check 320-pixel reflow, 400% zoom, 200% text, text spacing and forced
   colors, including visible table captions. Menus must
   stay visible and usable near viewport and scroll-container edges.
8. Select Settings, then Tab forward from Skip to main content. The selected
   Settings tab must be the main strip's only Tab stop. Repeat for Library tools,
   after mouse, shortcut and restored selection, and with NVDA browse-mode
   Ctrl+Home then Tab. Follow [Tab entry with NVDA](#tab-entry-with-nvda) for
   Settings' three groups, including groups without a selected tab.

Record automated browser and axe results separately from real screen-reader
speech. Sample NVDA in Chrome and Firefox, including table/menu/dialog transitions,
disabled reasons, removed-row focus and Undo. Record revision, OS, browser and
screen-reader versions, exact flows and defects, speech-capture method and whether
a person listened. Unperformed platform or speech checks remain explicit limits.

For the remaining collection panels, repeat the keyboard and speech checks above:

- Categories and intro rules: Edit, first in Options, opens on Name, errors retain
  the field's help, and Save returns to the saved row's Actions cell. Delete
  returns to that cell when cancelled and a nearby row or Add when confirmed.
- Matched intros: Add intro opens on Audio file. Upload returns to the saved
  row's Actions cell. The Listen item reads Stop listening until the clip is
  stopped or ends; Remove confirms before deletion. Check both song and artist
  tables.
- Liner files: Enter on the name opens Track info. Play dates in Options opens
  its editor. Save and Cancel return to the row's Actions cell. The menu also offers Delete,
  with readable restrictions for legacy entries.
- Ads: Edit opens the spot or break editor. Options contains Delete and, for
  breaks, Run now. Check booked-spot and station restrictions. The delivery
  report's Totals and Every spot are plain tables with row headers in Tab-reachable
  scrolling regions: read them with NVDA's browse-mode table keys, and check an
  empty report hides both.
- Profiles and Browser access: test Activate and Rename, first in Options, then
  Reset/Delete or Revoke access/Forget. Cancelled confirmations and a renamed
  device return to the row's Actions cell, with the new name.

These are procedures to perform, not records of completed platform testing.

## Continuous integration

Add/Edit forms for categories, intro rules, scheduled events, clockwheel steps,
ad spots and ad breaks, matched-intro uploads, liner play dates and browser
renaming use `editor-dialog.js`. Migrated collections use it for
all add/edit operations. Keep feature validation and API operations in
their panel; pass the save callback the controller's current-request guard and
check it after every await before changing the UI. Close the controller when
station or authentication state is cleared. Save closes onto the saved row's
Actions cell in a shared collection table; Cancel and Escape
return to the opener, asking before discarding changed fields. A pending save
prevents another submission or dismissal.
Keep useful caller-provided help as the dialog description. The existing shared
fallback remains for editors that use it; Clockwheel steps explicitly opt out of
redundant introductory speech (#787). Recheck that opening does not trigger
whole-form reading in NVDA, the historical reason for that fallback. Never use
the complete form or live status as a description. Field labels and validation
associations remain.
Opening assigns focus to the requested field once; do not focus another field,
the form or the dialog first. Test the opening focus sequence separately from
speech: a DOM focus assertion cannot establish how often NVDA speaks a title.

Use the dialog's own status region while it is open. `showFieldError` places
the error beside its field and links and focuses it; it announces separately
only when focus cannot convey the error. Each editor owns its dialog and draft,
so opening a second editor preserves the first. Test this with nested dialogs,
including Escape, discarded edits, missing return controls and stale replies.
Nested Add category entry points are not currently provided.

Condition rows use the definitions and named controls in `condition-editor.js`.
Category conditions are enabled only for music clockwheel steps and intro rules.
Use `renumberConditionRows` after removal so changed group numbers replace the
legend node. Shared condition help is browsable text, not a repeated field
description. Date and time inputs retain each feature's existing validation and
saved-data semantics.

CI includes selected static accessibility contracts and JavaScript behavior checks. These checks cover live-region markup, durable descriptions, keyboard interactions, color boundaries, reduced-motion styles, and forced-colors styles. Passing CI does not establish WCAG conformance and does not prove what a screen reader will speak.

The visual audit (`npm run audit:visual`, part of `audit:ci`) loads every view and every Settings subtab the server shows, with every card opened, in Chromium, Firefox and WebKit (the engine of Safari). CI runs the visual audit in all three engines on ready PRs and non-PR runs. WebKit runs in parallel on its own Ubuntu 24.04 runner and uploads a separate report. To run WebKit locally, install it once with `npx playwright install webkit`, start AutoDJ on an empty library, and run `AUTODJ_URL=http://127.0.0.1:<port> AUTODJ_BROWSERS=webkit npm run audit:visual` (leaving `AUTODJ_BROWSERS` unset runs all three). It does so in four theme modes: Light and Dark chosen in Settings (each against the opposite system preference, so the choice has to win) and System under a light and under a dark system preference. In each mode it checks that the stored theme is on the page before any module script runs, runs axe-core's WCAG 2.2 A and AA rules at 1280 px (text contrast, target size, label in name and the rest), and measures non-text contrast (1.4.11) itself: every enabled control's border or fill against what is behind it, the focus rings (every stop in the Dark mode, the first stops in the others), the progress fill against its rail, a tick of every cue kind against the bar, and the Camelot wheel lit for 8A (each wedge edge, the compatible outline and the current wedge 3:1 against their neighbours, the numbers 4.5:1, and the edges heavier from idle to compatible to current). The status message is shown, as a confirmation and as an error, and axe-core runs again with it and its Dismiss button on screen. On Now Playing a button is also marked busy (`.is-pending`, as Save changes is while it saves) and must keep its full opacity, a progress cursor, a 3:1 boundary and axe-core's colour contrast: a busy control keeps focus and stays enabled, so only disabled and `aria-disabled` controls are dimmed. On Now Playing, when the server knows its commit, the footer's link to it must be underlined, its text 4.5:1 against the footer, 24 px tall, and reached by keyboard with a 2 px focus ring 3:1. Once per engine it also fails if the page scrolls sideways at 320 px wide or with 200 % text at 1280 px, requires every checkbox and radio button to be at least 24 by 24 px, tabs through each view requiring a solid focus outline at least 2 px wide, 3:1 against what is behind it, on a control scrolled fully into the window (so every focus ring is measured in both themes), switches the Theme setting to Dark and back (at once, with no live-region text, kept over a reload), and checks the status message stays while the pointer is over it, goes after the pointer leaves, passes a click on its frame (outside the message and the button) through to a control underneath, and is closed by Dismiss with the mouse (focus staying on the control that had it, which WebKit, not focusing a clicked button, used to drop to the page body) and with Enter reached by Tab from the stop before it, focus going back to that stop. Every measurement waits for running CSS transitions to end, because under reduced motion each change still takes one 0.01 ms transition, and on a busy runner a focus ring was otherwise read mid-change in the control's text colour. That includes the states opened by a click: WebKit was still running the Add step button's pressed-to-hover change when its refused form was measured. After each Tab it also waits for the browser to scroll the focused control into the window, which WebKit does at its next rendering update rather than on the key press. It waits the same way before the first Tab, because with an editor open the dialog sends focus on to its first field, and a Tab pressed before WebKit revealed that field sometimes left the next one out of view. `AUTODJ_CPU_THROTTLE=<rate>` slows Chromium's CPU to imitate a loaded runner. `AUTODJ_SCREENSHOTS=<folder>` also saves a full-page screenshot of every view and subtab in every mode for review by eye. Now Playing's Hour preview is opened with the server's answer stood in for, so its table, with fixed and predicted rows and a long unbroken title, is measured too. On a server in stream mode, Settings, Stream's Listener statistics is shown with a stood-in answer too (every format, a long run of days, large numbers), so its summary, both tables and the session lengths are measured filled; the More formats address list is measured as the server has it. Track info is opened on a stood-in song, so its Song structure list (a long unbroken cue name included; Right bracket must move the cue point preview to the next landmark, say it once in the page status as "Preview: ..." and leave focus where it was), its Tags form, a refused save with its errors, the Save or Discard dialog, and its Matched intros (a song intro skipped now, an artist intro with a long unbroken label, the note naming an intro the file skips, and Upload intro refused with its error linked to the file field) are measured too. It also audits the public status pages: `/status`, and each station's `/stations/<slug>/status` that `/api/stations` lists, including a stopped station's "off air" page. In each of the four theme modes it runs axe-core's WCAG 2.2 A and AA rules, checks that the chosen theme is applied and the background is light or dark to match, and tabs through every stop requiring a 2 px focus outline 3:1 against what is behind it; it also fails if a status page scrolls sideways at 320 px, with 200 % text, or with both at once. Where the server has them turned on (`[player_page]`), it audits each of those stations' player page and embeddable player the same way, and also measures every control's boundary against what is behind it (1.4.11). The embed is expected to follow the system theme rather than the web UI's stored choice, and is visited again with `?theme=light` or `?theme=dark` pinning the other one. Once per player page it checks that nothing loads or plays on its own, that the browser's own audio controls have been replaced by a Play button and a Volume slider with a visible label (or, for a station that does not stream, that the page says so), that the song line is the only live region and the playback line the only status region, and that two Left arrows on the slider lower it by ten, read as a percentage, without moving focus or announcing anything. CI starts its server with the player page and embed turned on for the default station, which does not stream there, so the Play button and slider are audited only on a server in stream mode, such as a local run. Where the server has it on (`[requests]`), each listed station's listener request page is audited the same way, as first shown, after a search that finds nothing and with a search refused, and every control's boundary is measured too. CI turns requests on for its server, so the operator's Listener requests card in Queue & Search is audited there as well. It runs on the empty-library server, so lists that only fill with music, listeners or saved items are not covered, and Stream is covered only when the server runs in stream mode. mode, so CI starts a second empty-library server with `--stream` and runs the audit over it again in Chromium. Settings > Analysis workers is shown with two stood-in workers, one too old to apply settings, and a refusal notice, visited again with Songs per claim refused (its error under the fields, linked to the field and focused) and with Pair a worker showing a stood-in code and its command. Settings > Time checks is shown with two stood-in voice packs, one outside its play dates, and visited again with a backwards date range refused, its error on the page and focus on the field. Settings > Song picking is visited again with daypart start hours that give an hour twice refused, the error under the field and linked to it, and focus on the field. Library tools is visited again with a category's backwards season refused and with a new clockwheel's half-filled step hours refused, each error on the page and focus on its field, and its Shows card is shown with a stood-in show on the air, one show's list open with a search result, and Save show refused with its error linked to Name. Voice tracks is shown with a stood-in open song change and booked list and with the microphone and recorder stubbed in the page, so no device or permission prompt is needed: idle, recording, with a take, and with the microphone refused, its error on the page and linked to Record. Once per engine it also records by keyboard: Enter on Record must keep focus there and put "Recording" in the status region once, Alt+R from the Placement select must stop the recording without moving focus and stop the stubbed microphone, a refused booking must show its error linked to Book voice track with focus still there, and leaving the tab while recording must stop the recording, stop the microphone and say so once in the page-wide status region. Card, fieldset and divider edges (`--border`) are decoration, not control boundaries, and are not held to 3:1. It does not check forced colours, which the static contracts cover; `tests/jsmodules/a11y-contract.test.js` also checks every theme token pair in both themes.

Checkboxes and radio buttons are a deliberate exception to the authored control-boundary rule. In the default color mode they keep the browser and operating system's native appearance; AutoDJ does not replace that appearance or draw a custom border. The forced-colors rules may apply system colors such as `CanvasText` and `Highlight`, but they do not disable the native appearance. Test both checked and unchecked states during release sampling when a sampled flow contains these controls.

Settings > Global > Stations is audited again with a refused New station request from a stood-in server.
The error must appear beside Station ID and link to that field. Submitting from the Create
button must move focus to Station ID without repeating the error in the status region.
Submitting with Enter while Station ID already has focus must keep focus there and announce
the same error once through the shared status helper. A stood-in successful create
must announce once in the panel's status region and move focus to Switch. The audit never
creates a station; the stand-in answers every create request.

Settings > Updates is shown with a stood-in update: its release notes link, Update AutoDJ, Go
back, a failed last update with its recovery commands (a long unbroken path included, for reflow)
and Restart AutoDJ. Enter on Update, Go back and Restart must each open the confirmation with focus
moving straight to Cancel, not through the confirm button, and a message that says the stream goes off the air or, for Go back, what is lost since
the backup's date. Each open confirmation must be marked `aria-modal` without being modal, with its
form out of the accessibility tree and Cancel as its last button; its backdrop must cover the page
and ignore a click, Tab and Shift+Tab must stay on its two buttons, and a click sent straight to
the Now Playing tab must leave it unselected and focus on Cancel. Escape must close it, and
for Restart Cancel and a refused Restart must too, each moving focus straight from the dialog's
button back to the button that opened it, never through the page body. The audit never restarts
or updates the server.

## Announcement contract

Every message the interface reports follows three rules. They exist because a live region that is
rewritten with text a screen reader has already heard is the single most common cause of the
interface repeating itself.

- A live region is written only when its message actually changes. `announceStatus()` in
  `src/autodj/static/modules/live-region.js` is the shared writer for that; by default it returns
  false and touches nothing when the region already carries the text. The one exception is
  `force: true`, for the result of something the user just did (pressing Move up twice, the same
  search twice): the region is cleared and the same text written again, so it is heard again.
- A value that ticks -- an elapsed-seconds counter, a playback position -- never lives inside a
  region that speaks. It goes in a sibling marked `aria-live="off"`, or on an attribute that is
  refreshed only while the control is not focused. `#lib-job-elapsed` next to `#lib-job-status` is
  the reference example.
- One message has exactly one automatic announcement path. A visible mirror of a transient status
  carries `aria-hidden="true"` and no role, so it shows without speaking. The page-level
  `#status-toast` is that mirror; `#cue-legend` and the stale-playback note follow the same rule.
  Static result text that users may browse stays exposed with `aria-live="off"`; announce its
  completed result through `announceStatus()` so updates stay quiet while the value remains
  available in the reading order. The mirror's Dismiss button sits beside it in
  `#status-toast-box`, outside the mirror and every live region, so it adds nothing to the one
  announcement, and showing the message never moves focus to it.

When adding a status message, write it through `announceStatus()` rather than assigning
`textContent`, and check the region it lands in is not also inside another live region.

## UI wording

Use the same concise numeric text on screen and in accessible names, values and status
messages. Preserve codes and identifiers exactly, including leading zeroes. Never insert
spaces or punctuation between characters to influence screen-reader pronunciation.
Use `HH:MM` or `HH:MM:SS` for clock times and `m:ss` or `h:mm:ss` for durations,
with the existing locale, time zone and AM/PM context. Reuse `fmtTime` for browser durations.
Do not hide `3:45` from assistive technology and substitute “3 minutes 45 seconds”, or spell
out numbers solely on the assumption that NVDA needs it. Actual broadcast speech is separate.

Keep native labels short. Put help outside labels and make it available through normal
browsing rather than repeating it with `aria-describedby` on every focus. Format examples,
ranges and explanations of restrictions can stay in that help; they do not need to be linked
to every field. Expandable help is available after opening its named `details` control.
Keep units and station context where needed to identify a value, and associate validation
errors with the affected field. Add a focus description only when it supplies essential
meaning that the control and its surrounding context do not provide.
Check that hidden settings hide their help too, and that errors still set `aria-invalid`
and receive focus when appropriate.

Keep text that supplies meaning a symbol alone lacks, such as missing-value states, key
names and the sign of a negative value. A screen-reader-specific wording exception needs a
reproduced problem and a recorded browser/screen-reader sample; automated tests should not
require expanded speech merely because an earlier implementation used it.

## Release sampling

Before every release, each flow below must be sampled with either NVDA and Firefox or NVDA and Chrome, by a person or by an agent that drives the page and captures NVDA's speech; the record says which:

- Authentication, session expiry, and connection-status changes. A dropped connection says
  "Disconnected, retrying" once and "Live" once when it returns, and playback (Listen here and
  browser playback) keeps playing through it; a session that has ended stops playback and opens
  the pairing dialog. When AutoDJ stays out of reach, the page says once that a reload may be
  needed to sign in again, and nothing more while it retries.
- Section-tab and disclosure navigation using the keyboard, including focus placement.  Moving
  between tabs says the tab's name and "selected" once, not "selected selected".
- Settings subtabs: the arrow keys, Home and End move between them and skip Stream outside
  stream mode; clicking one moves focus to its panel's heading; the page reopens on the last
  one used; and Station, Profiles, Global, Server and Global, Stations load their collection tables when shown.  Settings that have no
  effect stay hidden, for example the DJ-mix options with saved segue points.
- Playback controls, seeking, volume, and the spoken hotkeys.
- Search, queue additions, reordering, removal, and empty states.
- Now-playing changes, persistent metadata, cue descriptions, and timed lyrics.
- Track landmarks (#60): Track info's Song structure read as a list of plain text ("Drop, 1:35,
  bar 49"); Right and Left bracket in Track info
  moving the cue point preview and saying each landmark once ("Preview: ..."), with focus staying
  put; on Now Playing saying the landmark of the song on air ("On air: ..., in 0:12")
  without moving it, and moving it only with Bracket keys seek the song on air checked (that
  checkbox read with its label, unchecked by default, and its help); Shift+U saying what is coming
  next once ("On air: Drop in 0:12, 6 bars"); and none of them firing with Enable keyboard
  shortcuts cleared.
- Settings changes and their status or error feedback.  Settings, Display and keys, Theme: the
  radio group read with its name, its help available through browsing, a choice said as the checked radio button and
  nothing more, and the visible status message's Dismiss button reachable without it being
  announced along with the message.
- Settings, Global, Server: renaming a device (focus back on its Rename action cell, the new name said
  once), and Show pairing code (the code said once, the countdown silent, a device that pairs
  meanwhile said once, and the used code hidden with focus on Show pairing code).
- Library-job status and review of the persistent output log. Leave a job running for several
  minutes and confirm the status is spoken once at the start and once at the end, not repeatedly.
- Stream mode (`serve --stream`): the Settings, Stream subtab, the station name, Copy address,
  the quality choice and listener count, and Listen here starting and stopping the stream in the page,
  and still playing, with nothing said by the stream, after the page's connection drops and returns.
- Stream mode, Settings, Stream, Now-playing feed (a card closed by default: open it first, with
  Enter or Space on its heading, and confirm it is read as collapsed, then expanded): Copy
  now-playing link said once per press,
  Show the next song publicly saved and its result said once, the webhook list read as plain text
  (or the secrets.json note when there are none), and each Send test naming its host and
  saying "Sending" and then the result once, with focus staying on the button.
- Stream mode, Settings, Stream, More formats and Listener statistics (#50), each a card closed
  by default (open each first, with Enter or Space on its heading): AAC quality and
  Opus quality read by label and value, with help available through browsing; a choice saved once it settles and said once ("Opus stream
  on at 64 kbps."), the address list read as plain text with a named Copy button for each
  format; Listener statistics read by heading, the summary as one paragraph, both tables with
  their captions and native column headers (arrow moves add the column heading and
  available row context to plain data cells),
  the session lengths as a list, Refresh statistics, Show and Days to keep each said once, and
  nothing said while the tables are being read.
- DMCA mode (on in Settings > Station > Broadcasting): the "DMCA mode is on" line under the feed links read as
  plain text; Show the next song publicly read as unavailable with its reason, pressing it saying
  the reason once and leaving it unticked; and queueing a song over a limit from Search or
  Library opening the confirm dialog with the limit in words and focus on Cancel, Queue anyway
  (or Play anyway) saying the song was queued over the limit, Cancel saying it was not, and
  focus back on the button pressed either way.
- The public status page (`/status`, and `/stations/<slug>/status` for another station): read
  with headings and the definition list, with and without JavaScript; the song line said once,
  politely, when the song changes, and nothing said on a poll that finds the same song; the next
  song shown only while it is allowed. With a station stopped, its page says it is off air, and
  an open page says so once when the station stops and says the song once when it is back.
- Several stations (#70, #576), with two configured: the Station button read as "Station:
  AutoDJ", button, collapsed, with no menu or submenu announced; Enter expanding it and moving
  focus to the current station's button, read with its state ("AutoDJ, on air, 2 listeners")
  and as current, and the list read as a list, not as clickable; the list read straight after
  the Station button in browse mode; Up, Down, Home, End, Tab and Shift+Tab moving between the
  stations without switching, and a letter acting as the page's shortcut, not jumping to a
  station; a station's listeners updating in place while the list is open, without moving
  focus; Enter on another station switching, with the list closed, focus on the Station button
  read once, collapsed and with the new station's name, no nameless button and no page title
  or document read again, and the switch said once: "Night Owl Radio. Playing Artist — Title.
  On air, 2 listeners." for a station on air, or "Now controlling Night Owl Radio." after the
  connection status's "Off air" for a stopped one, the connection status saying nothing more;
  No in the leave-the-station question leaving focus on that station, with the list open;
  Enter on the current station only closing the list, saying nothing; the first Escape closing
  the list without switching, with focus on the Station button, read as collapsed; the Station
  button pressed again closing it; Tab past the last station leaving the list open; Skip, Play
  or Pause and the queue buttons read by their names alone, without the station; `c` and
  Shift+C; Listen here still playing the station it started on, with its "Playing ..." line;
  and a stopped station's "Off air" said once, with Start reachable on Now Playing.
- Settings, Global, Stations (#797): browse the station list and read New station fields with their short
  labels. Station ID includes its format hint. Choosing a copy reveals Also copy as a group of
  three checkboxes; choosing AutoDJ defaults hides that group and its help. A refused ID or name
  is read once with focus on its field. Check both submission from Create station and Enter
  from the refused field: the latter keeps focus and says the error through the status region.
  Create station says "Created <name>, off air." once and
  focuses Switch; Switch focuses the Station button, now named after the new station.
- The listener request page (`/requests`), without JavaScript:
  - The search field is read with its label. A refused search is read with its error, and the
    page title says "Error".
  - The results are read as a list of links named by their songs.
  - The confirmation is read with the song and the optional name field, with its hint.
  - Each answer page's title and first heading say what happened.
- Settings, Station, Requests: use the Request settings link from Queue & Search,
  verify the Requests tab and heading are selected, then change and save policy.
  Save confirmation and Roughness limit validation must speak in Settings, with
  focus retained on Save or moved to the invalid field. Switching stations must
  discard stale replies. The return link opens Queue & Search.
- Queue & Search, Listener requests: the card is read with its summary.
  - Waiting requests expose Song, Requested ("by <name> at <time>") and Fit columns and an
    Actions column whose Options for the song contains Track info, Approve, Play next and Turn down. Unavailable
    Approve stays reachable and explains why. Recent decisions also offer Track info for the requested song.
    Turn down asks before rejecting; Cancel retains the request and restores focus.
  - A button's result is said once, and focus moves to the next request, or to the card's heading
    when none is left. A refused Approve says why.
  - A refresh that finds a new request says nothing. Hold an older refresh reply
    until after Approve, Play next or Turn down succeeds; its late arrival must
    not restore that request to Waiting or replace the successful decision.
- The player page (`/player`) and the embeddable player (`/embed`, also inside an `<iframe>` with
  a title on another page): Play read as a button, pressing it saying "Connecting to the stream."
  and "Playing." once each and the button then read as Stop; Stop saying "Stopped." with focus
  staying on the button; the Volume slider read with its label and a percentage, moved with the
  arrow keys without anything else being said; the song line said once, politely, when the song
  changes; and a station that is stopped saying it is off air, with Play then explaining that
  the stream could not be played.
- Voice liners: uploading a liner, Test now, and each rotation mode, including the spoken
  result when an upload or test fails.
- Library tools, folder table: arrow onto each checkbox and hear its name and checked state;
  toggle it once, keep focus while saving and after the next poll, and confirm only one save.
  After a failed save, check that the saved value is restored and focus stays on the checkbox.
  Search and History action cells retain cell focus; returning from Track info
  leaves arrow navigation working. An action in a cell that also has an input
  returns to the cell, while an explicitly targeted input retains native focus.
- Queue & Search, browsing: results load on entry. Tab to Type, Folder, Sort, Search text and Search. In the result grid, use
  arrows, Home and End. Press Enter on Track for Track info, or Enter or Space on Actions to open
  Options, where Track info comes first, followed by Play now, Play next and Add to queue. Hear the track count once per
  explicit search and page, with focus staying on Previous or Next (or moving to the other when a page ends).
  Type and Folder changes announce only the track count after the shared
  500 ms delay. Sort stays quiet because it does not change the count;
  Track info returns focus to the cell it opened from. Under Settings > Voice liners, check Options, Play dates and Options, Delete.
  Saving or cancelling dates returns to the row's Actions cell. Confirmed deletion
  moves to a nearby row or the panel fallback and announces the destination.
- Track info, Tags: each field read with its label and, for Year, BPM, Key and ISRC, its help;
  Save tags with a refused field marking it invalid, focusing the first one and reading its
  error; a save said once with focus staying on Save tags; and switching tracks with unsaved tags
  opening the Save, Discard or Keep editing dialog, its explanation read after its name, and Keep
  editing (like Escape) keeping the edits and putting focus back on the control that was pressed.
- Library tools, Categories: Add category and Edit landing on Name; the source radio buttons
  showing the query or the playlist field; Check saying the count once while the count line
  stays silent; a missing name or a refused query said once, marked invalid and focused; Save
  saying the count once and landing on the category's Actions cell; Cancel returning to the
  opening cell or Add category; Options, Delete naming the clockwheels that use the category
  and landing on a nearby row or Add category; and the table never spoken on its 15-second refresh.
  In Clockwheels, a Music condition with Field Category showing the named Category choice;
  multiple categories read with the chosen Match all/any; a legacy category step opening as
  Music with its category selected; a missing category named as unavailable; Category absent
  from voice liner conditions.
- Library tools, Clockwheels: the conditions read as a group named Conditions, each with its
  numbered legend; wildcard and MM:SS help available through browsing without repeating on Value and Upper value; Add condition
  focusing the new condition and saying "Condition 2 added"; Remove condition 2 focusing the
  condition that took its place (or the one before it), saying how many are left, and Add
  condition once none are left; an invalid value or duration marked invalid and focused; Match
  all/Match any and every condition read in the step summary; and saved values and keyboard focus
  preserved when folder, genre or Beets choices refresh, with an open genre list left alone.
- Settings, Schedule and Library tools, Clockwheels: follow the
  [collection-table procedure](#collection-tables), including named columns,
  one table Tab stop, Options menu navigation and editor focus restoration.
  Saved clockwheel actions must name and affect their row, even while another
  wheel is open. Upcoming and Runs must expose their data without action menus.
- Library tools, Clockwheels, the step table: Tab enters a plain grid cell with
  no row-header announcement; arrows, Home/End and Ctrl+Home/End navigate its Step
  and Actions columns. Enter/Space in the Actions cell, Shift+F10 or the
  Applications key opens Options, whose first item is Edit. Alt+Up/Down
  moves the step and says its new position once. Delete behaves like Options,
  Delete, with Undo and no confirmation. Disabled menu actions remain reachable
  and explain their reason. Undo step change and Ctrl+Z restore the step and its
  focus, including after deleting the last step; Ctrl+Z still undoes text in inputs.
- Library tools, Shows: Add show and Options, Edit open the shared dialog on Name;
  check validation, dirty cancellation and focus return. Open list moves to its heading
  and says the total once. Each song's Options has Track info, Move up, Move down
  and Remove; Alt+Up/Down reorder the focused song. Move up on the first song remains
  reachable and explains why it is unavailable. Remove confirms and moves focus to a
  remaining song or the search field. Preserve generation restrictions, duplicate-song
  warnings and quiet refresh. Search results have Options with Track info, Add and Add to edition.
  Check Generate list and Stop show announcements and focus as before.
- Prepared editions: occurrences and takes each have one table Tab stop. A take's
  Options contains Listen, Re-record, Review, Approve, Reattach and Remove.
  Check disabled reasons, receipt-dependent approval, confirmed removals and the
  Reattach Position dialog's cancel/save focus return. Verify reordering preserves
  distinct repeated-song occurrences and existing take bindings. During a pending
  edition save, Remove must remain reachable with its wait reason and send no
  delete request, including if the save begins after its confirmation opens.
  After a station or session change, reopening the edition must allow new saves;
  completion of the old request must not change the new edition view.
- Queue: Track info returns to its original row or the named queue fallback. Options
  owns Move to top, Move up, Move down and confirmed Remove; Clear queue still confirms.
  Check optimistic reordering, rejected-change rollback, duplicate songs, live voice
  conflict choices and keyboard refusal when the station is stopped.
- Voice-track bookings: the shared table shows at most 50 bookings. Options, Cancel
  opens "Cancel this booking?"; cancellation returns to its row, and unavailable
  cancellation retains its reason. Refresh must retain row identity and focus.
  If refresh removes a booking while cancellation fails, retain the visible error
  and associate it with the focused Voice tracks heading.
- EQ: each band's slider, its spoken value, and resetting the bands.
- History: one set of date, text and nonmusic filters updates the table and export.
  Check delayed result counts, rapid changes with slow replies, retained filter focus,
  table navigation, pagination and the empty state. Export includes all matches,
  not just the current page. A refused date range or SoundExchange/nonmusic choice
  keeps the filters and exposes its error. Passive updates do not move the reading
  position or speak. Returning from Track info preserves the filters and page.
- Why this track: reading the reasons for the current pick, and confirming they are not read
  again on their own when the track changes.
- Now Playing, Hour preview: the table read with table navigation (column headers Starts, What,
  Length and Status), both time columns exposing their displayed numeric text without hidden
  word-expanded alternatives, Fixed or Predicted said in the
  Status column; Refresh preview saying the summary once with focus staying on it; nothing said
  by the 30-second refresh or a song change, with the reading position kept; and Shift+H saying
  the summary from another tab; the selected span's result announced once, with
  passive filling and refreshes staying quiet; a failed automatic refresh said
  once, not on every retry; and, on a server slow enough that the preview
  fills in (or with `BUDGET_SECONDS` lowered in a development checkout), Refresh preview ending with "Still
  working out the rest of the preview", the new rows joining without speech or a moved reading
  position, and "Hour preview finished" said once.

For that release, record the date, exact screen reader and browser versions, flows sampled, results, and defects found. Keep this record with the release evidence so readers can find any limits or unresolved defects.

For the opt-in local programme prototype, sample Take local control and Return
to automation with Tab, Enter and Space. Both native buttons remain mounted and
keep focus when their availability changes. Verify the visible status and one
polite announcement per ownership state change, including refusal and recovery;
refreshes must not repeat announcements. Check both themes, focus visibility and
minimum target size. The automated Chromium/axe and signal audit is
`node tests/playwright/local_programme_prototype_audit.mjs`, run after installing
Chromium and FFmpeg. The Playwright stream-audit CI job runs it and uploads the
report directory. Set `LOCAL_PROGRAMME_AUDIT_ROOT` to choose that directory;
the default is `test-results/local-programme-prototype`.
Its page shell uses production markup and owner controls, a synthetic catalog,
and real Player/SQLite/mix-bus/FFmpeg components. It does not establish normal
application startup or screen-reader speech. NVDA capture for this prototype is
assigned to the reviewer; no speech result is inferred from axe or DOM checks.

Do not claim support or verified behavior for NVDA, JAWS, VoiceOver, screen readers generally, or assistive technology generally unless the exact screen-reader/browser pairing and flow named in the claim were tested and recorded. Results from one pairing or flow do not transfer to another.


## Confirmed future voice targets (#524)

Run `node tests/playwright/voice_target_audit.mjs` for the focused Chromium audit.
It serves production markup, styles and the voice tracker with deterministic API
fixtures. It checks Tab to Song change, arrow selection, Tab/Enter confirmation,
refresh focus, reachable Record, 24-pixel target sizing, and axe WCAG 2.2 AA tags
in both themes. The JSON report is `.codex-tmp/voice-target-browser.json`.
This establishes browser interaction evidence, not live audio or NVDA speech.

For the Windows NVDA review in Chrome and Firefox, record versions and the exact
candidate revision. Check these flows with the real station:

1. Select a repeated song occurrence; hear both titles and its ordinal. Confirm
   songs without starting recording. Read Selection separately from Estimated airtime.
2. Record with Alt+R, inspect another target, and refresh. Confirm the take remains
   bound to its starting occurrence. Disappear a target while its transition selector
   has focus; focus must move directly to Song change, never the page body.
3. Resolve each shared conflict choice. Cancel is last; each action has one status
   announcement. Passive estimates stay quiet and focused native controls stay put.
4. Reject an upload through a concurrent edit. Retain and listen to the take, then
   explicitly retry or select another occurrence and listen before booking.
5. Cancel before and during promotion. Check sibling speech and music continuity.
   Pause, expire, stop/restart, and take over/return; dropped speech must not replay.

Capture NVDA speech, keyboard focus and actual heard joins separately. Do not
infer an aired take from an estimate or a previous run's lost temporary booking.

### Initial collection state and announcement lifetime

Before the first collection request completes, verify a spanning `.no-results`
row is present rather than headers alone. When the last focused row disappears,
verify the announcement names the actual fallback control, including a labelled
input such as Profile name. A later persistent focus announcement must survive
the previous action message's dwell timer. The collection-table and live-region
unit tests cover these regressions; browser/speech evidence remains separate.
