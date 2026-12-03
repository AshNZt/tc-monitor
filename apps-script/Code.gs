/**
 * TermRadar weekly email, sent from your own Google account every Monday,
 * with a short summary written by Gemini at the top.
 *
 * How it works
 *   1. The GitHub workflow rebuilds site/data/digest.json twice a day: the email
 *      with every change labelled Added, Modified or Removed, plus compact facts.
 *   2. Every Monday this script downloads that file from the public site,
 *      asks Gemini for a short summary of the facts, puts it on top of the email
 *      and sends it with your account (recipients in BCC).
 *   3. If Gemini fails, the email is sent anyway, without the summary.
 *
 * Setup (once): see apps-script/README.md in the repository.
 *   Script properties: GEMINI_API_KEY, MAIL_TO (required), and optionally
 *   SUMMARY_LANGUAGE, GEMINI_MODEL, SEND_HOUR, SENDER_NAME, SITE_URL.
 *   Then run setup() once, and sendTestToMe() to see the email.
 *
 * Permissions: this script can send email as you, but cannot read your mailbox.
 */

const DEFAULTS = {
  SITE_URL: 'https://ashnzt.github.io/tc-monitor/',
  GEMINI_MODEL: 'gemini-flash-latest',
  SUMMARY_LANGUAGE: 'English',
  SEND_HOUR: '9',
  SENDER_NAME: 'TermRadar',
};
const API = 'https://generativelanguage.googleapis.com/v1beta/';
const STALE_DAYS = 3;

function setting_(key) {
  const v = PropertiesService.getScriptProperties().getProperty(key);
  return v === null || String(v).trim() === '' ? DEFAULTS[key] || '' : String(v).trim();
}

/** Run once (and again after changing SEND_HOUR): creates the Monday trigger. */
function setup() {
  ScriptApp.getProjectTriggers()
    .filter((t) => t.getHandlerFunction() === 'sendWeeklyDigest')
    .forEach((t) => ScriptApp.deleteTrigger(t));
  const hour = Number(setting_('SEND_HOUR'));
  ScriptApp.newTrigger('sendWeeklyDigest')
    .timeBased()
    .onWeekDay(ScriptApp.WeekDay.MONDAY)
    .atHour(hour)
    .inTimezone('Europe/Brussels')
    .create();
  Logger.log('Done: the digest will be sent every Monday between ' + hour + ':00 and ' + (hour + 1) + ':00, Brussels time.');
  if (!setting_('MAIL_TO')) Logger.log('Remember to set MAIL_TO in Project Settings > Script properties.');
  if (!setting_('GEMINI_API_KEY')) Logger.log('GEMINI_API_KEY is not set: emails will be sent without the AI summary.');
}

/** Sends this week's digest only to you, to check how it looks. */
function sendTestToMe() {
  send_([Session.getEffectiveUser().getEmail()], true);
}

/** Called by the Monday trigger. */
function sendWeeklyDigest() {
  const to = setting_('MAIL_TO').split(/[\s,;]+/).filter(Boolean);
  if (!to.length) throw new Error('MAIL_TO is empty: add the recipients in Project Settings > Script properties.');
  send_(to, false);
}

function send_(recipients, isTest) {
  const digest = fetchDigest_();
  if (!digest.count && !digest.send_empty && !isTest) {
    Logger.log('No changes this week, nothing sent.');
    return;
  }
  const ai = aiSummary_(digest, isTest);
  const stale = staleNote_(digest);
  const me = Session.getEffectiveUser().getEmail();
  const options = {
    to: me,
    subject: (isTest ? '[Test] ' : '') + digest.subject,
    body: [stale.text, ai.text, digest.text].filter(Boolean).join('\n\n'),
    htmlBody: digest.html.replace('<!--AI_SUMMARY-->', stale.html + ai.html),
    name: setting_('SENDER_NAME'),
  };
  const others = recipients.filter((r) => r.toLowerCase() !== me.toLowerCase());
  if (others.length) options.bcc = others.join(',');
  MailApp.sendEmail(options);
  Logger.log('Sent "%s" to %s recipient(s). AI summary: %s', options.subject, recipients.length, ai.status);
}

// ------------------------------------------------------------------ data

