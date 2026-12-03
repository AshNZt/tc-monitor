"""
Turns the raw line changes of one document version into a few readable
statements, without AI:

  ADDED     New section "16. Businesses in ChatGPT"
  ADDED     in "Service credit terms": ...at the time of purchase. "In Japan only, ..."
  MODIFIED  in "For Users of GPTs": "GPT. Only use GPTs" -> "GPT or Business Agent. Only use GPTs and Business Agents"
  REMOVED   in "...": "..."

Every statement says whether text was added, modified or removed.

Used by the weekly email (scripts/digest.py).
"""
import difflib
import html
import re

CONTEXT_WORDS = 5          # unchanged words shown around an edit
MAX_FRAGMENT_WORDS = 30    # longer old/new fragments are shortened
DATE_LINE = re.compile(r"^\s*(last\s+)?(updated|effective|revised|modified)\b.{0,40}\d{4}\s*$", re.I)
NOISE = re.compile(r"^\s*([-=_*]\s*){3,}$|^\s*[*-]\s*$")
# numbers with units, money, percentages, or words that change rights and obligations
KEY_FACT = re.compile(r"\d+\s*(days?|months?|years?|hours?|%|percent)|[$€£]\s?\d|\b(must|may not|shall|only|"
                      r"prohibit\w*|require\w*|consent|delete|sell|share|train\w*|liab\w*|arbitration|"
                      r"expire\w*|refund\w*|terminat\w*|suspend\w*)\b", re.I)
CHROME = re.compile(r"have a moment|tell us how we|take (the )?survey|other ways to get help|copy link|"
                    r"related articles|download pdf|legal center|(see )?version history|archived versions", re.I)


def clean(s):
    s = re.sub(r"(<br\s*/?>\s*)+[*+-]\s+", " • ", s, flags=re.I)
    s = re.sub(r"(<br\s*/?>\s*)+", " / ", s, flags=re.I)
    s = re.sub(r"\\([^\w\s])", r"\1", s)
    s = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"\[([^\]]+)\](?!\()", r"\1", s)
    s = re.sub(r"(\*\*|__)(.+?)\1", r"\2", s)
    s = re.sub(r"^\s*#+\s*", "", s)
    s = re.sub(r"^\s*([*+-]|\d+[.)])\s+", "", s)
    s = re.sub(r"[*_`|>]", " ", s).replace("\u2060", "")
    return re.sub(r"\s+", " ", s).strip()


def words(s):
    return re.findall(r"[^\W_]+", s.lower())


def similarity(a, b):
    return difflib.SequenceMatcher(None, words(a), words(b), autojunk=False).ratio()


ABBREV = re.compile(r"\b(e\.g|i\.e|etc|inc|ltd|llc|co|no|vs|cf|u\.s|art|sec|para)\.$", re.I)


def first_sentence(s, limit=220):
    out = s
    for m in re.finditer(r"[.!?;:](?=\s+[A-Z(“\"]|\s*$)", s):
        cand = s[:m.end()]
        if len(cand) >= 30 and not ABBREV.search(cand):
            out = cand
            break
    return out if len(out) <= limit else out[:limit].rsplit(" ", 1)[0] + "…"


def is_heading(raw, nxt=""):
    return raw.lstrip().startswith("#") or bool(re.fullmatch(r"\s*(=+|-{3,})\s*", nxt or ""))


def short(tokens):
    if len(tokens) <= MAX_FRAGMENT_WORDS:
        return " ".join(tokens)
    half = MAX_FRAGMENT_WORDS // 2
    return " ".join(tokens[:half]) + " … " + " ".join(tokens[-half:])


