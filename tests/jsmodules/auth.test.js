import { readFileSync } from "node:fs";
import { join } from "node:path";

import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  SIGNED_OUT_TEXT,
  bootstrapAuthenticatedApp,
  handleWebSocketAuthenticationClose,
  initAuthDialog,
} from "../../src/autodj/static/modules/auth.js";
import { AuthenticationRequiredError } from
  "../../src/autodj/static/modules/api-client.js";

function installDialogMarkup() {
  document.body.innerHTML = `<dialog id="auth-dialog"
      aria-labelledby="auth-title" aria-describedby="auth-reason auth-help">
    <form id="auth-form" method="dialog" novalidate>
      <h2 id="auth-title">Pair this browser</h2>
      <p id="auth-reason" hidden></p>
      <p id="auth-help">Enter the pairing code shown by the server.</p>
      <label for="auth-token">Pairing code</label>
      <input id="auth-token" name="code" aria-required="true">
      <label for="auth-device-name">Device name</label>
      <input id="auth-device-name" name="device_name">
      <label for="auth-pair-for">Pair for</label>
      <select id="auth-pair-for" name="pair_for_days"><option value="" selected>Until revoked</option>
        <option value="1">1 day</option><option value="7">7 days</option>
        <option value="30">30 days</option><option value="90">90 days</option></select>
      <p id="auth-pair-max-help" hidden></p>
      <p id="auth-error" class="field-error" hidden></p>
      <button id="auth-submit" type="submit">Pair browser</button>
    </form><p id="auth-status" role="status" aria-live="polite"
      aria-atomic="true"></p>
  </dialog>`;
  const dialog = document.querySelector("#auth-dialog");
  dialog.show = vi.fn(() => dialog.setAttribute("open", ""));
  return {
    dialog,
    deviceName: document.querySelector("#auth-device-name"),
    error: document.querySelector("#auth-error"),
    form: document.querySelector("#auth-form"),
    submitButton: document.querySelector("#auth-submit"),
    status: document.querySelector("#auth-status"),
    token: document.querySelector("#auth-token"),
  };
}

function response({ ok, status, json, retryAfter } = {}) {
  return {
    ok,
    status,
    json: vi.fn().mockResolvedValue(json),
    headers: {
      get: vi.fn((name) => {
        if (name.toLowerCase() === "retry-after") return retryAfter ?? null;
        if (name.toLowerCase() === "content-type") return "application/json";
        return null;
      }),
    },
  };
}

function visibleDocument() {
  const original = Object.getOwnPropertyDescriptor(document, "visibilityState");
  Object.defineProperty(document, "visibilityState", {
    configurable: true, value: "visible",
  });
  return () => {
    if (original) Object.defineProperty(document, "visibilityState", original);
    else delete document.visibilityState;
  };
}