function fetchDigest_() {
  const url = setting_('SITE_URL').replace(/\/?$/, '/') + 'data/digest.json?t=' + Date.now();
  const res = UrlFetchApp.fetch(url, { muteHttpExceptions: true });
  if (res.getResponseCode() !== 200) {
    throw new Error('Could not download ' + url + ' (HTTP ' + res.getResponseCode() + '). Is the site online?');
  }
  return JSON.parse(res.getContentText());
}

function staleNote_(digest) {
  const age = (Date.now() - new Date(digest.generated).getTime()) / 86400000;
  if (age < STALE_DAYS) return { html: '', text: '' };
  const msg = 'Warning: the data was last updated ' + Math.floor(age) + ' days ago. ' +
    'The automatic update on GitHub may have stopped (repository > Actions).';
  return {
    html: '<div style="padding:10px 14px;margin-bottom:14px;background:#fff4dc;border:1px solid #f1dca8;' +
      'border-radius:8px;font-size:13.5px;color:#7a5200">' + esc_(msg) + '</div>',
    text: msg,
  };
}

// ------------------------------------------------------------------ AI summary

const LABELS = {
  english: { added: 'Added', modified: 'Modified', removed: 'Removed', mixed: 'Several edits', major: 'Major',
    title: 'In brief', note: 'Written by AI (Gemini) from the changes listed below. Check them before relying on it.',
    failed: 'The AI summary could not be written this week. The list below is complete.' },
  italian: { added: 'Aggiunto', modified: 'Modificato', removed: 'Rimosso', mixed: 'Più modifiche', major: 'Rilevante',
    title: 'In breve', note: "Scritto dall'AI (Gemini) a partire dalle modifiche elencate sotto. Verificale prima di farvi affidamento.",
    failed: "Questa settimana non è stato possibile scrivere il riassunto AI. L'elenco sotto è completo." },
  french: { added: 'Ajouté', modified: 'Modifié', removed: 'Supprimé', mixed: 'Plusieurs modifications', major: 'Majeur',
    title: 'En bref', note: "Rédigé par l'IA (Gemini) à partir des modifications listées ci-dessous. À vérifier avant de s'y fier.",
    failed: "Le résumé IA n'a pas pu être rédigé cette semaine. La liste ci-dessous est complète." },
};
const PILL = {
  added: ['#135c2c', '#dff3e6'], modified: ['#7a5200', '#fff1cf'],
  removed: ['#9b1c2a', '#fde4e7'], mixed: ['#44506b', '#eef1f7'],
};

function labels_() {
  return LABELS[setting_('SUMMARY_LANGUAGE').toLowerCase()] || LABELS.english;
}

function aiSummary_(digest, isTest) {
  const key = setting_('GEMINI_API_KEY');
  if (!key) return { html: '', text: '', status: 'not configured' };
  if (!digest.count) return { html: '', text: '', status: 'no changes' };
  try {
    const r = askGemini_(key, prompt_(digest));
    return renderSummary_(r.out, 'ok (' + r.model + ')');
  } catch (e) {
    Logger.log('AI summary failed: %s', e.message);
    const L = labels_();
    const why = isTest ? ' [Test only, reason: ' + e.message.slice(0, 300) + ']' : '';
    return {
      html: '<div style="padding:10px 14px;margin-bottom:14px;background:#f6f7fb;border:1px solid #e5e8f0;' +
        'border-radius:8px;font-size:13px;color:#676d80">' + esc_(L.failed + why) + '</div>',
      text: L.failed + why,
      status: 'failed (' + e.message + ')',
    };
  }
}

