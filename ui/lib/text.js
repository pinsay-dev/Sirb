// Board text → safe markup: **bold** and `code` only (everything else escaped), and small helpers for dates.
import { html } from "./html.js";

const MD = /\*\*([^*]+)\*\*|`([^`]+)`/g;

export function inlineMd(text) {
  const s = String(text || "");
  const out = [];
  let last = 0;
  for (const m of s.matchAll(MD)) {
    out.push(s.slice(last, m.index));
    out.push(m[1] !== undefined ? html`<strong>${m[1]}</strong>` : html`<code class="mono" dir="ltr">${m[2]}</code>`);
    last = m.index + m[0].length;
  }
  out.push(s.slice(last));
  return html`${out}`;
}

// "2026-11-18 lead · rest" → {date, role, rest}; lines without that lead keep everything in rest.
export function splitBoardLine(text) {
  const m = String(text || "").match(/^(\d{4}-\d{2}-\d{2})\s+([a-z][a-z-]*)\s+·\s+([\s\S]*)$/);
  return m ? { date: m[1], role: m[2], rest: m[3] } : { date: null, role: null, rest: String(text || "") };
}

// A long board line cut for a card: at the last word break before `max` characters, without dangling punctuation,
// with "…". Never inside a `code` span (inlineMd would show a lone backtick). → {text, cut}; `cut` false when it fits.
const TAIL = /[\s/;,:·\-–—(]+$/u;
export function cutAtWord(text, max = 220) {
  const s = String(text || "").trim();
  if (s.length <= max) return { text: s, cut: false };
  let head = s.slice(0, max);
  const sp = head.search(/\s\S*$/);
  if (sp > max * 0.5) head = head.slice(0, sp);
  if ((head.match(/`/g) || []).length % 2) head = head.slice(0, head.lastIndexOf("`"));
  if ((head.match(/\*\*/g) || []).length % 2) head = head.slice(0, head.lastIndexOf("**"));
  head = head.replace(TAIL, "");
  if (!head) head = plainMd(s).slice(0, max).replace(TAIL, "");
  return { text: head + "…", cut: true };
}

// Board markdown as plain text (a title attribute, a screen reader's label).
export function plainMd(text) {
  return String(text || "").replace(MD, (m, b, c) => (b !== undefined ? b : c));
}

// A decision that holds several questions (a numbered list, one per line or inline "1. … 2) …", at least two,
// numbered 1, 2, 3 …) → {intro, questions: [{n, text, default}]}; null when the text is one question. A question's
// default is its trailing "(default: X)", "Default: X" or "(الافتراضي: X)", taken out of its text.
const DEF = /\s*[([]?\s*(?:default|الافتراضي)\s*(?:is\b|:|=|→)?\s*([^()[\]]+?)\s*[)\]]?\s*[.;]?\s*$/iu;
function oneQuestion(n, raw) {
  const s = raw.replace(/\s+/g, " ").trim();
  const m = s.match(DEF);
  if (m && m.index > 0) return { n, text: s.slice(0, m.index).replace(/[\s;,:—–-]+$/u, ""), default: m[1].trim() };
  return { n, text: s, default: null };
}
// One question's text and its default (null when it has none).
export function defaultOf(text) {
  const o = oneQuestion(0, String(text || ""));
  return { text: o.text, default: o.default };
}
export function splitQuestions(text) {
  const s = String(text || "").trim();
  const lines = s.split(/\r?\n/);
  const at = [];
  lines.forEach((l, i) => { const m = l.match(/^\s*(?:[-*]\s+)?(\d{1,2})[.)]\s+\S/); if (m) at.push([i, Number(m[1])]); });
  const seq = (nums) => nums.length >= 2 && nums.every((n, i) => n === i + 1);
  if (seq(at.map((x) => x[1]))) {
    const qs = at.map(([i, n], k) => {
      const end = k + 1 < at.length ? at[k + 1][0] : lines.length;
      const body = [lines[i].replace(/^\s*(?:[-*]\s+)?\d{1,2}[.)]\s+/, "")].concat(lines.slice(i + 1, end)).join(" ");
      return oneQuestion(n, body);
    });
    return { intro: lines.slice(0, at[0][0]).join(" ").replace(/\s+/g, " ").trim(), questions: qs };
  }
  // inline: "… 1. first? 2) second? 3. third" (a number at the start or after a space, then ". " or ") ")
  const marks = [];
  for (const m of s.matchAll(/(^|\s)(\d{1,2})[.)]\s+(?=\S)/g)) {
    if (Number(m[2]) === marks.length + 1) marks.push({ n: Number(m[2]), at: m.index + m[1].length, body: m.index + m[0].length });
  }
  if (marks.length < 2) return null;
  const qs = marks.map((mk, k) => oneQuestion(mk.n, s.slice(mk.body, k + 1 < marks.length ? marks[k + 1].at : s.length)));
  return { intro: s.slice(0, marks[0].at).replace(/\s+/g, " ").trim(), questions: qs };
}

// The answers to a split decision as one answer: "1. <answer>" per question; an empty box keeps the default.
export function joinAnswers(questions, answers, keepWord = "default") {
  return questions.map((q, i) => {
    const a = String(answers[i] || "").trim();
    return `${q.n}. ${a || (q.default ? `${keepWord}: ${q.default}` : "-")}`;
  }).join("\n");
}