describe("initAuthDialog", () => {
  it("validates blank and malformed pairing codes on submit before pairing", async () => {
    const els = installDialogMarkup();
    els.token.pattern = "[0-9]{8}";
    const fetchImpl = vi.fn().mockResolvedValue(response({ ok: true, status: 200 }));
    const onSuccess = vi.fn();
    const auth = initAuthDialog({ document, fetchImpl, onSuccess });
    auth.show();
    expect(els.token.validity.valueMissing).toBe(false);
    expect(els.token.hasAttribute("aria-invalid")).toBe(false);
    for (const value of ["", "123", "abcdefgh"]) {
      els.token.value = value;
      await auth.submit();
      expect(fetchImpl).not.toHaveBeenCalled();
      expect(document.activeElement).toBe(els.token);
      expect(els.token.getAttribute("aria-invalid")).toBe("true");
      expect(els.error.hidden).toBe(false);
    }
    els.token.value = "12345678";
    await auth.submit();
    expect(fetchImpl).toHaveBeenCalledOnce();
    expect(onSuccess).toHaveBeenCalledOnce();
  });

  it("associates pairing refusals with the code field without replacing its help", async () => {
    const els = installDialogMarkup();
    els.token.setAttribute("aria-describedby", "auth-help");
    const auth = initAuthDialog({ document, fetchImpl: vi.fn().mockResolvedValue(response({ ok: false, status: 401 })) });
    els.token.value = "wrong";
    await auth.submit();
    expect(els.token.getAttribute("aria-describedby")).toBe("auth-error auth-help");
    expect(els.error.textContent).toBe("That pairing code is invalid or expired.");
    expect(document.activeElement).toBe(els.token);
  });

  it("sends the selected pairing duration as an integer", async () => {
    const els = installDialogMarkup();
    document.querySelector("#auth-pair-for").value = "7";
    const fetchImpl = vi.fn().mockResolvedValue(response({ ok: true, status: 200 }));
    els.token.value = "12345678";
    await initAuthDialog({ document, fetchImpl }).submit();
    expect(JSON.parse(fetchImpl.mock.calls[0][1].body).pair_for_days).toBe(7);
  });
  let localStorageSet;
  let sessionStorageSet;

  beforeEach(() => {
    document.body.innerHTML = "";
    localStorageSet = vi.fn();
    sessionStorageSet = vi.fn();
    Object.defineProperty(globalThis, "localStorage", {
      configurable: true,
      value: { setItem: localStorageSet },
    });
    Object.defineProperty(globalThis, "sessionStorage", {
      configurable: true,
      value: { setItem: sessionStorageSet },
    });
  });

  it("posts pairing code once, clears it immediately, and invokes success", async () => {
    const els = installDialogMarkup();
    let resolvePairing;
    const fetchImpl = vi.fn(() => new Promise((resolve) => {
      resolvePairing = resolve;
    }));
    const onSuccess = vi.fn();
    const auth = initAuthDialog({ document, fetchImpl, onSuccess });
    els.token.value = "12345678";
    els.deviceName.value = "Kitchen tablet";

    const first = auth.submit();
    const duplicate = auth.submit();

    expect(els.token.value).toBe("");
    expect(els.form.getAttribute("aria-busy")).toBe("true");
    expect(els.token.readOnly).toBe(true);
    expect(els.token.disabled).toBe(false);
    expect(els.submitButton.disabled).toBe(true);
    expect(els.status.textContent).toBe("Pairing browser…");
    expect(fetchImpl).toHaveBeenCalledTimes(1);
    expect(fetchImpl).toHaveBeenCalledWith("/api/pair", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ code: "12345678", device_name: "Kitchen tablet", pair_for_days: null }),
    });

    auth.show();
    expect(els.token.readOnly).toBe(true);
    expect(els.submitButton.disabled).toBe(true);
    expect(els.status.textContent).toBe("Pairing browser…");

    resolvePairing(response({ ok: true, status: 200 }));
    await Promise.all([first, duplicate]);

    expect(onSuccess).toHaveBeenCalledOnce();
    expect(els.token.value).toBe("");
    expect(document.body.textContent).not.toContain("12345678");
    expect(localStorageSet).not.toHaveBeenCalled();
    expect(sessionStorageSet).not.toHaveBeenCalled();
  });

  // #631: show() and aria-modal, not showModal(), so NVDA keeps its place.
  it("opens once with show() and aria-modal, and neither cancel nor Escape closes it", () => {
    const els = installDialogMarkup();
    const auth = initAuthDialog({ document, fetchImpl: vi.fn() });

    auth.show();
    auth.show();
    const cancelEvent = new Event("cancel", { cancelable: true });
    els.dialog.dispatchEvent(cancelEvent);

    expect(els.dialog.show).toHaveBeenCalledOnce();
    expect(els.dialog.getAttribute("aria-modal")).toBe("true");
    expect(cancelEvent.defaultPrevented).toBe(true);
    expect(document.activeElement).toBe(els.token);

    els.deviceName.focus();
    const escape = new KeyboardEvent("keydown", { key: "Escape", bubbles: true, cancelable: true });
    els.deviceName.dispatchEvent(escape);
    expect(escape.defaultPrevented).toBe(true);
    expect(els.dialog.open).toBe(true);
    expect(document.activeElement).toBe(els.token);
  });

  it("says why a signed-out browser is asked to pair again", () => {
    const els = installDialogMarkup();
    const auth = initAuthDialog({ document, fetchImpl: vi.fn() });
    const reason = document.querySelector("#auth-reason");

    auth.show(SIGNED_OUT_TEXT);
    expect(reason.hidden).toBe(false);
    expect(reason.textContent).toBe(SIGNED_OUT_TEXT);
    expect(els.dialog.getAttribute("aria-describedby")).toContain("auth-reason");

    auth.show();
    expect(reason.hidden).toBe(true);
    expect(reason.textContent).toBe("");
  });

  it("keeps forward and reverse Tab focus inside the required dialog", () => {
    const els = installDialogMarkup();
    const auth = initAuthDialog({ document, fetchImpl: vi.fn() });
    auth.show();

    els.token.dispatchEvent(new KeyboardEvent("keydown", {
      key: "Tab",
      shiftKey: true,
      bubbles: true,
      cancelable: true,
    }));
    expect(document.activeElement).toBe(els.submitButton);

    els.submitButton.dispatchEvent(new KeyboardEvent("keydown", {
      key: "Tab",
      bubbles: true,
      cancelable: true,
    }));
    expect(document.activeElement).toBe(els.token);
  });

  it("announces repeated failures and restores input state and focus", async () => {
    const els = installDialogMarkup();
    const auth = initAuthDialog({
      document,
      fetchImpl: vi.fn().mockResolvedValue(
        response({ ok: false, status: 401 }),
      ),
    });
    els.token.value = "bad-one";
    await auth.submit();
    const message = "That pairing code is invalid or expired.";
    expect(els.error.textContent).toBe(message);
    expect(document.activeElement).toBe(els.token);
    // The first refusal comes from the focused field's description. A repeat
    // while focus stays there is announced through the shared status region.
    els.token.value = "bad-two";
    await auth.submit();
    await vi.waitFor(() => expect(els.status.textContent.trim()).toBe(message));
    expect(els.error.textContent).toBe(message);
    els.token.value = "bad-three";
    await auth.submit();
    await vi.waitFor(() => expect(els.status.textContent.trim()).toBe(message));
    expect(els.token.getAttribute("aria-invalid")).toBe("true");
    expect(els.token.getAttribute("aria-describedby")).toContain("auth-error");
    expect(els.form.hasAttribute("aria-busy")).toBe(false);
    expect(els.token.readOnly).toBe(false);
    expect(els.token.disabled).toBe(false);
    expect(els.submitButton.disabled).toBe(false);
    expect(document.activeElement).toBe(els.token);
    expect(document.body.textContent).not.toContain("bad-one");
    expect(document.body.textContent).not.toContain("bad-two");
  });

  it.each([
    [413, undefined, "That pairing request is too large."],
    [429, "17", "Too many pairing attempts. Wait about 17 seconds before trying again."],
    [500, undefined, "Pairing failed. Check the server and try again."],
  ])("uses safe message for HTTP %i without echoing server details",
    async (status, retryAfter, expected) => {
      const els = installDialogMarkup();
      const auth = initAuthDialog({
        document,
        fetchImpl: vi.fn().mockResolvedValue(
          response({ ok: false, status, retryAfter }),
        ),
      });
      els.token.value = "never-echo-this";

      await auth.submit();

      expect(els.error.textContent).toBe(expected);
      expect(els.error.textContent).not.toContain("never-echo-this");
    });

  it.each([
    ["Too many wrong pairing codes from this device. Try again in 42 seconds.",
      "Too many wrong pairing codes from this device. Try again in 42 seconds."],
    ["Pairing is paused after too many wrong codes. Try again in 60 seconds with a new code.",
      "Pairing is paused after too many wrong codes. Try again in 60 seconds with a new code."],
    ["x".repeat(201), "Too many pairing attempts. Wait about 17 seconds before trying again."],
    [42, "Too many pairing attempts. Wait about 17 seconds before trying again."],
  ])("uses the server's lockout detail for HTTP 429 when it is specific (%#)",
    async (detail, expected) => {
      const els = installDialogMarkup();
      const auth = initAuthDialog({
        document,
        fetchImpl: vi.fn().mockResolvedValue(
          response({ ok: false, status: 429, retryAfter: "17", json: { detail } }),
        ),
      });
      els.token.value = "12345678";

      await auth.submit();

      expect(els.error.textContent).toBe(expected);
      expect(document.activeElement).toBe(els.token);
    });

  it("falls back to Retry-After when a 429 body is not JSON", async () => {
    const els = installDialogMarkup();
    const failing = response({ ok: false, status: 429, retryAfter: "5" });
    failing.json = vi.fn().mockRejectedValue(new SyntaxError("not json"));
    const auth = initAuthDialog({ document, fetchImpl: vi.fn().mockResolvedValue(failing) });
    els.token.value = "12345678";

    await auth.submit();

    expect(els.error.textContent)
      .toBe("Too many pairing attempts. Wait about 5 seconds before trying again.");
  });

  it("reports network failure without leaking thrown details", async () => {
    const els = installDialogMarkup();
    const auth = initAuthDialog({
      document,
      fetchImpl: vi.fn().mockRejectedValue(
        new Error("secret-token appeared in upstream URL"),
      ),
    });
    els.token.value = "secret-token";

    await auth.submit();

    expect(els.error.textContent).toBe(
      "Pairing failed. Check the server and try again.",
    );
    expect(els.error.textContent).not.toContain("secret-token");
    expect(els.token.value).toBe("");
  });

  it("clears prior invalid state before a retry", async () => {
    const els = installDialogMarkup();
    let resolveRetry;
    const fetchImpl = vi.fn()
      .mockResolvedValueOnce(response({ ok: false, status: 401 }))
      .mockImplementationOnce(() => new Promise((resolve) => {
        resolveRetry = resolve;
      }));
    const auth = initAuthDialog({ document, fetchImpl });
    els.token.value = "bad";
    await auth.submit();

    els.token.value = "retry";
    const pending = auth.submit();

    expect(els.error.textContent).toBe("");
    expect(els.token.hasAttribute("aria-invalid")).toBe(false);
    resolveRetry(response({ ok: true, status: 200 }));
    await pending;
  });
});

