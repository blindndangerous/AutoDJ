import {
  AuthenticationRequiredError,
  requestJson,
  withDisabled,
} from "./api-client.js";
import { closeDialog, openDialog } from "./dialog-guard.js";
import { makeSay } from "./live-region.js";
import { clearFieldError, showFieldError, fieldValidationMessage } from "./dom-helpers.js";

let latestAuthState = {};
let stopPairingRefresh = () => {};

export function authenticationState() {
  return latestAuthState;
}

const MAX_SERVER_DETAIL_LENGTH = 200;
// Shown when a session this browser had is revoked or expires.
export const SIGNED_OUT_TEXT = "This browser was signed out. Enter a new pairing code.";

// The pairing lockout explains itself ("Too many wrong pairing codes
// from this device. Try again in 42 seconds."), which tells the user
// whether to wait or fetch a new code.  Anything else falls back.
async function pairingLockoutDetail(response) {
  try {
    const payload = await response.json();
    const detail = payload && typeof payload === "object" ? payload.detail : null;
    if (typeof detail !== "string") return null;
    const text = detail.trim();
    if (!text || text.length > MAX_SERVER_DETAIL_LENGTH) return null;
    return text;
  } catch (_) {
    return null;
  }
}

async function pairingFailureMessage(response) {
  if (response.status === 401) return "That pairing code is invalid or expired.";
  if (response.status === 413) return "That pairing request is too large.";
  if (response.status === 429) {
    const detail = await pairingLockoutDetail(response);
    if (detail) return detail;
    const retryAfter = response.headers?.get?.("Retry-After");
    if (/^[1-9]\d*$/.test(retryAfter || "")) {
      const seconds = Number(retryAfter);
      if (Number.isSafeInteger(seconds) && seconds <= 86400) {
        return `Too many pairing attempts. Wait about ${seconds} seconds before trying again.`;
      }
    }
    return "Too many pairing attempts. Wait before trying again.";
  }
  return "Pairing failed. Check the server and try again.";
}

export function initAuthDialog({
  document,
  fetchImpl = fetch,
  onSuccess = () => location.reload(),
  onSignIn = () => location.reload(),
}) {
  const dialog = document.querySelector("#auth-dialog");
  const form = document.querySelector("#auth-form");
  const token = document.querySelector("#auth-token");
  const deviceName = document.querySelector("#auth-device-name");
  const pairFor = document.querySelector("#auth-pair-for");
  const pairMaxHelp = document.querySelector("#auth-pair-max-help");
  const status = document.querySelector("#auth-status");
  const error = document.querySelector("#auth-error");
  const reasonText = document.querySelector("#auth-reason");
  const submitButton = form?.querySelector('button[type="submit"]');
  if (!dialog || !form || !token || !deviceName || !status || !error
      || !reasonText || !submitButton) {
    throw new Error("Authentication dialog markup is incomplete.");
  }

  let pendingSubmit = null;
  let signInStarted = false;
  const say = makeSay(status, { force: false });

  function clearError() {
    clearFieldError(token, error);
  }

  function announceError(message) {
    showFieldError(token, message, error, status);
  }

  function setBusy(busy) {
    token.readOnly = busy;
    deviceName.readOnly = busy;
    say(busy ? "Pairing browser…" : "");
  }

  async function performSubmit() {
    clearError();
    const invalid = fieldValidationMessage(token);
    let candidate = token.value;
    token.value = "";
    if (!candidate || invalid) {
      await announceError(!candidate ? "Enter the 8-digit pairing code." : invalid);
      return false;
    }

    setBusy(true);
    let failureMessage = null;
    try {
      const response = await withDisabled(form, () => withDisabled(submitButton, () => fetchImpl("/api/pair", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          code: candidate,
          device_name: deviceName.value.trim() || "Paired browser",
          pair_for_days: pairFor?.value ? Number(pairFor.value) : null,
        }),
      })));
      if (!response.ok) failureMessage = await pairingFailureMessage(response);
    } catch (_errorValue) {
      failureMessage = "Pairing failed. Check the server and try again.";
    } finally {
      candidate = "";
      setBusy(false);
    }

    if (failureMessage) {
      await announceError(failureMessage);
      return false;
    }
    if (dialog.open) closeDialog(dialog);
    onSuccess();
    return true;
  }

  function submit() {
    if (pendingSubmit) return pendingSubmit;
    pendingSubmit = performSubmit().finally(() => {
      pendingSubmit = null;
    });
    return pendingSubmit;
  }

  // `reason` says why a browser that was paired is being asked again; it
  // is part of the dialog's description, so it is read as the dialog opens.
  function show(reason = "") {
    stopPairingRefresh();
    const maxIdle = latestAuthState.pairing_max_idle_seconds;
    if (pairMaxHelp) {
      pairMaxHelp.hidden = !Number.isFinite(maxIdle) || maxIdle <= 0;
      pairMaxHelp.textContent = pairMaxHelp.hidden ? ""
        : `This server limits every choice, including Until revoked, to at most ${fmtDuration(maxIdle)} of inactivity.`;
    }
    if (latestAuthState.mode === "trusted_proxy") {
      if (!signInStarted) {
        signInStarted = true;
        onSignIn();
      }
      return;
    }
    reasonText.textContent = reason;
    reasonText.hidden = !reason;
    // Opened with show() and aria-modal, not showModal(), so NVDA keeps its
    // place on the page (#631, see dialog-guard.js).  Tab and Shift+Tab go
    // round the fields and Pair browser; Escape stays in the code field.
    if (!dialog.open) openDialog(dialog, { home: token });
    if (!pendingSubmit) setBusy(false);
    token.focus();
  }

  dialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    token.focus();
  });
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    void submit();
  });

  return { show, submit };
}

