// System / light / dark. "system" follows prefers-color-scheme and is the default; a picked theme is stored.
const KEY = "company.theme";
const mq = window.matchMedia("(prefers-color-scheme: dark)");
export const THEMES = ["system", "light", "dark"];

export function getTheme() {
  const v = localStorage.getItem(KEY);
  return THEMES.includes(v) ? v : "system";
}

export function applyTheme(mode = getTheme()) {
  const dark = mode === "dark" || (mode === "system" && mq.matches);
  document.documentElement.dataset.theme = dark ? "dark" : "light";
}

export function setTheme(mode) {
  if (mode === "system") localStorage.removeItem(KEY);
  else localStorage.setItem(KEY, mode);
  applyTheme(mode);
}

mq.addEventListener("change", () => { if (getTheme() === "system") applyTheme("system"); });
