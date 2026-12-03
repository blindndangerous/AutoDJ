# 11. Verify browser accessibility with interaction and speech evidence

Date: 2026-10-16
Status: Proposed; retrospective description of existing implementation.
Decision authority: Project maintainer; explicit acceptance pending.

## Context and scope

AutoDJ exposes substantial playback and station control through the browser.
The repository already defines an announcement contract, keyboard conventions,
browser audits, and release speech samples. This record connects those existing
requirements to architecture; it does not certify WCAG conformance.

This record reconstructs the current boundary from the linked implementation,
tests, and operational docs. Original decision dates and deliberations are not
established. The options below are tradeoffs for review, not historical claims.

## Proposed decision and constraints

Keep the served UI in native HTML/CSS/ES modules with accessible interaction
contracts, and use both automated browser checks and documented screen-reader
release samples to evaluate changes.

- Prefer native controls, short labels, visible keyboard focus, and help that
  remains available without repeatedly announcing long explanations.
- Route transient announcements through the shared live-region helper. One
  message has one automatic announcement path; ticking counters stay quiet.
- Dialog, tab, and keyboard changes must preserve meaningful focus and work
  without requiring pointer input. Keep visual and spoken numeric text consistent.
- Check themes, contrast, reduced motion, forced colors, and relevant responsive
  layouts using the documented audit surface.
- State exactly which browser/screen-reader combinations and flows were sampled,
  how sampling was performed, defects found, and method limitations. An agent
  reading speech output is not a claim that a person listened.
- Node tooling is development/test infrastructure; the served UI requires no
  JavaScript framework build step.

## Alternatives for review

- Native modules plus interaction/speech evidence: fits the existing UI and
  exercises actual behavior; audits and samples still have coverage limits.
- Static markup checks alone: cheap regression detection, but cannot establish
  focus behavior, announcements, or what a screen reader speaks.
- Adopt a component framework for accessibility: reusable patterns may help,
  but migration adds a build/runtime model and cannot substitute for verification.

## Consequences and revisit conditions

UI changes must identify affected interaction paths and follow the release
sampling rules. Avoid duplicating the detailed contracts here; their canonical
home stays in the accessibility guide. Revisit when UI delivery or supported
assistive-technology expectations change.

## Implementation and operational references

- [Accessibility contracts and sampling](../accessibility-testing.md),
  [contribution checks](../../CONTRIBUTING.md), and [release evidence](../accessibility-samples/0.21.0.md).
- [Live regions](../../src/autodj/static/modules/live-region.js),
  [dialogs](../../src/autodj/static/modules/confirm-dialog.js),
  [the dialog guard](../../src/autodj/static/modules/dialog-guard.js),
  [hotkeys](../../src/autodj/static/modules/hotkeys.js), and [HTML](../../src/autodj/static/index.html).
