"use strict";

(() => {
  const { clientId, searchPath, loginPath } = document.currentScript.dataset;
  if (!clientId || !window.crypto?.subtle) return;

  // Use the same-origin Keycloak endpoint and the redirect URI registered for
  // the homepage's silent check. Fetch follows it without leaving Search.
  const oidc = "/keycloak/realms/bluecore/protocol/openid-connect";
  const redirect = new URL("/sinopia/", window.location.origin);
  const loginCallback = new URL(loginPath, window.location.origin);
  const searchUrl = new URL(searchPath, window.location.origin);
  const apiPrefix = searchPath.slice(0, -"/search".length);
  const recordPath = /^\/(?:works|instances|hubs)\/[\da-f]{8}(?:-[\da-f]{4}){3}-[\da-f]{12}(?:\.html)?$/i;
  const loginStorageKey = "bluecore.searchLogin";
  const fetchOptions = { credentials: "same-origin", cache: "no-store" };
  let idToken = null;
  let check = null;

  function randomString() {
    return Array.from(crypto.getRandomValues(new Uint8Array(32)),
      (byte) => byte.toString(16).padStart(2, "0")
    ).join("");
  }

  async function authorizationUrl(redirectUri, { verifier, state }, silent = false) {
    const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier));
    const challenge = btoa(String.fromCharCode(...new Uint8Array(digest)))
      .replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
    const auth = new URLSearchParams({
      client_id: clientId,
      redirect_uri: redirectUri,
      response_type: "code",
      scope: "openid",
      state,
      code_challenge: challenge,
      code_challenge_method: "S256",
    });
    if (silent) auth.set("prompt", "none");
    return `${oidc}/auth?${auth}`;
  }

  async function sessionToken(signal) {
    const verifier = randomString();
    const state = randomString();
    const url = await authorizationUrl(redirect.href, { verifier, state }, true);
    const response = await fetch(url, { ...fetchOptions, signal });
    const callback = new URL(response.url);
    if (callback.origin !== redirect.origin || callback.pathname !== redirect.pathname ||
        callback.searchParams.get("state") !== state) {
      throw new Error("Unexpected Keycloak session response");
    }
    if (callback.searchParams.get("error") === "login_required") return null;
    const code = callback.searchParams.get("code");
    if (!code || callback.searchParams.has("error")) {
      throw new Error("Keycloak could not check the session");
    }

    return exchangeCode(code, verifier, redirect.href, signal);
  }

  async function exchangeCode(code, verifier, redirectUri, signal) {
    const tokenResponse = await fetch(`${oidc}/token`, {
      ...fetchOptions,
      signal,
      method: "POST",
      body: new URLSearchParams({
        client_id: clientId,
        redirect_uri: redirectUri,
        grant_type: "authorization_code",
        code,
        code_verifier: verifier,
      }),
    });
    if (!tokenResponse.ok) throw new Error("Keycloak rejected the session code");
    const { id_token: token } = await tokenResponse.json();
    if (typeof token !== "string" || !token) throw new Error("Keycloak returned no ID token");
    return token;
  }

  function searchReturnUrl(value) {
    if (!value) return searchUrl.href;
    try {
      const url = new URL(value, window.location.origin);
      // Records are served at both their canonical paths and under the API prefix.
      const path = url.pathname.startsWith(`${apiPrefix}/`)
        ? url.pathname.slice(apiPrefix.length)
        : url.pathname;
      if (url.origin === searchUrl.origin &&
          (url.pathname === searchUrl.pathname || recordPath.test(path))) {
        return url.href;
      }
    } catch {
      // A malformed return URL falls back to Search.
    }
    return searchUrl.href;
  }

  async function handleLogin() {
    const params = new URLSearchParams(window.location.search);
    const status = document.getElementById("search-login-status");
    const back = document.getElementById("search-login-return");
    history.replaceState(null, "", loginPath);
    try {
      if (params.has("login")) {
        back.href = searchReturnUrl(params.get("return"));
        const transaction = {
          verifier: randomString(), state: randomString(), returnTo: back.href,
        };
        const url = await authorizationUrl(loginCallback.href, transaction);
        sessionStorage.setItem(loginStorageKey, JSON.stringify(transaction));
        window.location.replace(url);
        return;
      }

      const transaction = JSON.parse(sessionStorage.getItem(loginStorageKey));
      if (!transaction || transaction.state !== params.get("state")) {
        status.textContent = "This sign-in request has expired.";
        return;
      }

      sessionStorage.removeItem(loginStorageKey);
      back.href = searchReturnUrl(transaction.returnTo);
      const code = params.get("code");
      if (!code || params.has("error")) throw new Error("Keycloak could not complete sign-in");
      await exchangeCode(code, transaction.verifier, loginCallback.href, AbortSignal.timeout(8000));
      window.location.replace(back.href);
    } catch {
      status.textContent = "Couldn’t sign in. Return to Search and try again.";
    }
  }

  if (window.location.pathname === loginPath) {
    handleLogin();
    return;
  }

  const header = document.querySelector("bluecore-header");

  async function refreshSession() {
    check?.abort();
    const controller = new AbortController();
    check = controller;
    const timeout = window.setTimeout(() => controller.abort(), 4000);
    try {
      const token = await sessionToken(controller.signal);
      if (!controller.signal.aborted) {
        idToken = token;
        header.toggleAttribute("logout", Boolean(token));
        if (token) {
          header.removeAttribute("login-href");
        } else {
          const params = new URLSearchParams({ login: "", return: window.location.href });
          header.setAttribute("login-href", `${loginPath}?${params}`);
        }
      }
    } catch {
      // An unavailable session check leaves Search usable as a public page.
    } finally {
      window.clearTimeout(timeout);
    }
  }

  header.addEventListener("bluecore-logout", async () => {
    if (!idToken) return;
    if (header.dataset.logoutUrl) {
      window.location.assign(header.dataset.logoutUrl);
      return;
    }

    const params = new URLSearchParams({ client_id: clientId, id_token_hint: idToken });
    const url = `${oidc}/logout?${params}`;
    idToken = null;
    header.removeAttribute("logout");
    const controller = new AbortController();
    check = controller;
    const timeout = window.setTimeout(() => controller.abort(), 4000);
    try {
      const response = await fetch(url, { ...fetchOptions, signal: controller.signal });
      if (response.ok && (await sessionToken(controller.signal)) === null) {
        if (check === controller) window.location.reload();
        return;
      }
    } catch {
      // Open Keycloak directly if it needs to finish logout interactively.
    } finally {
      window.clearTimeout(timeout);
    }
    if (check === controller) window.location.assign(url);
  });

  window.addEventListener("pagehide", () => {
    check?.abort();
    check = null;
    idToken = null;
    header.removeAttribute("logout");
    header.removeAttribute("login-href");
  });
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) refreshSession();
  });
  refreshSession();
})();