function fmtDuration(seconds) {
  const [value, unit] = seconds % 86400 === 0 ? [seconds / 86400, "day"]
    : seconds % 3600 === 0 ? [seconds / 3600, "hour"]
      : seconds % 60 === 0 ? [seconds / 60, "minute"] : [seconds, "second"];
  return `${value} ${unit}${value === 1 ? "" : "s"}`;
}

function validAuthState(value) {
  return value !== null
    && !Array.isArray(value)
    && typeof value === "object"
    && typeof value.required === "boolean"
    && typeof value.authenticated === "boolean";
}

// Checks pairing, then loads the first state and starts the page.  Resolves
// true once started; false when the pairing dialog opened or startup
// failed (onError has said why).
export async function bootstrapAuthenticatedApp({
  fetchImpl = fetch,
  document = globalThis.document,
  requestState = requestJson,
  auth,
  startAuthenticatedApp,
  onPairingExpired = () => {},
  isPlaybackActive = () => false,
  onError = () => {},
}) {
  try {
    let authResponse;
    try {
      authResponse = await fetchImpl("/api/auth/status", { redirect: "manual" });
    } catch (cause) {
      throw new Error("The AutoDJ server is not reachable.", { cause });
    }
    if (authResponse.type === "opaqueredirect") {
      if (latestAuthState.mode === "trusted_proxy") {
        auth.show();
        return false;
      }
      throw new Error("Reload this page to sign in through the gateway.");
    }
    if (authResponse.status === 401) {
      let deniedState;
      try {
        deniedState = await authResponse.json();
      } catch (_) {
        // Native pairing may return a bare 401 rather than JSON.
      }
      if (validAuthState(deniedState)) latestAuthState = deniedState;
      if (deniedState?.mode === "trusted_proxy") {
        throw new Error(
          "SSO sign-in could not be verified. Ask the server administrator to check the proxy's identity settings.",
        );
      }
      auth.show();
      return false;
    }
    if (!authResponse.ok) {
      throw new Error("The AutoDJ server could not check whether this browser is paired.");
    }
    const authState = await authResponse.json();
    if (!validAuthState(authState)) {
      throw new Error("The AutoDJ server sent a reply this page cannot read.");
    }
    latestAuthState = authState;
    if (authState.required && !authState.authenticated) {
      auth.show();
      return false;
    }

    const initialState = await requestState("/api/status");
    startAuthenticatedApp(initialState);
    installPairingRefresh({ document, fetchImpl, auth, onExpired: onPairingExpired, isPlaybackActive });
    return true;
  } catch (errorValue) {
    if (errorValue instanceof AuthenticationRequiredError) return false;
    onError(errorValue);
    return false;
  }
}

