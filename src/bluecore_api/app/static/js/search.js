"use strict";

const header = document.querySelector("bluecore-header");
header.addEventListener("bluecore-logout", () => {
  if (header.dataset.logoutUrl) window.location.assign(header.dataset.logoutUrl);
});

const searchForm = document.querySelector(".bc-search");
const resourceType = searchForm.elements.namedItem("type");
const scope = searchForm.elements.namedItem("scope");
const query = searchForm.elements.namedItem("q");
const storageKey = "bluecore.recentSearches";
const searchableTypes = ["all", "works", "instances"];
const scopes = Array.from(scope.options, (option) => option.value);
const perSection = 10;

function readRecentSearches() {
  try {
    const saved = JSON.parse(localStorage.getItem(storageKey));
    if (Array.isArray(saved)) {
      return saved.filter((entry) =>
        entry && typeof entry.q === "string" && entry.q.trim() &&
        searchableTypes.includes(entry.type) && scopes.includes(entry.scope)
      );
    }
  } catch {
    // Searching still works when browser storage is unavailable.
  }
  return [];
}

if (document.querySelector("[data-remember-search]") && searchableTypes.includes(resourceType.value)) {
  const entry = { q: query.value.trim(), type: resourceType.value, scope: scope.value };
  const recent = [entry, ...readRecentSearches().filter((item) =>
    item.q !== entry.q || item.type !== entry.type || item.scope !== entry.scope
  )];
  // Keep enough entries for each section even if one type is searched more often.
  const grouped = searchableTypes.map((type) =>
    recent.filter((item) => item.type === type).slice(0, perSection)
  );
  const retained = recent.filter((item) => grouped.some((group) => group.includes(item)));
  try {
    localStorage.setItem(storageKey, JSON.stringify(retained));
  } catch {
    // The results are usable without history.
  }
}

const recentLists = document.querySelectorAll("[data-recent-type]");

function renderRecentSearches() {
  const recent = readRecentSearches();
  for (const list of recentLists) {
    const entries = recent.filter(({ type }) =>
      type === "all" || type === list.dataset.recentType
    ).slice(0, perSection);

    list.replaceChildren();
    for (const { q, type, scope } of entries) {
      const link = document.createElement("a");
      const params = new URLSearchParams({ q, type, scope });
      link.href = `${searchForm.action}?${params}`;
      link.textContent = q;
      const item = document.createElement("li");
      item.append(link);
      list.append(item);
    }

    list.hidden = entries.length === 0;
    list.previousElementSibling.hidden = !list.hidden;
  }
}

if (recentLists.length) {
  renderRecentSearches();
  window.addEventListener("pageshow", (event) => {
    if (event.persisted) renderRecentSearches();
  });
}

const resultOptions = document.querySelector(".bc-results-options");
if (resultOptions) {
  resultOptions.querySelector("[data-apply-results]").hidden = true;
  resultOptions.addEventListener("change", () => resultOptions.requestSubmit());
}

const resultActions = document.querySelector(".bc-results-actions");
if (resultActions) {
  const previews = document.querySelectorAll(".bc-result");

  resultActions.addEventListener("click", (event) => {
    const action = event.target.closest("[data-expand-results], [data-collapse-results]");
    if (!action || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;

    event.preventDefault();
    const expanded = action.hasAttribute("data-expand-results");
    for (const preview of previews) preview.open = expanded;
  });
}
