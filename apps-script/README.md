# Weekly email from a Google account (Apps Script)

Every Monday morning this Google Apps Script sends the TermRadar digest **from your own Google account**, with a short summary written by Gemini at the top and, below it, every change labelled *Added*, *Modified* or *Removed*.

```
GitHub workflow (twice a day)          Apps Script (Mondays, 9 to 10, Brussels time)
scripts/digest.py json  ──►  site/data/digest.json  ──►  Gemini summary  ──►  email from your account
```

The script runs on Google's servers in your account. It can send email as you but cannot read your mailbox. Passwords and recipients stay in your Google account and never go to GitHub. If Gemini fails, the email is sent anyway without the summary. If the data is more than 3 days old, the email starts with a warning.

## Setup (about 10 minutes, once)

1. **Gemini API key.** Open https://aistudio.google.com/apikey, sign in and choose *Create API key*. The free tier is enough (one request a week). Only public terms texts are sent to Gemini.
2. **Create the script.** Open https://script.google.com with the account that should send the email, *New project*, rename it `TermRadar weekly email`.
3. **Paste the code.** Replace everything in `Code.gs` with the content of [`Code.gs`](Code.gs) from this folder. Save (Ctrl+S).
4. **Settings.** Project Settings (gear icon) › *Script properties* › *Add script property*:

   | Property | Value | Required |
   |---|---|---|
   | `GEMINI_API_KEY` | the key from step 1 | yes (without it, no AI summary) |
   | `MAIL_TO` | recipients separated by commas, sent in BCC | yes |
   | `SUMMARY_LANGUAGE` | `English` (default), `Italian` or `French` | no |
   | `SEND_HOUR` | hour of sending, Brussels time (default `9`) | no |
   | `SENDER_NAME` | name shown as sender (default `TermRadar`) | no |
   | `GEMINI_MODEL` | Gemini model (default `gemini-flash-latest`, falls back to the current Flash model) | no |

5. **Test.** In the editor choose the function `sendTestToMe` and press *Run*. The first time Google asks for permissions (send email as you, connect to an external service, manage triggers): *Review permissions* › choose the account › *Allow*. The test email arrives only to you, with `[Test]` in the subject.
6. **Schedule.** Choose the function `setup` and press *Run*. The clock icon (*Triggers*) now shows `sendWeeklyDigest`, weekly, Monday.

Run `setup` again after changing `SEND_HOUR`. To stop the emails, delete the trigger.

## When something goes wrong

| Symptom | What to do |
|---|---|
| Google emails you "Summary of failures for Google Apps Script" | Open the script › *Executions* and read the error. "Could not download … digest.json": the site is down or the workflow has not run yet. "MAIL_TO is empty": add the property. |
| Email arrives with "The AI summary could not be written this week" | Gemini was unavailable or the key is no longer valid. Check *Executions* for the message; create a new key if needed. |
| Email starts with "the data was last updated N days ago" | The GitHub workflow stopped: repository › Actions. |

## Handover

The script belongs to the Google account that created it and stops if that account is closed. Before leaving, the new owner repeats the setup in their own account (or in a shared mailbox), with their own Gemini key. Nothing changes on GitHub.

The repository workflow can also send the same email without AI through a dedicated Gmail account (secrets `SMTP_USER`, `SMTP_PASSWORD`, `MAIL_TO`, see the main README). Use one of the two, not both, or recipients get two emails.
