// Strings live in i18n/<locale>.json (flat keys). t(key, {param}) fills {param}. A missing key logs a warning
// and shows the key itself, so it is easy to spot. Numbers use Latin digits in both languages.
export const LOCALES = { en: { dir: "ltr", name: "English" }, ar: { dir: "rtl", name: "العربية" } };
const KEY = "company.lang";
let dict = {};
let locale = "en";

export function pickLocale() {
  const saved = localStorage.getItem(KEY);
  if (saved && LOCALES[saved]) return saved;
  return (navigator.language || "en").toLowerCase().startsWith("ar") ? "ar" : "en";
}

export async function loadLocale(l) {
  const r = await fetch(`i18n/${l}.json`, { cache: "no-store" });
  if (!r.ok) throw new Error(`i18n/${l}.json: HTTP ${r.status}`);
  dict = await r.json();
  locale = l;
  document.documentElement.lang = l;
  document.documentElement.dir = LOCALES[l].dir;
}

export function saveLocale(l) {
  localStorage.setItem(KEY, l);
}

export const getLocale = () => locale;
export const has = (key) => Object.prototype.hasOwnProperty.call(dict, key);

export function t(key, params) {
  let s = dict[key];
  if (s === undefined) {
    console.warn(`i18n: missing key ${key}`);
    return key;
  }
  if (params) s = s.replace(/\{(\w+)\}/g, (m, k) => (k in params ? String(params[k]) : m));
  return s;
}

const tag = () => (locale === "ar" ? "ar-u-nu-latn" : "en");
export const fmtNumber = (n, opts) => new Intl.NumberFormat(tag(), opts).format(n);
// A string for a count n: `key.<plural category>` when the dictionary has it, else `key` itself; {n} is n formatted.
// The category is Intl.PluralRules' (Arabic: 1 one, 2 two, 3–10 few, 11–99 many, 100 other; English: one, other).
export function tn(key, n, params) {
  const k = `${key}.${new Intl.PluralRules(locale).select(n)}`;
  return t(has(k) ? k : key, { ...params, n: fmtNumber(n) });
}
export const fmtDate = (d, opts = { dateStyle: "medium" }) => new Intl.DateTimeFormat(tag(), opts).format(new Date(d));
// "3 minutes ago" from a number of seconds (the largest whole unit: days, hours, minutes, seconds; 0 → "now").
const UNITS = [["day", 86400], ["hour", 3600], ["minute", 60], ["second", 1]];
export function fmtAgo(seconds) {
  const s = Math.max(0, Math.round(Number(seconds) || 0));
  const [unit, size] = UNITS.find(([, n]) => s >= n) || UNITS[3];
  return new Intl.RelativeTimeFormat(tag(), { numeric: "auto" }).format(-Math.floor(s / size), unit);
}
