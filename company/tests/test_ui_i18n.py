"""The console's static rules (ui/): both languages have the same keys, every t("key") exists, no literal text in
ui/views templates, logical CSS properties only (RTL), no money, and index.html wires the token and the app."""
import json
import os
import re
import unittest

UI = os.path.realpath(os.path.join(os.path.dirname(os.path.realpath(__file__)), "..", "..", "ui"))
LETTER = re.compile(r"[A-Za-z؀-ۿ]")
T_CALL = re.compile(r"\bt\(\s*[\"']([A-Za-z0-9_.-]+)[\"']")
TEXT_NODE = re.compile(r">([^<>]*)<")
TEXT_ATTR = re.compile(r"\b(?:aria-label|aria-description|title|placeholder|alt)=\"([^\"]*)\"")
PHYSICAL = re.compile(r"\b(?:margin|padding|border)-(?:left|right)\b|(?<![-\w])(?:left|right)\s*:"
                      r"|text-align\s*:\s*(?:left|right)|float\s*:\s*(?:left|right)|border-(?:top|bottom)-(?:left|right)")
MONEY = re.compile(r"\$[0-9]|usd|USD|price")


def files(sub, ext):
    out = []
    for d, _, names in os.walk(os.path.join(UI, sub)):
        out += [os.path.join(d, n) for n in sorted(names) if n.endswith(ext)]
    return sorted(out)


def read(path):
    with open(path, encoding="utf-8") as f:
        return f.read()


def _skip_string(src, i):
    q, i = src[i], i + 1
    while i < len(src) and src[i] != q:
        i += 2 if src[i] == "\\" else 1
    return i + 1


def _scan_code(src, i, out, stop_at_brace):
    depth = 0
    while i < len(src):
        c = src[i]
        if c in "'\"":
            i = _skip_string(src, i)
            continue
        if src.startswith("//", i):
            j = src.find("\n", i)
            i = len(src) if j < 0 else j
            continue
        if src.startswith("/*", i):
            j = src.find("*/", i + 2)
            i = len(src) if j < 0 else j + 2
            continue
        if c == "`":
            i = _scan_template(src, i + 1, out)
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            if stop_at_brace and depth == 0:
                return i + 1
            depth -= 1
        i += 1
    return i


def _scan_template(src, i, out):
    buf = []
    while i < len(src):
        c = src[i]
        if c == "\\":
            buf.append(src[i:i + 2])
            i += 2
            continue
        if c == "`":
            out.append("".join(buf))
            return i + 1
        if src.startswith("${", i):
            buf.append("\x00")
            i = _scan_code(src, i + 2, out, True)
            continue
        buf.append(c)
        i += 1
    out.append("".join(buf))
    return i


def template_texts(src):
    """The literal parts of every template string in a JS source; each ${...} becomes one \\x00."""
    out = []
    _scan_code(src, 0, out, False)
    return out


def literal_text(src):
    """Visible words written straight into templates (text between tags, or aria-label/title/placeholder/alt)."""
    found = []
    for tpl in template_texts(src):
        tpl = re.sub(r"&[a-z]+;|&#\d+;", "", tpl)
        for m in TEXT_NODE.finditer(tpl):
            text = m.group(1).replace("\x00", "").strip()
            if LETTER.search(text):
                found.append(text)
        for m in TEXT_ATTR.finditer(tpl):
            text = m.group(1).replace("\x00", "").strip()
            if LETTER.search(text):
                found.append(text)
    return found


class TestUiI18n(unittest.TestCase):
    def setUp(self):
        self.en = json.loads(read(os.path.join(UI, "i18n", "en.json")))
        self.ar = json.loads(read(os.path.join(UI, "i18n", "ar.json")))

    def test_same_keys_in_both_languages(self):
        self.assertEqual(sorted(set(self.en) - set(self.ar)), [], "keys missing in ar.json")
        self.assertEqual(sorted(set(self.ar) - set(self.en)), [], "keys missing in en.json")

    def test_values_are_non_empty_strings(self):
        for name, d in (("en", self.en), ("ar", self.ar)):
            bad = [k for k, v in d.items() if not isinstance(v, str) or not v.strip()]
            self.assertEqual(bad, [], f"empty or non-string values in {name}.json")

    def test_same_placeholders(self):
        ph = re.compile(r"\{(\w+)\}")
        bad = [k for k in self.en if sorted(ph.findall(self.en[k])) != sorted(ph.findall(self.ar.get(k, "")))]
        self.assertEqual(bad, [], "{placeholders} differ between en and ar")

    def test_every_literal_key_exists(self):
        missing = []
        for path in files("", ".js"):
            for key in T_CALL.findall(read(path)):
                if key not in self.en:
                    missing.append(f"{os.path.relpath(path, UI)}: {key}")
        self.assertEqual(missing, [])

    def test_no_literal_text_in_views(self):
        views = files("views", ".js")
        self.assertTrue(views, "ui/views has no view modules")
        found = {os.path.relpath(p, UI): literal_text(read(p)) for p in views}
        self.assertEqual({k: v for k, v in found.items() if v}, {})

    def test_the_scanner_catches_literal_text(self):
        src = 'const a = html`<p>${t("x")}</p><b>Hello ${n}</b><i aria-label="Close">${x}</i>`; if (a > b && c < d) {}'
        self.assertEqual(literal_text(src), ["Hello", "Close"])
        self.assertEqual(literal_text('html`<p>${cond ? html`<b>Nested</b>` : ""}</p>`'), ["Nested"])
        self.assertEqual(literal_text('html`<p>&nbsp;${x}</p>`; const k = `nav.${id}`;'), [])

    def test_logical_css_properties_only(self):
        bad = []
        for path in files("styles", ".css"):
            for n, line in enumerate(read(path).splitlines(), 1):
                if PHYSICAL.search(line):
                    bad.append(f"{os.path.relpath(path, UI)}:{n}: {line.strip()}")
        self.assertEqual(bad, [])

    def test_no_money_in_the_console(self):
        bad = []
        for d, _, names in os.walk(UI):
            for n in names:
                if n.endswith((".woff2", ".woff", ".png", ".ico")):  # binary assets (the bundled Noto Sans Arabic)
                    continue
                path = os.path.join(d, n)
                for i, line in enumerate(read(path).splitlines(), 1):
                    if MONEY.search(line):
                        bad.append(f"{os.path.relpath(path, UI)}:{i}")
        self.assertEqual(bad, [])

    def test_index_wires_token_and_app(self):
        page = read(os.path.join(UI, "index.html"))
        self.assertIn('content="{{TOKEN}}"', page)
        self.assertIn('<script type="module" src="app.js"></script>', page)
        self.assertNotRegex(page, r"<script>(?!</script>)", "no inline scripts (the CSP refuses them)")


if __name__ == "__main__":
    unittest.main()