function installPairingRefresh({ document, fetchImpl, auth, onExpired, isPlaybackActive }) {
  stopPairingRefresh();
  const interval = latestAuthState.required && latestAuthState.authenticated
    && latestAuthState.mode !== "trusted_proxy"
    ? latestAuthState.pairing_refresh_seconds : null;
  if (!Number.isFinite(interval) || interval <= 0 || !document) return;
  let timer = null;
  let checking = false;
  let stopped = false;
  let lastCheckAt = -Infinity;
  const focusDebounceMs = 1000;
  const focusTarget = document.defaultView || document;
  const stop = () => {
    stopped = true;
    if (timer !== null) clearInterval(timer);
    timer = null;
    document.removeEventListener("visibilitychange", onReturn);
    focusTarget.removeEventListener("focus", onReturn);
    if (stopPairingRefresh === stop) stopPairingRefresh = () => {};
  };
  const onReturn = () => {
    if (document.visibilityState === "hidden" && !isPlaybackActive()) return;
    if (Date.now() - lastCheckAt < focusDebounceMs) return;
    void check();
  };
  const check = async () => {
    if (checking || stopped
        || (document.visibilityState === "hidden" && !isPlaybackActive())) return;
    checking = true;
    lastCheckAt = Date.now();
    try {
      const response = await fetchImpl("/api/auth/status", { redirect: "manual" });
      if (stopped) return;
      if (response.type === "opaqueredirect") {
        if (latestAuthState.mode === "trusted_proxy") {
          stop();
          onExpired();
          auth.show();
        }
        return;
      }
      if (response.status === 401) {
        let deniedState = null;
        try {
          deniedState = await response.json();
        } catch (_) {
          // Native pairing may return a bare 401.
        }
        if (stopped) return;
        latestAuthState = validAuthState(deniedState) ? deniedState : {};
        stop();
        onExpired();
        auth.show(SIGNED_OUT_TEXT);
        return;
      }
      if (!response.ok) return;
      const state = await response.json();
      if (stopped) return;
      if (!validAuthState(state)) return;
      latestAuthState = state;
      if (state.mode === "trusted_proxy" || !state.required || !state.authenticated) {
        stop();
        if (!state.required) return;
        onExpired();
        if (state.mode === "trusted_proxy") auth.show();
        else auth.show(SIGNED_OUT_TEXT);
      }
    } catch (_) {
      // A temporary transport failure does not establish that the session ended.
    } finally {
      checking = false;
    }
  };
  stopPairingRefresh = stop;
  document.addEventListener("visibilitychange", onReturn);
  focusTarget.addEventListener("focus", onReturn);
  timer = setInterval(() => {
    if (document.visibilityState !== "hidden" || isPlaybackActive()) void check();
  }, interval * 1000);
}

export function handleWebSocketAuthenticationClose(
  event,
  { auth, onExpired = () => {} },
) {
  if (!event || event.code !== 4401) return false;
  onExpired();
  auth.show(SIGNED_OUT_TEXT);
  return true;
}

// After an abnormal close (1006) the auth status is checked before the
// reconnect.  A 401, or a reply that says this browser is no longer
// paired, ends the session.  A probe that does not reach AutoDJ is
// reported to onUnreachable and the retry goes on: signInRedirect is true
// when something in front of AutoDJ (Cloudflare Access) redirected the
// probe to a sign-in page, which only a page reload can follow.
export async function reconnectWebSocketAfterClose({
  event,
  fetchImpl = fetch,
  auth,
  onExpired = () => {},
  onUnreachable = () => {},
  reconnect,
}) {
  if (event?.code === 1006) {
    try {
      // Not followed: a redirect here is a sign-in page on another origin,
      // which a script reading it would only see as a network error.
      const response = await fetchImpl("/api/auth/status", { redirect: "manual" });
      if (response.type === "opaqueredirect") {
        if (latestAuthState.mode === "trusted_proxy") {
          onExpired();
          auth.show();
          return false;
        }
        onUnreachable({ signInRedirect: true });
      } else if (response.status === 401) {
        onExpired();
        auth.show(SIGNED_OUT_TEXT);
        return false;
      } else if (response.ok) {
        const authState = await response.json();
        if (!validAuthState(authState) && latestAuthState.mode === "trusted_proxy") {
          throw new Error("The AutoDJ server sent a reply this page cannot read.");
        }
        if (!validAuthState(authState)
            || (authState.required && !authState.authenticated)) {
          onExpired();
          auth.show(SIGNED_OUT_TEXT);
          return false;
        }
      }
    } catch (_errorValue) {
      // Status can be unavailable during a genuine server restart, or a
      // network outage.  The WebSocket retry goes on either way.
      onUnreachable({ signInRedirect: false });
    }
  }
  reconnect();
  return true;
}
