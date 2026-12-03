#!/usr/bin/env python3
"""
TermRadar, weekly email digest and RSS feed.

  python scripts/digest.py feed      -> writes site/feed.xml (latest text changes)
  python scripts/digest.py email     -> sends the weekly email (needs the env vars below)
  python scripts/digest.py json      -> writes site/data/digest.json, read by the Google Apps Script
                                        in apps-script/ that sends the email from a Google account
  python scripts/digest.py preview   -> writes digest-preview.html, sends nothing

Email settings come from environment variables (GitHub secrets in the workflow):
  SMTP_USER       sender Gmail address, e.g. tcmonitor.alerts@gmail.com
  SMTP_PASSWORD   Gmail "app password" (16 letters), not the normal password
  MAIL_TO         recipients, separated by commas (sent as BCC, so they don't see each other)
"""
import datetime as dt
import html
import json
import os
import re
import smtplib
import sys
from email.message import EmailMessage
from email.utils import formatdate, format_datetime
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "site" / "data"
CFG = yaml.safe_load((ROOT / "sources.yaml").read_text(encoding="utf-8"))
SETTINGS = CFG.get("settings", {})
SITE = SETTINGS.get("site_url", "").rstrip("/")
DAYS = int(SETTINGS.get("digest_days", 7))
SEND_EMPTY = bool(SETTINGS.get("digest_send_empty", True))
ANNOUNCE_RE = re.compile(r"go(es)? into effect|take[s]? effect|effective|we('| a)re updating|will apply from", re.I)
COLORS = {p["id"]: p.get("color", "#6d7388") for p in CFG["platforms"]}

esc = html.escape