describe("bootstrapAuthenticatedApp", () => {
  it("checks native pairing periodically only while visible and stops on session expiry", async () => {
    vi.useFakeTimers();
    const restoreVisibility = visibleDocument();
    try {
      const fetchImpl = vi.fn()
        .mockResolvedValueOnce(response({ ok: true, status: 200,
          json: { required: true, authenticated: true, pairing_refresh_seconds: 5 }, }))
        .mockResolvedValueOnce(response({ ok: true, status: 200,
          json: { required: true, authenticated: true, pairing_refresh_seconds: 5 }, }))
        .mockResolvedValueOnce(response({ ok: true, status: 200,
          json: { required: true, authenticated: true, pairing_refresh_seconds: 5 }, }))
        .mockResolvedValueOnce(response({ ok: false, status: 401, json: {} }));
      const auth = initAuthDialog({ document, fetchImpl: vi.fn() });
      const show = vi.spyOn(auth, "show");
      const onExpired = vi.fn();
      await bootstrapAuthenticatedApp({ fetchImpl, document,
        requestState: vi.fn().mockResolvedValue({}), auth, startAuthenticatedApp: vi.fn(), onPairingExpired: onExpired });
      await vi.advanceTimersByTimeAsync(5000);
      expect(fetchImpl).toHaveBeenCalledTimes(2);
      await vi.advanceTimersByTimeAsync(5000);
      expect(fetchImpl).toHaveBeenCalledTimes(3);
      await vi.advanceTimersByTimeAsync(5000);
      expect(show).toHaveBeenCalledWith(SIGNED_OUT_TEXT);
      expect(onExpired).toHaveBeenCalledOnce();
      await vi.advanceTimersByTimeAsync(10000);
      expect(fetchImpl).toHaveBeenCalledTimes(4);
    } finally {
      restoreVisibility();
      vi.useRealTimers();
    }
  });

  it.each([
    ["anonymous", { required: false, authenticated: true }],
    ["SSO", { required: true, authenticated: true, mode: "trusted_proxy" }],
  ])("stops native refresh on a switch to %s", async (_label, switchedState) => {
    vi.useFakeTimers();
    const restoreVisibility = visibleDocument();
    try {
      const fetchImpl = vi.fn()
        .mockResolvedValueOnce(response({ ok: true, status: 200,
          json: { required: true, authenticated: true, pairing_refresh_seconds: 5 }, }))
        .mockResolvedValueOnce(response({ ok: true, status: 200, json: switchedState }));
      const auth = { show: vi.fn() };
      const onExpired = vi.fn();
      await bootstrapAuthenticatedApp({ fetchImpl, document,
        requestState: vi.fn().mockResolvedValue({}), auth,
        startAuthenticatedApp: vi.fn(), onPairingExpired: onExpired });
      await vi.advanceTimersByTimeAsync(5000);
      if (switchedState.mode === "trusted_proxy") {
        expect(onExpired).toHaveBeenCalledOnce();
        expect(auth.show).toHaveBeenCalledWith();
      } else {
        expect(onExpired).not.toHaveBeenCalled();
        expect(auth.show).not.toHaveBeenCalled();
      }
      await vi.advanceTimersByTimeAsync(10000);
      expect(fetchImpl).toHaveBeenCalledTimes(2);
    } finally {
      restoreVisibility();
      vi.useRealTimers();
    }
  });

  it("reports a fresh SSO identity rejection without pairing or a reload loop", async () => {
    const auth = { show: vi.fn() };
    const onError = vi.fn();
    const requestState = vi.fn();
    const startAuthenticatedApp = vi.fn();
    const started = await bootstrapAuthenticatedApp({
      fetchImpl: vi.fn().mockResolvedValue(response({
        ok: false, status: 401,
        json: { required: true, authenticated: false, pairing: false, mode: "trusted_proxy" },
      })),
      auth, onError, requestState, startAuthenticatedApp,
    });
    expect(started).toBe(false);
    expect(auth.show).not.toHaveBeenCalled();
    expect(requestState).not.toHaveBeenCalled();
    expect(startAuthenticatedApp).not.toHaveBeenCalled();
    expect(onError).toHaveBeenCalledOnce();
    expect(onError.mock.calls[0][0].message).toMatch(/SSO.*identity/i);
  });

  it("uses requestState for protected bootstrap and treats auth expiry as recoverable", async () => {
    const fetchImpl = vi.fn().mockResolvedValue(response({
      ok: true,
      status: 200,
      json: { required: true, authenticated: true },
    }));
    const requestState = vi.fn().mockRejectedValue(
      new AuthenticationRequiredError(),
    );
    const onError = vi.fn();

    await expect(bootstrapAuthenticatedApp({
      fetchImpl,
      requestState,
      auth: { show: vi.fn() },
      startAuthenticatedApp: vi.fn(),
      onError,
    })).resolves.toBe(false);
    expect(fetchImpl).toHaveBeenCalledOnce();
    expect(requestState).toHaveBeenCalledWith("/api/status");
    expect(onError).not.toHaveBeenCalled();
  });

  it("starts no protected work while authentication is required", async () => {
    const fetchImpl = vi.fn().mockResolvedValue(response({
      ok: true,
      status: 200,
      json: { required: true, authenticated: false },
    }));
    const auth = { show: vi.fn() };
    const startAuthenticatedApp = vi.fn();

    const started = await bootstrapAuthenticatedApp({
      fetchImpl,
      auth,
      startAuthenticatedApp,
    });

    expect(started).toBe(false);
    expect(fetchImpl).toHaveBeenCalledTimes(1);
    expect(fetchImpl).toHaveBeenCalledWith("/api/auth/status", { redirect: "manual" });
    expect(auth.show).toHaveBeenCalledOnce();
    expect(startAuthenticatedApp).not.toHaveBeenCalled();
  });

  it("fetches initial state then starts authenticated work", async () => {
    const initialState = { paused: false };
    const fetchImpl = vi.fn().mockResolvedValue(response({
      ok: true,
      status: 200,
      json: { required: true, authenticated: true },
    }));
    const requestState = vi.fn().mockResolvedValue(initialState);
    const startAuthenticatedApp = vi.fn();
    const args = {
      fetchImpl,
      requestState,
      auth: { show: vi.fn() },
      startAuthenticatedApp,
    };

    expect(await bootstrapAuthenticatedApp(args)).toBe(true);
    expect(fetchImpl).toHaveBeenCalledOnce();
    expect(fetchImpl).toHaveBeenCalledWith("/api/auth/status", { redirect: "manual" });
    expect(requestState).toHaveBeenCalledOnce();
    expect(requestState).toHaveBeenCalledWith("/api/status");
    expect(startAuthenticatedApp).toHaveBeenCalledOnce();
    expect(startAuthenticatedApp).toHaveBeenCalledWith(initialState);
  });

  it.each([
    null,
    [],
    {},
    { required: "yes", authenticated: false },
    { required: true, authenticated: "no" },
  ])("rejects malformed authentication state %# without protected startup",
    async (authState) => {
      const fetchImpl = vi.fn().mockResolvedValue(response({
        ok: true,
        status: 200,
        json: authState,
      }));
      const onError = vi.fn();
      const startAuthenticatedApp = vi.fn();

      const started = await bootstrapAuthenticatedApp({
        fetchImpl,
        auth: { show: vi.fn() },
        startAuthenticatedApp,
        onError,
      });

      expect(started).toBe(false);
      expect(fetchImpl).toHaveBeenCalledTimes(1);
      expect(startAuthenticatedApp).not.toHaveBeenCalled();
      expect(onError).toHaveBeenCalledOnce();
    });

  it("suppresses startup when the shared protected request reports auth expiry", async () => {
    const fetchImpl = vi.fn().mockResolvedValue(response({
      ok: true,
      status: 200,
      json: { required: true, authenticated: true },
    }));
    const requestState = vi.fn().mockRejectedValue(new AuthenticationRequiredError());
    const auth = { show: vi.fn() };
    const startAuthenticatedApp = vi.fn();

    const started = await bootstrapAuthenticatedApp({
      fetchImpl,
      requestState,
      auth,
      startAuthenticatedApp,
    });

    expect(started).toBe(false);
    expect(startAuthenticatedApp).not.toHaveBeenCalled();
  });

  it("allows an explicit retry after a transient bootstrap failure", async () => {
    const initialState = { paused: false };
    const fetchImpl = vi.fn()
      .mockRejectedValueOnce(new Error("temporary network failure"))
      .mockResolvedValueOnce(response({
        ok: true,
        status: 200,
        json: { required: true, authenticated: true },
      }))
      ;
    const requestState = vi.fn().mockResolvedValue(initialState);
    const startAuthenticatedApp = vi.fn();
    const onError = vi.fn();
    const args = {
      fetchImpl,
      requestState,
      auth: { show: vi.fn() },
      startAuthenticatedApp,
      onError,
    };

    expect(await bootstrapAuthenticatedApp(args)).toBe(false);
    expect(await bootstrapAuthenticatedApp(args)).toBe(true);

    expect(onError).toHaveBeenCalledOnce();
    expect(fetchImpl.mock.calls.map((call) => call[0])).toEqual([
      "/api/auth/status",
      "/api/auth/status",
    ]);
    expect(requestState).toHaveBeenCalledWith("/api/status");
    expect(startAuthenticatedApp).toHaveBeenCalledOnce();
    expect(startAuthenticatedApp).toHaveBeenCalledWith(initialState);
  });
});