- [Development tooling](../../package.json) and [CI](../../.github/workflows/ci.yml).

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
| `ADR-0011-01` | The visual status mirror does not add a second automatic announcement path. | automated | `tests/jsmodules/live-region.test.js::keeps the visible mirror out of the accessibility tree` |
| `ADR-0011-02` | An unchanged status does not rewrite its live region during passive updates. | automated | `tests/jsmodules/live-region.test.js::does not rewrite a region that already carries the message` |
| `ADR-0011-03` | Cancel and Escape return focus to the opener after the dialog closes, straight from the dialog's button and never through the page body. Over another modal dialog, the confirmation lets go of focus before it closes and takes it again once closed (#385). Each opening is answered at its own action, before the dialog closes, and removes its listeners then; a later close event only checks focus, so it cannot answer or act for a later opening; one whose action is running when the browser closes the dialog answers with the action's result. | automated | `tests/jsmodules/confirm-dialog.test.js::puts focus back on the opener only once the dialog has closed, after Cancel`, `tests/jsmodules/confirm-dialog.test.js::does the same for Escape, and holds Escape while the action runs`, `tests/jsmodules/confirm-dialog.test.js::lets go of focus and takes it back once closed, over an editor dialog (#385)`, `tests/jsmodules/confirm-dialog.test.js::ignores the last confirmation's close event when another opens before it comes`, `tests/jsmodules/confirm-dialog.test.js::answers each opening at its own action, so a late close event leaves no listener behind`, `tests/jsmodules/confirm-dialog.test.js::answers a running action with its own result when the browser closes the dialog under it`, `tests/jsmodules/station-create.test.js::Cancel and Escape close deletion without a request and return focus to the owning cell` |
| `ADR-0011-04` | A release records the required real-browser and screen-reader sample with scope and limitations. | manual | Follow docs/accessibility-testing.md; record exact engine, screen reader, flows, defects, and whether a person listened. |
| `ADR-0011-05` | A confirmed action that names another control moves focus straight to it from the dialog's button, never through the opener or the page body. | automated | `tests/jsmodules/confirm-dialog.test.js::moves focus to the action's target, not the opener, after a confirm` |
| `ADR-0011-06` | The shared confirmation opens with `show()`, not `showModal()`, unless another modal dialog is open; it is marked `aria-modal`, its form has `role="none"`, Cancel is its last button and the one the browser focuses as it opens (`autofocus`), and while it is open a backdrop takes clicks, Tab and Shift+Tab stay in it, focus sent to the page returns to Cancel, and a click, press, Enter, Space, submission or typed input aimed at the page does not reach it. | automated | `tests/jsmodules/confirm-dialog.test.js::opens with show(), aria-modal, the form out of the tree, Cancel last and the backdrop shown`, `tests/jsmodules/confirm-dialog.test.js::keeps Tab, Shift+Tab and focus in the dialog, and the backdrop does nothing`, `tests/jsmodules/confirm-dialog.test.js::stops a page control activated while it is open, as a screen reader may` |
| `ADR-0011-07` | With NVDA in browse mode, Enter on a newly opened confirmation cancels it, and closing it reads the control focus returns to, not the top of the page. | manual | Open and close a confirmation such as Restart AutoDJ in Settings, Updates with NVDA in Chrome and Firefox; record the revision, versions, flows, speech, and whether a person listened. |
| `ADR-0011-08` | Every other dialog the page opens (editors, Browse…, Track info's unsaved changes, device Rename, the keyboard shortcuts list, pairing) opens the same way through `modules/dialog-guard.js`: `show()` and `aria-modal`, not `showModal()`, unless a modal dialog is open; a backdrop takes clicks; Tab and Shift+Tab go round the top dialog's controls; focus or a press aimed at the page, or at a dialog under it, does not reach it; Escape fires the dialog's cancel event; its safe button is last; and closing moves focus straight to the opener or the action's target, never through the page body. | automated | `tests/jsmodules/dialog-guard.test.js::opens with show() and aria-modal, with the backdrop shown until it closes`, `tests/jsmodules/dialog-guard.test.js::keeps Tab, Shift+Tab and focus in the dialog, past controls Tab cannot reach`, `tests/jsmodules/dialog-guard.test.js::stops a page control activated while it is open, as a screen reader may`, `tests/jsmodules/dialog-guard.test.js::fires cancel on Escape and closes with focus straight back on the opener`, `tests/jsmodules/dialog-guard.test.js::moves focus straight to a target, the opener inert while the dialog closes`, `tests/jsmodules/dialog-guard.test.js::stacks a dialog opened from another: only the top one guards`, `tests/jsmodules/path-picker.test.js::opens with show() and aria-modal, Cancel last, and keeps Tab and Escape in the dialog` |
| `ADR-0011-09` | With NVDA in browse mode, Enter on a newly opened Browse… dialog does not choose the folder, and closing each dialog in `ADR-0011-08` reads the control focus returns to, not the top of the page. | manual | Open and close each dialog listed in docs/accessibility-testing.md with NVDA in Chrome and Firefox; record the revision, versions, flows, speech, and whether a person listened. |
| `ADR-0011-10` | Outside non-pointer focus enters each tablist on its selected tab, or its first visible tab when none is selected. Internal movement, pointer clicks and browse-mode focus-then-click activation remain available. | automated | `tests/jsmodules/tabs.test.js::redirects outside focus to the selected main tab without blocking activation`, `tests/jsmodules/subtabs.test.js::uses the selected or first visible entry in every Settings tab group` |
| `ADR-0011-11` | Shared announcers preserve repeat timing, dynamic regions and string tones; an old dwell timer cannot clear a newer persistent announcement. | automated | `tests/jsmodules/live-region.test.js::creates one string-tone announcer with dynamic regions and preserved repeat timing`, `tests/jsmodules/live-region.test.js::does not let an old dwell clear a newer persistent announcement` |
| `ADR-0011-12` | Shared busy presentation survives overlapping owners and stops delayed speech on release. | automated | `tests/jsmodules/api-client.test.js::keeps busy state until the last owner ends and cancels delayed pending speech` |
| `ADR-0011-13` | Card refresh wiring responds only to its own toggle and supports disposal. | automated | `tests/jsmodules/card-state.test.js::refreshes only its own open toggle and disposes the close listener` |
| `ADR-0011-14` | Selection feedback waits 500 ms after its result is available; newer selections and cancellation invalidate older queued messages and late replies. | automated | `tests/jsmodules/live-region.test.js::waits 500 ms and replaces pending selection feedback`; `tests/jsmodules/live-region.test.js::rejects obsolete asynchronous results and cancels queued speech` |

## Amendment 2026-10-27: dialog focus never rests on the page body

The confirmation's buttons no longer let go of focus before it closes. Focus
rested on the page body for a moment, and NVDA in Firefox read the page's
first link before the control focus returned to
([#602](https://github.com/blindndangerous/AutoDJ/issues/602)). Focus now goes
from the dialog's button straight to the opener, which the browser restores
as a modal dialog closes, or straight to the control an action names, with
the opener inert while the dialog closes so the browser does not restore it
first. `ADR-0011-03` gains Escape and the page-body condition; `ADR-0011-05`
is new. Whether NVDA reads each close correctly remains a manual check.

## Amendment 2026-10-28: the confirmation opens without showModal()

The 2026-10-27 change did not stop NVDA reading "Skip to main content".
NVDA reads a web dialog in a browse-mode document of its own. Behind a
`showModal()` dialog, Chrome marks every other node ignored
(`activeModalDialog`: 195 exposed nodes fell to 16), so NVDA's page
document lost its caret, and when the dialog closed NVDA spoke the page
document's line at the caret, its top line, before the focused control.
On opening, NVDA reads a new dialog document through (say all on page
load), leaving its cursor on the last button, so Enter in browse mode
pressed Restart in Chrome
([#627](https://github.com/blindndangerous/AutoDJ/issues/627)).

The shared confirmation therefore opens with `show()` and `aria-modal`,
which leaves the page in the accessibility tree, with Cancel as the last
button (`ADR-0011-06`). The page is not made inert or `aria-hidden`, which
would hide it from NVDA again, so a screen reader that ignores `aria-modal`
can still read it; a click, press, Enter, Space, submission or typed input
aimed at the page while the dialog is open is stopped before the page sees
it. Opened over another modal dialog, it still uses `showModal()` and lets
go of focus before closing, as other modal dialogs do (#385). NVDA evidence for `ADR-0011-07`: on 2026-10-28, with
NVDA 2026.2 in Chrome and Firefox (browser versions not recorded), on
revision f075dfd7 with this behaviour selected for the trial. Flows: the
Restart AutoDJ confirmation in Settings, Updates opened, Tab and Shift+Tab
inside it, Enter on opening, Escape, and Cancel. Enter on opening
cancelled. Tab went round Restart and Cancel. Escape and Cancel returned
focus to Restart AutoDJ, with no skip link in either browser. NVDA
said "button Restart AutoDJ", the page document's line at its caret,
then "Restart AutoDJ button", the focus. NVDA speaks the caret line
whenever focus moves into another browse-mode document, so the page
cannot avoid this double read. An agent read NVDA's speech; no person
listened.

## Amendment 2026-10-29: every dialog opens without showModal()

The other dialogs still opened with `showModal()`, so NVDA read "Skip to
main content" as they closed, and in the Browse… dialog, where Select this
folder came last, Enter after NVDA read the dialog could choose the folder
([#631](https://github.com/blindndangerous/AutoDJ/issues/631)). The
confirmation's guard moved to `modules/dialog-guard.js`, which the editors,
Browse…, Track info's unsaved changes, device Rename, the keyboard
shortcuts list and pairing now share (`ADR-0011-08`). Dialogs opened from
one another stack, and only the top one guards, so a confirmation over an
editor now opens with `show()` as well. Browse… and device Rename put
Cancel last. None of these dialogs lets go of focus before it closes any
more. `ADR-0011-09` is the NVDA check; it has no recorded evidence yet.

## Amendment 2026-10-31: browse-mode tab entry

The owner requires the shared main and Settings tablists to redirect outside
focus from an unselected tab to the selected tab in that group. If the group has
no selected tab, its first visible tab remains the entry point. This explicitly
authorized correction does not accept the rest of this retrospective Proposed
record. ADR disposition: `update_existing_adr`.

NVDA 2026.2 browse-mode Ctrl+Home then Tab can target a negative-tabindex tab
from its buffer. Native browser Tab already enters correctly; testing only that
path missed the defect. The shared [tablist helper](../../src/autodj/static/modules/tablist.js),
[main router](../../src/autodj/static/modules/tabs.js) and
[Settings groups](../../src/autodj/static/modules/subtabs.js) apply the entry
guard. Focus from inside the same tablist and pointer presses remain unchanged.
Do not intercept click: browse-mode Enter focuses then clicks the original tab,
and that original click must still select it after a focus redirect.

The [visual audit](../../tests/playwright/visual_audit.mjs) exercises direct
outside `element.focus()`, pointer clicks, focus-then-click activation and group
navigation in Chromium and Firefox. Follow the
[NVDA procedure](../accessibility-testing.md#tab-entry-with-nvda) for actual speech.
The known repeated editor title/help/form speech is recorded separately in the
accessibility guide; one DOM focus and one NVDA event do not justify another
editor runtime change.

## Verification

Run the following checks for affected changes and record results and platform
limits in the relevant PR. Test links do not establish execution or change this
record's Proposed status.

- [ ] Verify announcement behavior with [live-region tests](../../tests/jsmodules/live-region.test.js).
- [ ] Verify dialog/focus and keyboard behavior with
  [dialog tests](../../tests/jsmodules/confirm-dialog.test.js),
  [dialog guard tests](../../tests/jsmodules/dialog-guard.test.js) and
  [hotkey tests](../../tests/jsmodules/hotkeys.test.js).
- [ ] Run the applicable [browser visual audit](../../tests/playwright/visual_audit.mjs)
  on a running server according to the accessibility guide.
- [ ] For a release, record the required screen-reader sample and link it from
  release notes; existing historical samples do not verify new changes.

## Evidence gaps

Browser/speech checks have explicit limits, and CI does not exercise every
engine. This documentation pass changes no UI and does not create a fresh
release sample. Maintainer acceptance of the reconstructed decision is pending.

## Amendment 2026-10-31: shared browser-page helpers

Shared browser `makeSay` delegates repeat handling and mirroring to
`announceStatus`, with string tones and unchanged operator wording. `withDisabled`
owns busy presentation and delayed pending speech while preserving focused native
controls. Its `keepEnabled` option gives an unfocused Save the same guard, without
`disabled` (#331). It runs nothing for an already-cancelled view; work spanning
several requests uses its `markPending` presentation. Every write to a region,
including `writeLive` and `writeQuietly`, takes it over from an older pending
announcement or dwell. `onCardOpen` prevents nested toggles from triggering unrelated refreshes.
These helpers do not establish fresh screen-reader evidence or change this ADR's
Proposed status.

## Superseded amendment 2026-11-15: quiet selection-driven hints

Following the Browse fix and requested app-wide audit in
[#780](https://github.com/blindndangerous/AutoDJ/issues/780), this amendment
incorrectly silenced successful selection results. That was not the intended
feedback behavior. Its selection scope and preserved explicit-action/error
paths remain useful history, but its quiet-result decision is superseded by the
correction below. No new screen-reader evidence was established.

## Correction 2026-11-15: delay selection result feedback (#785)

Issue [#785](https://github.com/blindndangerous/AutoDJ/issues/785) corrects the
quiet-result decision above. Use the shared `createSelectionAnnouncer` to
announce a successful result once, 500 ms after that result becomes available.
Each new selection invalidates pending feedback and timers for the previous choice;
only the latest choice may speak. Apply this to Browse Type, Folder and Sort;
Cart page; Listener statistics period; Hour preview span; Voice tracks Song
change; and Categories/Clockwheel condition counts. Explicit actions and errors
keep their existing announcements; passive refreshes stay quiet. See the
[selection checks](../accessibility-testing.md#selection-driven-updates).
This correction does not establish fresh NVDA evidence, and the timer does not
measure when speech finishes.

## Clarification 2026-11-15: additional information only (#787)

The operator's speech review in [#787](https://github.com/blindndangerous/AutoDJ/issues/787)
clarifies when selection feedback is useful. Only announce results that add
information the native control did not speak:
Browse Type/Folder announce only the track count; Sort stays quiet. Cart page
announces occupied carts. Hour preview and condition counts keep delayed results.
Voice tracks and Listener statistics do not repeat selection summaries.

Recording progress remains readable but is not a live region or a description of
the focused recording toggle. Start/stop results and real error/recovery notices
remain announced. Brief ranges and consequences stay beside controls; detailed
operational explanations belong in help. This supersedes the broader list of
spoken selections in the earlier #785 correction, not its cancellation contract.

Check all screens, not just Settings. Speak information the action adds, rather
than repeating the selected option or the control that receives focus. Keep
longer explanations in Help. Tests should protect labels, useful feedback and
error handling without requiring unnecessary prose. When a screen-reader
workaround adds speech, record the problem it solves and check that it still
helps in actual use. Automated checks alone cannot judge that.

## Amendment 2026-12-02: Preserve codes and identifiers

Use the original character sequence in visible text, accessible text, status
announcements and clipboard output throughout AutoDJ. Preserve leading zeroes.
Do not insert separators to control screen-reader pronunciation. This applies
to browser pairing and the worker pairing flow covered by `ADR-0008-30`.
The operator confirmed this rule. This record remains Proposed.