def edits(before, after, max_edits=6):
    """The changed fragments between two versions of a paragraph, with a little context.
    Returns [(context_before, old, new, context_after, full_old, full_new)]."""
    a, b = before.split(), after.split()
    key = lambda toks: [re.sub(r"[^\w]", "", t.lower()) for t in toks]   # "consent," matches "consent."
    sm = difflib.SequenceMatcher(None, key(a), key(b), autojunk=False)
    ops = [op for op in sm.get_opcodes() if op[0] != "equal"]
    # merge edits separated by only a few unchanged words
    merged = []
    for op in ops:
        if merged and op[1] - merged[-1][2] <= 3:
            merged[-1] = ("replace", merged[-1][1], op[2], merged[-1][3], op[4])
        else:
            merged.append(op)
    out = []
    for _, i1, i2, j1, j2 in merged[:max_edits]:
        out.append((" ".join(a[max(0, i1 - CONTEXT_WORDS):i1]), short(a[i1:i2]), short(b[j1:j2]),
                    " ".join(a[i2:i2 + CONTEXT_WORDS]), " ".join(a[i1:i2]), " ".join(b[j1:j2])))
    return out, max(0, len(merged) - max_edits)


def fragments(d, a, section):
    """Statements for one paragraph that exists before and after, one per edited fragment."""
    out = []
    frags, _ = edits(d, a)
    for before, o, n, after, full_o, full_n in frags:
        if not words(o) and not words(n):
            continue                      # punctuation only
        kind = "modified" if (words(o) and words(n)) else ("added-text" if words(n) else "removed-text")
        out.append({"kind": kind, "section": section, "frag": (before, o, n, after), "frag_full": (full_o, full_n),
                    "weight": len(words(full_o)) + len(words(full_n))})
    return out


def summarize(hunks, max_items=3):
    """List of readable statements for one change, most informative first.
    Each item: {kind, section, text (plain), html, weight}."""
    items = []
    for h in hunks:
        section = clean(h.get("section", ""))
        lines = h["lines"]
        dels, adds = [], []
        for k, (t, raw) in enumerate(lines):
            if t == " " or NOISE.match(raw) or CHROME.search(raw) or DATE_LINE.match(clean(raw)):
                continue
            nxt = lines[k + 1][1] if k + 1 < len(lines) else ""
            txt = clean(raw)
            if not txt:
                continue
            (dels if t == "-" else adds).append((txt, is_heading(raw, nxt)))
        hunk = []
        # pair each removed paragraph with its most similar added one
        used, left_d = set(), []
        for d, d_head in dels:
            best, score = None, 0.45
            for j, (a, a_head) in enumerate(adds):
                if j not in used and similarity(d, a) > score:
                    best, score = j, similarity(d, a)
            if best is None:
                left_d.append(d)
            else:
                used.add(best)
                if words(adds[best][0]) != words(d):
                    hunk += fragments(d, adds[best][0], section)
        # one paragraph removed and one added in the same place: a rewrite, shown as modified
        left_a = [j for j, (a, h) in enumerate(adds) if j not in used and not h]
        if len(left_d) == 1 and len(left_a) == 1 and len(words(left_d[0])) <= 60 \
                and len(words(adds[left_a[0]][0])) <= 60:
            a = adds[left_a[0]][0]
            used.add(left_a[0])
            hunk.append({"kind": "modified", "section": section, "frag": ("", left_d[0], a, ""),
                         "weight": len(words(left_d[0])) + len(words(a))})
            left_d = []
        for d in left_d:
            hunk.append({"kind": "removed", "section": section, "old": d, "weight": len(words(d))})
        for j, (a, a_head) in enumerate(adds):
            if j in used:
                continue
            if a_head:
                hunk.append({"kind": "new-section", "section": section, "new": a, "weight": 10_000})
            else:
                hunk.append({"kind": "added", "section": section, "new": a, "weight": len(words(a))})
        items += moved(hunk, section)

    # statements about obligations, deadlines, amounts or scope come first
    for it in items:
        fr = it.get("frag") or ("", "", "", "")
        txt = " ".join(filter(None, [it.get("new", ""), it.get("old", ""), fr[1], fr[2]]))
        if KEY_FACT.search(txt):
            it["weight"] += 500
    for it in items:
        it["text"], it["html"] = render(it)
    # the same edit repeated in several places (or sections) is listed once
    seen, unique = {}, []
    for it in items:
        fr = it.get("frag") or ("", "", "", "")
        key = (LABELS[it["kind"]][0], first_sentence(it.get("old") or it.get("new") or ""), fr[1], fr[2])
        if key in seen:
            seen[key]["times"] = seen[key].get("times", 1) + 1
        else:
            seen[key] = it
            unique.append(it)
    items = sorted(unique, key=lambda i: -i["weight"])
    for it in items:
        if it.get("times"):
            it["text"], it["html"] = render(it)
    return items[:max_items], max(0, len(items) - max_items)