describe("handleWebSocketAuthenticationClose", () => {
  it("reopens pairing and signals reconnect suppression only for code 4401", () => {
    const auth = { show: vi.fn() };
    const onExpired = vi.fn();

    expect(handleWebSocketAuthenticationClose(
      { code: 4401 }, { auth, onExpired },
    )).toBe(true);
    expect(auth.show).toHaveBeenCalledExactlyOnceWith(SIGNED_OUT_TEXT);
    expect(onExpired).toHaveBeenCalledOnce();

    expect(handleWebSocketAuthenticationClose(
      { code: 1006 }, { auth, onExpired },
    )).toBe(false);
    expect(auth.show).toHaveBeenCalledOnce();
    expect(onExpired).toHaveBeenCalledOnce();
  });

  it("rechecks authentication after browser close code 1006", async () => {
    const authModule = await import(
      "../../src/autodj/static/modules/auth.js"
    );
    const fetchImpl = vi.fn().mockResolvedValue(response({
      ok: true,
      status: 200,
      json: { required: true, authenticated: false },
    }));
    const auth = { show: vi.fn() };
    const onExpired = vi.fn();
    const reconnect = vi.fn();

    const didReconnect = await authModule.reconnectWebSocketAfterClose({
      event: { code: 1006, wasClean: false },
      fetchImpl,
      auth,
      onExpired,
      reconnect,
    });

    expect(didReconnect).toBe(false);
    expect(fetchImpl).toHaveBeenCalledOnce();
    expect(fetchImpl).toHaveBeenCalledWith("/api/auth/status", { redirect: "manual" });
    expect(onExpired).toHaveBeenCalledOnce();
    expect(auth.show).toHaveBeenCalledOnce();
    expect(reconnect).not.toHaveBeenCalled();
  });

  it.each([
    ["authenticated", response({
      ok: true,
      status: 200,
      json: { required: true, authenticated: true },
    })],
    ["auth status unavailable", new Error("server restarting")],
  ])("preserves transient reconnect when %s after code 1006",
    async (_caseName, authResult) => {
      const authModule = await import(
        "../../src/autodj/static/modules/auth.js"
      );
      const fetchImpl = authResult instanceof Error
        ? vi.fn().mockRejectedValue(authResult)
        : vi.fn().mockResolvedValue(authResult);
      const auth = { show: vi.fn() };
      const onExpired = vi.fn();
      const reconnect = vi.fn();

      const didReconnect = await authModule.reconnectWebSocketAfterClose({
        event: { code: 1006, wasClean: false },
        fetchImpl,
        auth,
        onExpired,
        reconnect,
      });

      expect(didReconnect).toBe(true);
      expect(fetchImpl).toHaveBeenCalledWith("/api/auth/status", { redirect: "manual" });
      expect(onExpired).not.toHaveBeenCalled();
      expect(auth.show).not.toHaveBeenCalled();
      expect(reconnect).toHaveBeenCalledOnce();
    });
});