def clean(s):
    s = re.sub(r"<br\s*/?>?", " / ", s, flags=re.I)
    s = re.sub(r"\\([^\w\s])", r"\1", s)
    s = re.sub(r"!?\[([^\]]*)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"[*_`#>|]", " ", s).replace("\u2060", "")
    return re.sub(r"\s+", " ", s).strip()


def load(days=None, limit=None):
    changes = [c for c in json.loads((DATA / "changes.json").read_text(encoding="utf-8")) if c["type"] == "substantive"]
    if days is not None:
        since = dt.datetime.now(dt.timezone.utc) - dt.timedelta(days=days)
        changes = [c for c in changes if dt.datetime.fromisoformat(c["date"]) >= since]
    changes = changes[:limit] if limit else changes
    for c in changes:
        for k in ("sections", "topics", "declared_dates"):
            c.setdefault(k, [])
        full = json.loads((DATA / "changes" / f"{c['id']}.json").read_text(encoding="utf-8"))
        added = [clean(l) for h in full["hunks"] for t, l in h["lines"] if t == "+" and clean(l)]
        c["announce"] = next((a for a in added if ANNOUNCE_RE.search(a) and len(a) < 300), "")
        c["excerpt"] = "" if c["announce"] else next((a for a in added if len(a) > 40), added[0] if added else "")[:240]
        c["url"] = f"{SITE}/#/change/{c['id']}"
    return changes


def day(d, year=True):
    return f"{d.day} {d:%b %Y}" if year else f"{d.day} {d:%b}"


def fmt(iso):
    return day(dt.datetime.fromisoformat(iso))


# ---------------------------------------------------------------- email
from summarize import summarize  # noqa: E402  (same folder)

TOPIC_LABELS = {}
try:
    _idx = json.loads((DATA / "index.json").read_text(encoding="utf-8"))
    TOPIC_LABELS = {t["id"]: t["label"] for t in _idx.get("topics", [])}
    UPCOMING = _idx.get("upcoming", [])
except Exception:  # noqa: BLE001
    UPCOMING = []

F = "font-family:-apple-system,Segoe UI,Roboto,Helvetica,Arial,sans-serif"


def enrich(changes):
    """Adds readable statements to each change, major first, then newest first."""
    for c in changes:
        full = json.loads((DATA / "changes" / f"{c['id']}.json").read_text(encoding="utf-8"))
        c["summary"], c["summary_more"] = summarize(full["hunks"])
    return sorted(changes, key=lambda c: (c.get("significance") != "major",
                                          -dt.datetime.fromisoformat(c["date"]).timestamp()))


def topic_chips(c):
    return "".join(f'<span style="display:inline-block;margin:0 4px 4px 0;padding:1px 8px;border-radius:4px;'
                   f'background:#eef1f7;color:#44506b;font-size:12px;font-weight:600">{esc(TOPIC_LABELS.get(t, t))}</span>'
                   for t in c.get("topics", []))


def change_card(c, compact=False):
    color = COLORS.get(c["platform"], "#6d7388")
    major = c.get("significance") == "major"
    badge = ('<span style="display:inline-block;margin-left:8px;padding:1px 8px;border-radius:999px;background:#fdeef0;'
             'border:1px solid #f6cdd3;color:#9b1c2a;font-size:11.5px;font-weight:700;vertical-align:2px">&#9679; Major</span>') if major else ""
    items = c["summary"][: (2 if compact else 3)]
    bullets = "".join(f'<div style="margin:0 0 9px;line-height:1.6">{it["html"]}</div>' for it in items)
    if not items:
        bullets = '<div style="color:#676d80">Wording or layout edits that could not be summarised, see the full change.</div>'
    hidden = len(c["summary"]) - len(items) + c["summary_more"]
    more = f'<div style="font-size:13px;color:#676d80;margin:2px 0 6px">+ {hidden} more edit{"s" if hidden > 1 else ""} in this change</div>' if hidden else ""
    return f"""
    <tr><td style="padding:16px 0;border-top:1px solid #edf0f4">
      <div style="font-size:12.5px;color:#676d80"><span style="display:inline-block;width:8px;height:8px;border-radius:50%;background:{color};margin-right:6px"></span>{esc(c['platform_name'])} &middot; {fmt(c['date'])}</div>
      <div style="margin:3px 0 6px"><a href="{esc(c['url'])}" style="font-size:16px;font-weight:700;color:#1b2556;text-decoration:none">{esc(c['document'])}</a>{badge}</div>
      {('<div>' + topic_chips(c) + '</div>') if c.get('topics') else ''}
      <div style="margin:8px 0 4px;font-size:14px;color:#2b3046">{bullets}</div>
      {more}
      <a href="{esc(c['url'])}" style="font-size:13px;font-weight:600;color:#2f6f99">See the full change &rarr;</a>
    </td></tr>"""


def announcements_block():
    rows = []
    for a in UPCOMING:
        if a["status"] == "on_hold":
            what = f"<b>On hold</b> since {fmt(a['held_since'])} (was due {fmt(a['effective'])})"
        elif a["status"] == "upcoming":
            what = f"<b>Takes effect {fmt(a['effective'])}</b>"
        else:
            what = f"In force since {fmt(a['effective'])}"
        rows.append(f'<li style="margin:0 0 6px">{esc(a["platform_name"])} &middot; {esc(a["document"])}: {what}</li>')
    if not rows:
        return ""
    return ('<div style="margin-top:10px;font-size:13.5px;color:#7a5200"><b>Announced updates</b>'
            f'<ul style="margin:6px 0 0;padding-left:18px">{"".join(rows)}</ul></div>')


def email_html(changes, since, until):
    changes = enrich(changes)
    period = f"{day(since, False)} to {day(until)}"
    majors = [c for c in changes if c.get("significance") == "major"]
    others = [c for c in changes if c.get("significance") != "major"]
    by_platform = {}
    for c in changes:
        by_platform[c["platform_name"]] = by_platform.get(c["platform_name"], 0) + 1
    topics = {}
    for c in changes:
        for t in c.get("topics", []):
            topics[t] = topics.get(t, 0) + 1
    top_topics = ", ".join(TOPIC_LABELS.get(t, t) for t, _ in sorted(topics.items(), key=lambda x: -x[1])[:3])

    if changes:
        plat = ", ".join(f"{p} {n}" for p, n in sorted(by_platform.items(), key=lambda x: -x[1]))
        glance = (f'<div style="font-size:15px;color:#20243a;line-height:1.6"><b>{len(changes)} text change{"s" if len(changes) != 1 else ""}</b> '
                  f'({plat}), of which <b>{len(majors)} major</b>.'
                  + (f'<br><span style="color:#4b5168">Main topics: {esc(top_topics)}.</span>' if top_topics else "") + "</div>")
    else:
        glance = '<div style="font-size:15px;color:#20243a">No relevant text changes this week.</div>'

    def section(title, subtitle, cards):
        if not cards:
            return ""
        return (f'<tr><td style="padding:26px 0 2px"><div style="font-size:12px;font-weight:700;letter-spacing:.1em;'
                f'text-transform:uppercase;color:#687399">{title}</div>'
                f'<div style="font-size:13px;color:#676d80;margin-top:2px">{subtitle}</div></td></tr>' + "".join(cards))

    body = (section("Major changes", "Large rewrites, or wording that changes rights and obligations", [change_card(c) for c in majors])
            + section("Other changes", "Smaller wording changes", [change_card(c, compact=True) for c in others]))

    return f"""<!doctype html><html><body style="margin:0;padding:0;background:#f6f7fb">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="background:#f6f7fb"><tr><td align="center" style="padding:24px 12px">
<table role="presentation" width="100%" cellspacing="0" cellpadding="0" style="max-width:640px;{F}">
  <tr><td style="padding:18px 24px;background:#1b2556;border-radius:10px 10px 0 0">
    <div style="font-size:12px;letter-spacing:.12em;text-transform:uppercase;color:#94ceed;font-weight:700">Weekly digest &middot; {esc(period)}</div>
    <div style="font-size:21px;font-weight:700;color:#ffffff;margin-top:2px">TermRadar</div>
  </td></tr>
  <tr><td style="padding:20px 24px 24px;background:#ffffff;border:1px solid #e5e8f0;border-top:0;border-radius:0 0 10px 10px">
    <!--AI_SUMMARY-->
    <div style="padding:14px 16px;background:#f3f7fb;border:1px solid #e1eaf3;border-radius:8px">
      <div style="font-size:12px;font-weight:700;letter-spacing:.1em;text-transform:uppercase;color:#687399;margin-bottom:6px">This week at a glance</div>
      {glance}{announcements_block()}
    </div>
    <table role="presentation" width="100%" cellspacing="0" cellpadding="0">{body}</table>
    <p style="margin:24px 0 0"><a href="{SITE}/#/changes" style="display:inline-block;padding:10px 16px;background:#1b2556;color:#ffffff;border-radius:7px;font-size:14px;font-weight:600;text-decoration:none">Open TermRadar</a></p>
  </td></tr>
  <tr><td style="padding:14px 6px;font-size:12px;line-height:1.5;color:#676d80">
    How to read it: each line says whether text was <b>added</b>, <b>modified</b> or <b>removed</b>; <span style="color:#8a1c2b;text-decoration:line-through">struck red</span> is the old text, <span style="color:#135c2c;font-weight:600">green</span> the new text.
    Formatting, layout and edits of up to 5 words are left out. Summaries are generated automatically from the text differences and are not legal advice.
    Data: Open Terms Archive contributors and Platform Governance Archive (ODC-By 1.0). To stop receiving this email, reply to it.
  </td></tr>
</table></td></tr></table></body></html>"""


def email_text(changes, since, until):
    changes = enrich(changes)
    majors = sum(1 for c in changes if c.get("significance") == "major")
    lines = [f"TermRadar weekly digest, {day(since, False)} to {day(until)}", ""]
    lines.append(f"{len(changes)} text changes, {majors} major." if changes else "No relevant text changes this week.")
    for a in UPCOMING:
        status = "ON HOLD" if a["status"] == "on_hold" else f"takes effect {fmt(a['effective'])}"
        lines.append(f"Announced: {a['platform_name']} · {a['document']}: {status}")
    for c in changes:
        tag = " [MAJOR]" if c.get("significance") == "major" else ""
        lines += ["", f"{c['platform_name']} · {c['document']} ({fmt(c['date'])}){tag}"]
        lines += [f"  - {it['text']}" for it in c["summary"][:3]] or ["  - Wording or layout edits, see the full change"]
        lines.append(f"  {c['url']}")
    lines += ["", f"TermRadar: {SITE}/#/changes"]
    return "\n".join(lines)


def subject(changes):
    n = len(changes)
    majors = sum(1 for c in changes if c.get("significance") == "major")
    return (f"TermRadar: {n} change{'s' if n != 1 else ''} this week, {majors} major" if n
            else "TermRadar: no relevant changes this week")


def for_ai(changes):
    """Compact facts about each change for the AI summary (more statements than the email shows)."""
    out = []
    for c in changes:
        full = json.loads((DATA / "changes" / f"{c['id']}.json").read_text(encoding="utf-8"))
        items, more = summarize(full["hunks"], max_items=8)
        out.append({
            "platform": c["platform_name"], "document": c["document"], "date": c["date"][:10],
            "major": c.get("significance") == "major",
            "topics": [TOPIC_LABELS.get(t, t) for t in c.get("topics", [])],
            "statements": [it["text"][:400] for it in items], "more_statements": more,
            "url": c["url"],
        })
    return out


def write_digest_json(days=DAYS):
    """Everything the Apps Script needs to send the weekly email, rebuilt on every run."""
    until = dt.datetime.now(dt.timezone.utc)
    since = until - dt.timedelta(days=days)
    changes = load(days=days)
    upcoming = []
    for a in UPCOMING:
        if a["status"] == "on_hold":
            upcoming.append(f"{a['platform_name']} · {a['document']}: update on hold since {fmt(a['held_since'])} "
                            f"(was due {fmt(a['effective'])})")
        elif a["status"] == "upcoming":
            upcoming.append(f"{a['platform_name']} · {a['document']}: update takes effect {fmt(a['effective'])}")
    out = {
        "generated": until.isoformat(timespec="seconds"),
        "since": since.isoformat(timespec="seconds"), "until": until.isoformat(timespec="seconds"),
        "count": len(changes), "majors": sum(1 for c in changes if c.get("significance") == "major"),
        "send_empty": SEND_EMPTY,
        "subject": subject(changes),
        "announcements": upcoming,
        "changes": for_ai(changes),
        "html": email_html(changes, since, until),
        "text": email_text(changes, since, until),
    }
    (DATA / "digest.json").write_text(json.dumps(out, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"digest.json written: {out['count']} change(s), {out['majors']} major.")


def send_email():
    until = dt.datetime.now(dt.timezone.utc)
    since = until - dt.timedelta(days=DAYS)
    changes = load(days=DAYS)
    if not changes and not SEND_EMPTY:
        print("No changes this week, no email sent.")
        return
    user, pwd, to = os.environ.get("SMTP_USER"), os.environ.get("SMTP_PASSWORD"), os.environ.get("MAIL_TO", "")
    recipients = [a.strip() for a in to.replace(";", ",").split(",") if a.strip()]
    if not (user and pwd and recipients):
        print("Email secrets are not set (SMTP_USER, SMTP_PASSWORD, MAIL_TO): skipping the digest.")
        return
    msg = EmailMessage()
    n = len(changes)
    msg["Subject"] = subject(changes)
    msg["From"] = f"TermRadar <{user}>"
    msg["To"] = user                       # recipients go in BCC
    msg["Bcc"] = ", ".join(recipients)
    msg["Date"] = formatdate(localtime=False)
    msg.set_content(email_text(changes, since, until))
    msg.add_alternative(email_html(changes, since, until), subtype="html")
    with smtplib.SMTP_SSL(os.environ.get("SMTP_HOST", "smtp.gmail.com"), int(os.environ.get("SMTP_PORT", "465"))) as s:
        s.login(user, pwd)
        s.send_message(msg)
    print(f"Digest sent to {len(recipients)} recipient(s) with {n} change(s).")


# ---------------------------------------------------------------- RSS
def write_feed():
    changes = load(limit=50)
    items = []
    for c in changes:
        desc = (f"{c['announce']} " if c["announce"] else "") + (f"Sections: {', '.join(c['sections'][:4])}. " if c["sections"] else "") + (c["excerpt"] or "")
        items.append(f"""  <item>
    <title>{esc(c['platform_name'])} · {esc(c['document'])}</title>
    <link>{esc(c['url'])}</link>
    <guid isPermaLink="false">{esc(c['id'])}</guid>
    <pubDate>{format_datetime(dt.datetime.fromisoformat(c['date']))}</pubDate>
    <category>{esc(c['platform_name'])}</category>
    <description>{esc(desc)}</description>
  </item>""")
    feed = f"""<?xml version="1.0" encoding="UTF-8"?>
<rss version="2.0">
<channel>
  <title>TermRadar</title>
  <link>{SITE}/</link>
  <description>Text changes to the terms and policies of major technology platforms.</description>
  <language>en</language>
  <lastBuildDate>{formatdate(localtime=False)}</lastBuildDate>
{chr(10).join(items)}
</channel>
</rss>
"""
    (ROOT / "site" / "feed.xml").write_text(feed, encoding="utf-8")
    print(f"Feed written with {len(items)} items.")


if __name__ == "__main__":
    mode = sys.argv[1] if len(sys.argv) > 1 else "preview"
    if mode == "feed":
        write_feed()
    elif mode == "email":
        send_email()
    elif mode == "json":
        write_digest_json(int(sys.argv[2]) if len(sys.argv) > 2 else DAYS)
    else:
        until = dt.datetime.now(dt.timezone.utc)
        days = int(sys.argv[2]) if len(sys.argv) > 2 else DAYS
        out = Path(sys.argv[3]) if len(sys.argv) > 3 else ROOT / "digest-preview.html"
        out.write_text(email_html(load(days=days), until - dt.timedelta(days=days), until), encoding="utf-8")
        print(f"Preview written to {out}")