def moved(hunk, section):
    """Text removed in one place and added back nearby (a paragraph split or moved) is not
    reported as removed + added: identical text is dropped, changed text becomes 'modified'."""
    gone = [it for it in hunk if it["kind"] in ("removed", "removed-text")]
    came = [it for it in hunk if it["kind"] in ("added", "added-text")]
    drop = set()
    for r in gone:
        for a in came:
            if id(a) in drop:
                continue
            old, new = moved_part(r), moved_part(a)
            if len(words(old)) >= 6 and similarity(old, new) >= 0.6:
                drop.update({id(r), id(a)})
                if words(old) != words(new):
                    hunk += fragments(old, new, section)
                break
    return [it for it in hunk if id(it) not in drop]


def moved_part(it):
    """The removed or added words themselves (whole paragraph, or the edited fragment in full)."""
    if it.get("frag_full"):
        return it["frag_full"][0] or it["frag_full"][1]
    return it.get("old") or it.get("new") or ""


def q(s):
    return f"“{s}”"


LABELS = {  # kind -> (label, text colour, background)
    "new-section": ("Added", "#135c2c", "#dff3e6"),
    "added": ("Added", "#135c2c", "#dff3e6"),
    "added-text": ("Added", "#135c2c", "#dff3e6"),
    "modified": ("Modified", "#7a5200", "#fff1cf"),
    "removed": ("Removed", "#9b1c2a", "#fde4e7"),
    "removed-text": ("Removed", "#9b1c2a", "#fde4e7"),
}
DEL = "color:#8a1c2b;background:#fbe3e6;text-decoration:line-through"
INS = "color:#135c2c;background:#d8f1e1;font-weight:600"


def pill(kind):
    label, fg, bg = LABELS[kind]
    return (f'<span style="display:inline-block;min-width:62px;text-align:center;margin-right:6px;padding:1px 7px;'
            f'border-radius:4px;background:{bg};color:{fg};font-size:11px;font-weight:700;letter-spacing:.04em;'
            f'text-transform:uppercase">{label}</span> ')


def render(it):
    e = html.escape
    label = LABELS[it["kind"]][0]
    where = f" in “{it['section']}”" if it["section"] else ""
    where_h = f'<span style="color:#676d80">{e(where.strip())}:</span> ' if where else ""
    if it["kind"] == "new-section":
        return (f"{label} (new section): {q(it['new'])}",
                f"{pill(it['kind'])}<b>New section</b> {e(q(it['new']))}")
    if it["kind"] == "added":
        s = first_sentence(it["new"])
        return (f"{label} (new paragraph){where}: {q(s)}",
                f"{pill(it['kind'])}{where_h}<span style=\"{INS}\">{e(s)}</span>")
    if it["kind"] == "removed":
        s = first_sentence(it["old"])
        return (f"{label} (paragraph){where}: {q(s)}",
                f"{pill(it['kind'])}{where_h}<span style=\"{DEL}\">{e(s)}</span>")
    before, old, new, after = it["frag"]
    pre = f"…{before} " if before else ""
    post = f" {after}…" if after else ""
    if it["kind"] == "modified":
        t = f"{label}{where}: {pre}“{old}” → “{new}”{post}"
        h = f'{e(pre)}<span style="{DEL}">{e(old)}</span> → <span style="{INS}">{e(new)}</span>{e(post)}'
    elif it["kind"] == "added-text":
        t = f"{label}{where}: {pre}“{new}”{post}"
        h = f'{e(pre)}<span style="{INS}">{e(new)}</span>{e(post)}'
    else:
        t = f"{label}{where}: {pre}“{old}”{post}"
        h = f'{e(pre)}<span style="{DEL}">{e(old)}</span>{e(post)}'
    if it.get("times"):
        t += f" (in {it['times']} places)"
        h += f' <span style="color:#676d80">(in {it["times"]} places)</span>'
    return t, f"{pill(it['kind'])}{where_h}{h}"