describe("protected global callbacks", () => {
  it("ignores global hotkeys while authenticated interaction is disabled", async () => {
    document.body.innerHTML = `
      <section id="panel-now"></section>
      <div id="sr-status"></div>
    `;
    const click = vi.fn();
    const { installHotkeys } = await import(
      "../../src/autodj/static/modules/hotkeys.js"
    );
    installHotkeys({
      togglePlay: click,
      isEnabled: () => false,
    });

    window.dispatchEvent(new window.KeyboardEvent("keydown", {
      key: "k",
      bubbles: true,
      cancelable: true,
    }));
    window.dispatchEvent(new window.KeyboardEvent("keyup", {
      key: "k",
      bubbles: true,
    }));

    expect(click).not.toHaveBeenCalled();
  });

  it("ignores all Media Session actions while authentication is disabled", async () => {
    const handlers = {};
    Object.defineProperty(navigator, "mediaSession", {
      configurable: true,
      value: {
        setActionHandler: vi.fn((name, handler) => {
          handlers[name] = handler;
        }),
      },
    });
    const fetchImpl = vi.fn();
    vi.stubGlobal("fetch", fetchImpl);
    const onPlay = vi.fn();
    const onPauseOrSkipNext = vi.fn();
    const { installMediaActionHandlers } = await import(
      "../../src/autodj/static/modules/media-session.js"
    );
    installMediaActionHandlers({
      isEnabled: () => false,
      onPlay,
      onPauseOrSkipNext,
      onRequestError: vi.fn(),
    });

    handlers.play();
    handlers.pause();
    handlers.nexttrack();

    expect(onPlay).not.toHaveBeenCalled();
    expect(onPauseOrSkipNext).not.toHaveBeenCalled();
    expect(fetchImpl).not.toHaveBeenCalled();
    vi.unstubAllGlobals();
  });
});