function prompt_(digest) {
  const facts = digest.changes.map((c, i) => [
    '#' + (i + 1) + ' ' + c.platform + ' · ' + c.document + ' · ' + c.date + (c.major ? ' · MAJOR' : '') +
      (c.topics.length ? ' · topics: ' + c.topics.join(', ') : ''),
    c.statements.map((s) => '  ' + s).join('\n') || '  (wording or layout edits only)',
    c.more_statements ? '  (+' + c.more_statements + ' further edits not listed)' : '',
  ].filter(Boolean).join('\n')).join('\n\n');
  const announced = digest.announcements.length ? '\n\nAnnounced updates:\n' + digest.announcements.join('\n') : '';
  return [
    'You write the opening of a weekly email for policy analysts at a Brussels public affairs consultancy.',
    'The email reports changes detected this week in the terms and policies of technology platforms.',
    'Each statement below starts with Added, Modified or Removed and quotes the old and new text.',
    '',
    'Rules:',
    '- Use only the facts below. Do not guess motives, consequences, dates or numbers that are not stated.',
    '- One bullet per change, or per group of closely related changes (for example the same edit on Facebook and Instagram).',
    '- Major changes first. At most 6 bullets. Each bullet: at most 45 words, plain words, say concretely what the new or old text says.',
    '- "action" is added, modified or removed when the bullet describes one kind of edit, otherwise mixed.',
    '- "headline": one sentence, at most 25 words, on the most important development of the week.',
    '- Write the headline and the bullet text in ' + setting_('SUMMARY_LANGUAGE') + '. No legal advice, no marketing tone, no markdown.',
    '',
    'Answer with JSON only, in this shape:',
    '{"headline": "...", "bullets": [{"action": "added|modified|removed|mixed", "major": true, "platform": "...", "document": "...", "text": "..."}]}',
    '',
    'Changes this week:',
    facts + announced,
  ].join('\n');
}

const SCHEMA = {
  type: 'OBJECT',
  properties: {
    headline: { type: 'STRING' },
    bullets: {
      type: 'ARRAY',
      items: {
        type: 'OBJECT',
        properties: {
          action: { type: 'STRING', enum: ['added', 'modified', 'removed', 'mixed'] },
          major: { type: 'BOOLEAN' },
          platform: { type: 'STRING' },
          document: { type: 'STRING' },
          text: { type: 'STRING' },
        },
        required: ['action', 'major', 'platform', 'document', 'text'],
      },
    },
  },
  required: ['headline', 'bullets'],
};

/** Tries the configured model, then the current Flash models available to this key. */
function askGemini_(key, prompt) {
  const tried = [];
  let models = [setting_('GEMINI_MODEL')];
  let listed = false;
  const errors = [];
  while (models.length && tried.length < 4) {
    const model = models.shift();
    if (tried.indexOf(model) >= 0) continue;
    tried.push(model);
    const r = callModel_(key, model, prompt);
    if (r.out) return { out: r.out, model: model };
    errors.push(model + ': ' + r.error);
    Logger.log('Gemini %s failed: %s', model, r.error);
    if (r.fatal) break;
    if (!listed) {
      listed = true;
      try { models = models.concat(flashModels_(key)); } catch (e) { errors.push(e.message); }
    }
  }
  throw new Error(errors.join(' | ') || 'no Gemini model answered');
}

/** One model: with the JSON schema, then without it if the schema is refused; one retry when busy. */
function callModel_(key, model, prompt) {
  let useSchema = true;
  for (let attempt = 1; attempt <= 3; attempt++) {
    const config = { temperature: 0.2, responseMimeType: 'application/json' };
    if (useSchema) config.responseSchema = SCHEMA;
    const res = UrlFetchApp.fetch(API + 'models/' + encodeURIComponent(model) + ':generateContent', {
      method: 'post',
      contentType: 'application/json',
      headers: { 'x-goog-api-key': key },
      payload: JSON.stringify({ contents: [{ role: 'user', parts: [{ text: prompt }] }], generationConfig: config }),
      muteHttpExceptions: true,
    });
    const code = res.getResponseCode();
    const body = res.getContentText();
    let message = body.slice(0, 300);
    try { message = JSON.parse(body).error.message || message; } catch (e) { /* not JSON */ }
    if (code === 200) {
      try {
        return { out: parseAnswer_(body) };
      } catch (e) {
        if (attempt < 2) continue;
        return { error: 'unreadable answer (' + e.message + ')' };
      }
    }
    if (code === 400 && useSchema && /schema|enum|response_?schema|generation_?config/i.test(message)) {
      useSchema = false;                                 // older or newer models may refuse the schema
      continue;
    }
    if (code === 401 || code === 403 || (code === 400 && /api key/i.test(message))) {
      return { error: 'the API key was refused (HTTP ' + code + '): ' + message, fatal: true };
    }
    if ((code === 429 || code >= 500) && attempt === 1 && !/limit: 0|free_tier/i.test(message)) {
      Utilities.sleep(15000);                            // busy: wait once, then try another model
      continue;
    }
    return { error: 'HTTP ' + code + ': ' + message };
  }
  return { error: 'no answer' };
}

