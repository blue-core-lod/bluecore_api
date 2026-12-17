"use strict";

(() => {
  const header = document.querySelector("bluecore-header");
  const clientId = header.dataset.keycloakClientId;
  if (!clientId || !window.crypto?.subtle) return;

  // Use the same-origin Keycloak endpoint and the redirect URI registered for
  // the homepage's silent check. Fetch follows it without leaving Search.
  const oidc = "/keycloak/realms/bluecore/protocol/openid-connect";
  const redirect = new URL("/sinopia/", window.location.origin);
  const fetchOptions = { credentials: "same-origin", cache: "no-store" };
  let idToken = null;
  let check = null;

  function randomString() {
    return Array.from(crypto.getRandomValues(new Uint8Array(32)),
      (byte) => byte.toString(16).padStart(2, "0")
    ).join("");
  }

  async function sessionToken(signal) {
    const verifier = randomString();
    const state = randomString();
    const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(verifier));
    const challenge = btoa(String.fromCharCode(...new Uint8Array(digest)))
      .replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
    const options = { ...fetchOptions, signal };
    const auth = new URLSearchParams({
      client_id: clientId,
      redirect_uri: redirect.href,
      response_type: "code",
      scope: "openid",
      prompt: "none",
      state,
      code_challenge: challenge,
      code_challenge_method: "S256",
    });
    const response = await fetch(`${oidc}/auth?${auth}`, options);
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

    const tokenResponse = await fetch(`${oidc}/token`, {
      ...options,
      method: "POST",
      body: new URLSearchParams({
        client_id: clientId,
        redirect_uri: redirect.href,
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
  });
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) refreshSession();
  });
  refreshSession();
})();