describe("app startup integration", () => {
  it("loads app.js without protected installers, fetches, or WebSocket pre-auth", async () => {
    vi.resetModules();
    const html = readFileSync(
      join(process.cwd(), "src/autodj/static/index.html"), "utf8",
    );
    const template = document.createElement("template");
    template.innerHTML = html;
    template.content.querySelectorAll('script, link[rel="stylesheet"]')
      .forEach((element) => element.remove());
    document.body.replaceChildren(template.content.cloneNode(true));
    const dialog = document.querySelector("#auth-dialog");
    dialog.show = vi.fn(() => dialog.setAttribute("open", ""));

    const installLibraryJobs = vi.fn();
    const installLiners = vi.fn();
    const installHotkeys = vi.fn();
    const installMediaActionHandlers = vi.fn();
    vi.doMock("../../src/autodj/static/modules/library-jobs.js", () => ({
      applyLibraryJobState: vi.fn(),
      installLibraryJobs,
    }));
    vi.doMock("../../src/autodj/static/modules/liners.js", () => ({
      bumpLinerTrackCount: vi.fn(),
      installLiners,
    }));
    vi.doMock("../../src/autodj/static/modules/hotkeys.js", () => ({
      bracketSeekEnabled: vi.fn(() => false),
      installHotkeys,
      toggleShortcutsModal: vi.fn(),
      updateShortcutHints: vi.fn(),
    }));
    vi.doMock("../../src/autodj/static/modules/media-session.js", () => ({
      installMediaActionHandlers,
      updateMediaSession: vi.fn(),
    }));
    vi.doMock("../../src/autodj/static/modules/audio-engine.js", () => ({
      _beatmatchOnSkip: false,
      _ctx: null,
      _crossfadeSecondsCache: 0,
      _inBpmCache: 0,
      _lastBrowserPlayback: null,
      _master: {},
      _nextTrackPathCache: null,
      _outBpmCache: 0,
      activeIdx: 0,
      applyBrowserPlaybackState: vi.fn(),
      applyEqState: vi.fn(),
      applyTransitionFx: vi.fn(),
      crossfading: false,
      deckActive: vi.fn(),
      decks: [],
      deckStandby: vi.fn(),
      ensureAudioGraph: vi.fn(),
      eqValueLabel: vi.fn(),
      loadCoverArt: vi.fn(),
      playbackEnabled: false,
      playOnDeck: vi.fn(),
      postEq: vi.fn(),
      resetTrackCaches: vi.fn(),
      resetTransitionCaches: vi.fn(),
      setApplyState: vi.fn(),
      setLastBrowserPlayback: vi.fn(),
      setSrcOnDeck: vi.fn(),
      setMuted: vi.fn(),
      setVolume: vi.fn(),
      startCrossfade: vi.fn(),
      stopAllDecks: vi.fn(),
      duckMusic: vi.fn(),
      isStaleAdvanceState: vi.fn(() => false),
      setLinkUp: vi.fn(),
      unlockAndPlay: vi.fn(),
    }));

    const fetchImpl = vi.fn((url) => {
      if (url === "/api/auth/status") {
        return Promise.resolve(response({
          ok: true,
          status: 200,
          json: { required: true, authenticated: false },
        }));
      }
      if (url === "/api/version") {
        return Promise.resolve(response({
          ok: true,
          status: 200,
          json: { version: "test", commit: "test", built_at: "test" },
        }));
      }
      throw new Error(`Protected fetch started before authentication: ${url}`);
    });
    const WebSocketImpl = vi.fn();
    vi.stubGlobal("fetch", fetchImpl);
    vi.stubGlobal("WebSocket", WebSocketImpl);

    await import("../../src/autodj/static/app.js");
    await vi.waitFor(() => expect(dialog.show).toHaveBeenCalledOnce());
    await vi.waitFor(() => expect(installHotkeys).toHaveBeenCalledOnce());

    expect(fetchImpl.mock.calls.map((call) => call[0])).toEqual([
      "/api/auth/status",
      "/api/version",
    ]);
    expect(WebSocketImpl).not.toHaveBeenCalled();
    expect(installLibraryJobs).not.toHaveBeenCalled();
    expect(installLiners).not.toHaveBeenCalled();
    expect(installHotkeys.mock.calls[0][0].isEnabled).toEqual(expect.any(Function));
    expect(installHotkeys.mock.calls[0][0].isEnabled()).toBe(false);
    expect(installMediaActionHandlers.mock.calls[0][0].isEnabled)
      .toEqual(expect.any(Function));
    expect(installMediaActionHandlers.mock.calls[0][0].isEnabled()).toBe(false);

    vi.unstubAllGlobals();
    vi.doUnmock("../../src/autodj/static/modules/library-jobs.js");
    vi.doUnmock("../../src/autodj/static/modules/liners.js");
    vi.doUnmock("../../src/autodj/static/modules/hotkeys.js");
    vi.doUnmock("../../src/autodj/static/modules/media-session.js");
    vi.doUnmock("../../src/autodj/static/modules/audio-engine.js");
  });

  it("stops active liners and does not start pending audio after auth expires", async () => {
    vi.resetModules();
    const html = readFileSync(
      join(process.cwd(), "src/autodj/static/index.html"), "utf8",
    );
    const template = document.createElement("template");
    template.innerHTML = html;
    template.content.querySelectorAll('script, link[rel="stylesheet"]')
      .forEach((element) => element.remove());
    document.body.replaceChildren(template.content.cloneNode(true));
    const dialog = document.querySelector("#auth-dialog");
    dialog.show = vi.fn(() => dialog.setAttribute("open", ""));

    let linerDeps;
    const installLiners = vi.fn((_els, deps) => {
      linerDeps = deps;
    });
    vi.doMock("../../src/autodj/static/modules/library-jobs.js", () => ({
      applyLibraryJobState: vi.fn(),
      installLibraryJobs: vi.fn(),
    }));
    vi.doMock("../../src/autodj/static/modules/liners.js", () => ({
      bumpLinerTrackCount: vi.fn(),
      installLiners,
    }));
    vi.doMock("../../src/autodj/static/modules/hotkeys.js", () => ({
      bracketSeekEnabled: vi.fn(() => false),
      installHotkeys: vi.fn(),
      toggleShortcutsModal: vi.fn(),
      updateShortcutHints: vi.fn(),
    }));
    vi.doMock("../../src/autodj/static/modules/media-session.js", () => ({
      installMediaActionHandlers: vi.fn(),
      updateMediaSession: vi.fn(),
    }));

    let resolveDecode;
    const source = {
      addEventListener: vi.fn(),
      buffer: null,
      connect: vi.fn(),
      start: vi.fn(),
      stop: vi.fn(),
    };
    const audioContext = {
      createBufferSource: vi.fn(() => source),
      createGain: vi.fn(() => ({
        gain: { value: 1 },
        connect: vi.fn(),
      })),
      currentTime: 4,
      decodeAudioData: vi.fn()
        .mockResolvedValueOnce({ duration: 2 })
        .mockImplementationOnce(() => new Promise((resolve) => {
          resolveDecode = resolve;
        })),
      destination: {},
    };
    const deckGain = {
      gain: {
        cancelScheduledValues: vi.fn(),
        linearRampToValueAtTime: vi.fn(),
        setValueAtTime: vi.fn(),
        value: 1,
      },
    };
    vi.doMock("../../src/autodj/static/modules/audio-engine.js", () => ({
      _beatmatchOnSkip: false,
      _ctx: audioContext,
      _crossfadeSecondsCache: 0,
      _inBpmCache: 0,
      _lastBrowserPlayback: true,
      _master: {},
      _nextTrackPathCache: null,
      _outBpmCache: 0,
      activeIdx: 0,
      applyBrowserPlaybackState: vi.fn(),
      applyEqState: vi.fn(),
      applyTransitionFx: vi.fn(),
      crossfading: false,
      deckActive: vi.fn(),
      decks: [{ gain: deckGain }],
      deckStandby: vi.fn(),
      ensureAudioGraph: vi.fn(),
      eqValueLabel: vi.fn(),
      loadCoverArt: vi.fn(),
      playbackEnabled: false,
      playOnDeck: vi.fn(),
      postEq: vi.fn(),
      resetTrackCaches: vi.fn(),
      resetTransitionCaches: vi.fn(),
      setApplyState: vi.fn(),
      setLastBrowserPlayback: vi.fn(),
      setSrcOnDeck: vi.fn(),
      setMuted: vi.fn(),
      setVolume: vi.fn(),
      startCrossfade: vi.fn(),
      stopAllDecks: vi.fn(),
      duckMusic: vi.fn(),
      isStaleAdvanceState: vi.fn(() => false),
      setLinkUp: vi.fn(),
      unlockAndPlay: vi.fn(),
    }));

    const initialState = {
      browser_playback: false,
      current_track: null,
      discovery_available: false,
      duration: 0,
      elapsed: 0,
      eq: {},
      is_muted: false,
      is_paused: false,
      next_track: null,
      queue: [],
      settings: null,
      volume: 1,
    };
    const fetchImpl = vi.fn((url) => {
      if (url === "/api/auth/status") {
        return Promise.resolve(response({
          ok: true,
          status: 200,
          json: { required: true, authenticated: true },
        }));
      }
      if (url === "/api/status") {
        return Promise.resolve(response({ ok: true, status: 200, json: initialState }));
      }
      if (url === "/api/libraries") {
        return Promise.resolve(response({
          ok: true,
          status: 200,
          json: { libraries: [{ id: "main", name: "Main" }] },
        }));
      }
      if (url === "/api/version") {
        return Promise.resolve(response({ ok: false, status: 503 }));
      }
      throw new Error(`Unexpected fetch: ${url}`);
    });
    const webSocket = { close: vi.fn(), send: vi.fn() };
    const WebSocketImpl = vi.fn(function WebSocketMock() {
      return webSocket;
    });
    WebSocketImpl.OPEN = 1;
    vi.stubGlobal("fetch", fetchImpl);
    vi.stubGlobal("WebSocket", WebSocketImpl);

    await import("../../src/autodj/static/app.js");
    await vi.waitFor(() => expect(installLiners).toHaveBeenCalledOnce());
    expect(await linerDeps.playLiner(new ArrayBuffer(1), -12)).toBe(true);
    expect(source.start).toHaveBeenCalledOnce();
    const pendingPlayback = linerDeps.playLiner(new ArrayBuffer(1), -12);
    expect(audioContext.decodeAudioData).toHaveBeenCalledTimes(2);
    webSocket.onclose({ code: 4401 });
    resolveDecode({ duration: 2 });

    expect(await pendingPlayback).toBe(false);
    expect(audioContext.createBufferSource).toHaveBeenCalledOnce();
    expect(source.start).toHaveBeenCalledOnce();
    expect(source.stop).toHaveBeenCalledOnce();

    vi.unstubAllGlobals();
    vi.doUnmock("../../src/autodj/static/modules/library-jobs.js");
    vi.doUnmock("../../src/autodj/static/modules/liners.js");
    vi.doUnmock("../../src/autodj/static/modules/hotkeys.js");
    vi.doUnmock("../../src/autodj/static/modules/media-session.js");
    vi.doUnmock("../../src/autodj/static/modules/audio-engine.js");
  });
});