function parseAnswer_(body) {
  const data = JSON.parse(body);
  const cand = (data.candidates || [])[0];
  if (!cand) throw new Error('no candidates' + (data.promptFeedback ? ' (' + JSON.stringify(data.promptFeedback) + ')' : ''));
  const parts = (cand.content || {}).parts || [];
  const text = parts.filter((p) => p.text && !p.thought).map((p) => p.text).join('')
    .replace(/^\s*```(json)?/i, '').replace(/```\s*$/, '');
  const out = JSON.parse(text);
  if (!out.headline || !Array.isArray(out.bullets) || !out.bullets.length) throw new Error('empty answer');
  return out;
}

/** Flash models this key can use, newest stable first, then previews, then Flash-Lite. */
function flashModels_(key) {
  const res = UrlFetchApp.fetch(API + 'models?pageSize=1000', {
    headers: { 'x-goog-api-key': key }, muteHttpExceptions: true,
  });
  if (res.getResponseCode() !== 200) throw new Error('cannot list Gemini models (HTTP ' + res.getResponseCode() + ')');
  const version = (name) => Number((name.match(/(\d+(\.\d+)?)/) || [0, 0])[1]);
  const names = (JSON.parse(res.getContentText()).models || [])
    .filter((m) => (m.supportedGenerationMethods || []).indexOf('generateContent') >= 0)
    .map((m) => m.name.replace(/^models\//, ''))
    .filter((n) => /flash/.test(n) && !/image|tts|audio|live|thinking|exp/.test(n));
  const rank = (n) => (/lite/.test(n) ? 2 : 0) + (/preview/.test(n) ? 1 : 0);
  return names.sort((a, b) => rank(a) - rank(b) || version(b) - version(a) || a.length - b.length).slice(0, 3);
}

function renderSummary_(out, status) {
  const L = labels_();
  const items = out.bullets.slice(0, 6).map((b) => {
    const action = PILL[b.action] ? b.action : 'mixed';
    const [fg, bg] = PILL[action];
    const major = b.major ? ' <span style="color:#9b1c2a;font-size:12px;font-weight:700">&#9679; ' + esc_(L.major) + '</span>' : '';
    return {
      html: '<div style="margin:0 0 9px;line-height:1.55">' +
        '<span style="display:inline-block;min-width:62px;text-align:center;margin-right:6px;padding:1px 7px;' +
        'border-radius:4px;background:' + bg + ';color:' + fg + ';font-size:11px;font-weight:700;letter-spacing:.04em;' +
        'text-transform:uppercase">' + esc_(L[action]) + '</span>' +
        '<b>' + esc_(b.platform) + ' &middot; ' + esc_(b.document) + '</b>' + major + ': ' + esc_(b.text) + '</div>',
      text: '[' + L[action].toUpperCase() + (b.major ? ', ' + L.major.toUpperCase() : '') + '] ' +
        b.platform + ' · ' + b.document + ': ' + b.text,
    };
  });
  return {
    status: status,
    html: '<div style="padding:14px 16px;margin-bottom:14px;background:#f7f5ff;border:1px solid #e3ddf7;border-radius:8px">' +
      '<div style="font-size:12px;font-weight:700;letter-spacing:.1em;text-transform:uppercase;color:#5b4b9a;margin-bottom:6px">' +
      esc_(L.title) + '</div>' +
      '<div style="font-size:15.5px;font-weight:600;color:#20243a;line-height:1.5;margin-bottom:10px">' + esc_(out.headline) + '</div>' +
      '<div style="font-size:14px;color:#2b3046">' + items.map((i) => i.html).join('') + '</div>' +
      '<div style="font-size:12px;color:#676d80;margin-top:4px">' + esc_(L.note) + '</div></div>',
    text: L.title.toUpperCase() + ' (AI)\n' + out.headline + '\n' + items.map((i) => '- ' + i.text).join('\n') +
      '\n(' + L.note + ')',
  };
}

function esc_(s) {
  return String(s == null ? '' : s)
    .replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}