describe("pairing dialog markup", () => {
  it("names and describes the dialog once, not the form or the field", () => {
    const html = readFileSync(
      join(process.cwd(), "src/autodj/static/index.html"), "utf8",
    );
    const template = document.createElement("template");
    template.innerHTML = html;
    const parsed = template.content;
    const dialog = parsed.querySelector("#auth-dialog");
    const form = parsed.querySelector("#auth-form");
    const input = parsed.querySelector("#auth-token");
    const label = parsed.querySelector('label[for="auth-token"]');
    const error = parsed.querySelector("#auth-error");

    expect(dialog?.tagName).toBe("DIALOG");
    expect(parsed.querySelector(`#${dialog?.getAttribute("aria-labelledby")}`)
      ?.textContent.trim()).toBe("Pair this browser");
    expect(dialog?.getAttribute("aria-describedby")).toBe("auth-reason auth-help");
    // The description once: on the field or form too, it was read again.
    for (const element of [form, input]) {
      expect(element?.hasAttribute("aria-describedby"), element?.id).toBe(false);
      expect(element?.hasAttribute("aria-labelledby"), element?.id).toBe(false);
    }
    expect(parsed.querySelector("#auth-help")?.textContent.trim()).toBe(
      "Enter the 8-digit code. This browser remembers its pairing in a cookie.",
    );
    for (const button of [form.querySelector('button[type="submit"]'), parsed.getElementById("pair-toggle")]) {
      const help = parsed.getElementById(button.getAttribute("aria-describedby"));
      expect(button.nextElementSibling).toBe(help);
      expect(help.querySelector("code").textContent).toBe("autodj devices pairing-code");
    }
    expect(label?.textContent.trim()).toBe("Pairing code");
    expect(input?.type).toBe("text");
    expect(input?.required).toBe(false);
    expect(input?.getAttribute("aria-required")).toBe("true");
    expect(form?.noValidate).toBe(true);
    expect(input?.autocomplete).toBe("one-time-code");
    expect(input?.inputMode).toBe("numeric");
    expect(input?.maxLength).toBe(8);
    // Described once, by the dialog: on the field too it was read twice.
    expect(input?.hasAttribute("aria-describedby")).toBe(false);
    expect(error?.classList.contains("field-error")).toBe(true);
    expect(error?.hasAttribute("role")).toBe(false);
    expect(error?.hidden).toBe(true);
    expect(parsed.querySelector("#auth-status")?.getAttribute("role"))
      .toBe("status");
    expect(parsed.querySelector("#auth-form")?.contains(
      parsed.querySelector("#auth-status"),
    )).toBe(false);
  });
});

describe("reconnect probe that cannot reach AutoDJ", () => {
  it.each([
    ["a redirect to a sign-in page", () => Promise.resolve({ type: "opaqueredirect", status: 0, ok: false }), true],
    ["a network failure", () => Promise.reject(new TypeError("Failed to fetch")), false],
  ])("reports %s and keeps retrying", async (_caseName, result, signInRedirect) => {
    const authModule = await import("../../src/autodj/static/modules/auth.js");
    const fetchImpl = vi.fn(result);
    const auth = { show: vi.fn() };
    const onExpired = vi.fn();
    const onUnreachable = vi.fn();
    const reconnect = vi.fn();

    const didReconnect = await authModule.reconnectWebSocketAfterClose({
      event: { code: 1006, wasClean: false },
      fetchImpl,
      auth,
      onExpired,
      onUnreachable,
      reconnect,
    });

    expect(didReconnect).toBe(true);
    expect(onUnreachable).toHaveBeenCalledExactlyOnceWith({ signInRedirect });
    expect(onExpired).not.toHaveBeenCalled();
    expect(auth.show).not.toHaveBeenCalled();
    expect(reconnect).toHaveBeenCalledOnce();
  });

  it("reports nothing when AutoDJ answers", async () => {
    const authModule = await import("../../src/autodj/static/modules/auth.js");
    const onUnreachable = vi.fn();
    await authModule.reconnectWebSocketAfterClose({
      event: { code: 1006, wasClean: false },
      fetchImpl: vi.fn().mockResolvedValue(response({
        ok: true, status: 200, json: { required: true, authenticated: true },
      })),
      auth: { show: vi.fn() },
      onUnreachable,
      reconnect: vi.fn(),
    });
    expect(onUnreachable).not.toHaveBeenCalled();
  });
});


describe("SSO authentication state", () => {
  it("remembers the explicit mode and returns to sign-in instead of pairing on expiry", async () => {
    const authModule = await import("../../src/autodj/static/modules/auth.js");
    const state = {
      required: true, authenticated: true, pairing: false, mode: "trusted_proxy",
      user: { id: "owner", name: "Alice" }, logout_url: null,
    };
    await authModule.bootstrapAuthenticatedApp({
      fetchImpl: vi.fn().mockResolvedValue(response({ ok: true, status: 200, json: state })),
      requestState: vi.fn().mockResolvedValue({}),
      auth: { show: vi.fn() }, startAuthenticatedApp: vi.fn(),
    });
    expect(authModule.authenticationState()).toEqual(state);
    const els = installDialogMarkup();
    const onSignIn = vi.fn();
    const auth = authModule.initAuthDialog({ document, onSignIn });
    auth.show("Session expired");
    auth.show("Session expired again");
    expect(onSignIn).toHaveBeenCalledOnce();
    expect(els.dialog.show).not.toHaveBeenCalled();
  });

  it("returns an authenticated SSO browser to sign-in once after a redirect", async () => {
    vi.resetModules();
    const authModule = await import("../../src/autodj/static/modules/auth.js");
    await authModule.bootstrapAuthenticatedApp({
      fetchImpl: vi.fn().mockResolvedValue(response({ ok: true, status: 200, json: {
        required: true, authenticated: true, mode: "trusted_proxy", pairing: false,
      } })),
      requestState: vi.fn().mockResolvedValue({}),
      auth: { show: vi.fn() }, startAuthenticatedApp: vi.fn(),
    });
    const els = installDialogMarkup();
    const onSignIn = vi.fn();
    const auth = authModule.initAuthDialog({ document, onSignIn });
    const fetchImpl = vi.fn().mockResolvedValue({ type: "opaqueredirect", status: 0, ok: false });
    const onError = vi.fn();
    const startAuthenticatedApp = vi.fn();
    for (let attempt = 0; attempt < 2; attempt += 1) {
      expect(await authModule.bootstrapAuthenticatedApp({
        fetchImpl, auth, onError, startAuthenticatedApp,
      })).toBe(false);
    }
    expect(fetchImpl).toHaveBeenCalledWith("/api/auth/status", { redirect: "manual" });
    expect(onSignIn).toHaveBeenCalledOnce();
    expect(onError).not.toHaveBeenCalled();
    expect(startAuthenticatedApp).not.toHaveBeenCalled();
    expect(els.dialog.show).not.toHaveBeenCalled();
    const reconnect = vi.fn();
    const onUnreachable = vi.fn();
    expect(await authModule.reconnectWebSocketAfterClose({
      event: { code: 1006 }, auth, fetchImpl, reconnect, onUnreachable,
    })).toBe(false);
    expect(onSignIn).toHaveBeenCalledOnce();
    expect(reconnect).not.toHaveBeenCalled();
    expect(onUnreachable).not.toHaveBeenCalled();
  });

  it.each(["network failure", "unreadable response"])("retries SSO WebSockets after %s and recovers without reloading", async (failure) => {
    vi.resetModules();
    const authModule = await import("../../src/autodj/static/modules/auth.js");
    const state = { required: true, authenticated: true, mode: "trusted_proxy", pairing: false };
    await authModule.bootstrapAuthenticatedApp({
      fetchImpl: vi.fn().mockResolvedValue(response({ ok: true, status: 200, json: state })),
      requestState: vi.fn().mockResolvedValue({}),
      auth: { show: vi.fn() }, startAuthenticatedApp: vi.fn(),
    });
    installDialogMarkup();
    const onSignIn = vi.fn();
    const auth = authModule.initAuthDialog({ document, onSignIn });
    const onExpired = vi.fn();
    const onUnreachable = vi.fn();
    const reconnect = vi.fn();
    const fetchImpl = vi.fn();
    if (failure === "network failure") fetchImpl.mockRejectedValueOnce(new TypeError("Failed to fetch"));
    else fetchImpl.mockResolvedValueOnce(response({ ok: true, status: 200, json: {} }));
    fetchImpl.mockResolvedValue(response({ ok: true, status: 200, json: state }));
    for (let attempt = 0; attempt < 2; attempt += 1) {
      expect(await authModule.reconnectWebSocketAfterClose({
        event: { code: 1006 }, auth, fetchImpl, onExpired, onUnreachable, reconnect,
      })).toBe(true);
    }
    expect(reconnect).toHaveBeenCalledTimes(2);
    expect(onUnreachable).toHaveBeenCalledExactlyOnceWith({ signInRedirect: false });
    expect(onExpired).not.toHaveBeenCalled();
    expect(onSignIn).not.toHaveBeenCalled();
    const onError = vi.fn();
    expect(await authModule.bootstrapAuthenticatedApp({
      fetchImpl: vi.fn().mockRejectedValue(new TypeError("Failed to fetch")),
      auth, startAuthenticatedApp: vi.fn(), onError,
    })).toBe(false);
    expect(onError).toHaveBeenCalledOnce();
    expect(onSignIn).not.toHaveBeenCalled();
  });
});
