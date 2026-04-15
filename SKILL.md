---
name: hubspot-activity-tracker
description: Use when tracking contact owner activity in HubSpot, reviewing notes/calls/WhatsApp logs for action items, generating hourly activity reports, or creating follow-up reminders. Triggers on "track activity", "check owners", "action items", "daily review", "who hasn't logged", "missed follow-ups".
metadata: {"clawdbot":{"emoji":"📋","requires":{"bins":["curl","jq"],"env":["HUBSPOT_ACCESS_TOKEN"]},"primaryEnv":"HUBSPOT_ACCESS_TOKEN"}}
---

# HubSpot Activity Tracker

Track contact owner activity, extract action items from notes/calls/WhatsApp logs, and alert on missed follow-ups.

## Business Context

Sales reps (contact owners) work on HubSpot contacts — calling leads, logging calls, logging WhatsApp messages, and updating the Contact Engagement Stage.

**What this skill enables:**
1. Hourly activity tracking per owner during business hours
2. Daily action item review
3. Messaging alerts when follow-ups are missed

## Setup

### 1. Environment

Set `HUBSPOT_ACCESS_TOKEN` in your environment or in `~/.openclaw/.env`:
```
HUBSPOT_ACCESS_TOKEN=pat-na1-xxxxxxxx
```

### 2. Owner Directory

Create your own owner directory by fetching from HubSpot:
```bash
curl -s -H "Authorization: Bearer $HUBSPOT_ACCESS_TOKEN" \
  "https://api.hubapi.com/crm/v3/owners" | jq '.results[] | {id, email, firstName, lastName}'
```

Then populate the `OWNERS` dict in `scripts/fetch_hubspot_daily.py` with your team's details:
```python
OWNERS = {
    "OWNER_ID_1": {"name": "Jane Doe", "email": "jane@yourcompany.com", "phone": "+1234567890", "group": "WA_GROUP_JID_OR_NULL"},
    "OWNER_ID_2": {"name": "John Smith", "email": "john@yourcompany.com", "phone": "+0987654321", "group": None},
    # Add all your sales reps here
}
```

### 3. WhatsApp Groups (Optional)

If using OpenClaw for WhatsApp alerts, create a dedicated tracker group per rep and map the group JID in the `OWNERS` dict. Send messages via:
```bash
openclaw message send --channel whatsapp --target "GROUP_JID" --message "Your message"
```

## Portal & API Details

- **API Base:** `https://api.hubapi.com`
- **Auth:** `Authorization: Bearer $HUBSPOT_ACCESS_TOKEN`
- **Timezone:** Configure to your local timezone (script defaults to IST UTC+5:30 — update the `IST` variable)
- **Rate limit:** 100 requests per 10 seconds

## Contact Engagement Stages

Customize these to match your HubSpot portal's engagement stages:

| Stage | Internal Value | Meaning |
|-------|---------------|---------|
| RCB | `rcb_requested_callback` | Requested callback — HAS a scheduled follow-up |
| DNP | `dnp_did_not_pick` | Did not pick up — needs retry |
| Ghosted | `ghosted` | No response after multiple attempts |
| NI | `ni_not_interested` | Not interested |
| Connected | `counselled` | Had a detailed conversation / Connected call |
| Payment Prospect | `payment_prospect` | Interested, discussing payment |
| Deal Won | `deal_won` | Converted |
| Disqualified | `disqualified` | Not a fit |

**Key stages requiring follow-up:** RCB, DNP, Connected, Payment Prospect

## Call Disposition (Outcome) Mapping

Connection % is based on `hs_call_disposition`, NOT `hs_call_status`. Status is almost always COMPLETED — disposition tells the real outcome.

| Disposition UUID | Label |
|-----------------|-------|
| `f240bbac-87c9-4f6e-bf70-924b57d47db7` | Connected |
| `73a0d17f-1163-4015-bdd5-ec830791da20` | No Answer |
| `9d9162e7-6cf3-4944-bf63-4dff82258764` | Busy |
| `a4c4c377-d246-4b32-a13b-75a56a4cd0ff` | Left live message |
| `b2cf5968-551e-4856-9783-52b3da59a7d0` | Left voicemail |
| `17b47fee-58de-441e-a44c-c6300d46f273` | Wrong number |

**Connection % = Connected calls / Total calls x 100**

> **Note:** These disposition UUIDs are standard HubSpot defaults. If your portal uses custom dispositions, update the mapping in `scripts/fetch_hubspot_daily.py`.

Always fetch `hs_call_disposition` in call queries. Use the UUID mapping above to resolve labels.

## Reading Activities — The Three Data Sources

### 1. Notes (object type: `notes`)

Notes are manually written by owners. **This is where action items live** — owners write things like "RCB at 7 PM tomorrow", "connect back Monday", "will call after lunch".

```bash
curl -s -X POST -H "Authorization: Bearer $HUBSPOT_ACCESS_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "filterGroups": [{
      "filters": [{
        "propertyName": "hs_timestamp",
        "operator": "GTE",
        "value": "'$(date -u -v-1d +%s)000'"
      }, {
        "propertyName": "hubspot_owner_id",
        "operator": "EQ",
        "value": "OWNER_ID"
      }]
    }],
    "properties": ["hs_note_body", "hs_timestamp", "hubspot_owner_id", "hs_body_preview"],
    "sorts": [{"propertyName": "hs_timestamp", "direction": "DESCENDING"}],
    "limit": 100
  }' \
  "https://api.hubapi.com/crm/v3/objects/notes/search" | jq
```

**Get associated contact for a note:**
```bash
curl -s -H "Authorization: Bearer $HUBSPOT_ACCESS_TOKEN" \
  "https://api.hubapi.com/crm/v4/objects/notes/{noteId}/associations/contacts" | jq
```

### 2. Calls (object type: `calls`)

Logged calls with body text containing call summaries and next steps.

```bash
curl -s -X POST -H "Authorization: Bearer $HUBSPOT_ACCESS_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "filterGroups": [{
      "filters": [{
        "propertyName": "hs_timestamp",
        "operator": "GTE",
        "value": "'$(date -u -v-1d +%s)000'"
      }, {
        "propertyName": "hubspot_owner_id",
        "operator": "EQ",
        "value": "OWNER_ID"
      }]
    }],
    "properties": ["hs_call_title", "hs_call_body", "hs_call_direction", "hs_call_duration", "hs_call_status", "hs_timestamp", "hubspot_owner_id"],
    "sorts": [{"propertyName": "hs_timestamp", "direction": "DESCENDING"}],
    "limit": 100
  }' \
  "https://api.hubapi.com/crm/v3/objects/calls/search" | jq
```

**Get associated contact for a call (type 194):**
```bash
curl -s -H "Authorization: Bearer $HUBSPOT_ACCESS_TOKEN" \
  "https://api.hubapi.com/crm/v4/objects/calls/{callId}/associations/contacts" | jq
```

### 3. WhatsApp / Communications (object type: `communications`)

Logged WhatsApp messages. Channel type is `WHATS_APP`.

```bash
curl -s -X POST -H "Authorization: Bearer $HUBSPOT_ACCESS_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "filterGroups": [{
      "filters": [{
        "propertyName": "hs_timestamp",
        "operator": "GTE",
        "value": "'$(date -u -v-1d +%s)000'"
      }, {
        "propertyName": "hubspot_owner_id",
        "operator": "EQ",
        "value": "OWNER_ID"
      }, {
        "propertyName": "hs_communication_channel_type",
        "operator": "EQ",
        "value": "WHATS_APP"
      }]
    }],
    "properties": ["hs_communication_body", "hs_communication_channel_type", "hs_timestamp", "hubspot_owner_id", "hs_body_preview"],
    "sorts": [{"propertyName": "hs_timestamp", "direction": "DESCENDING"}],
    "limit": 100
  }' \
  "https://api.hubapi.com/crm/v3/objects/communications/search" | jq
```

**Get associated contact for a communication:**
```bash
curl -s -H "Authorization: Bearer $HUBSPOT_ACCESS_TOKEN" \
  "https://api.hubapi.com/crm/v4/objects/communications/{commId}/associations/contacts" | jq
```

## Fetching Contact Details

Once you have a contact ID from an association, get their details:
```bash
curl -s -H "Authorization: Bearer $HUBSPOT_ACCESS_TOKEN" \
  "https://api.hubapi.com/crm/v3/objects/contacts/{contactId}?properties=email,firstname,lastname,phone,contact_engagement_stage,lifecyclestage,hubspot_owner_id,notes_last_contacted,notes_last_updated" | jq
```

---

## Workflow 1: Hourly Activity Tracking

**Purpose:** Count activities (calls + notes + WhatsApp logs) per owner in the last hour. Flag owners with zero activity.

**Steps:**

1. Calculate time window: current time minus 1 hour (in Unix ms)
2. For each active owner, search calls, notes, and communications with `hs_timestamp >= window`
3. Count activities per owner
4. Send summary (via WhatsApp or other channel):
   - Owners with activity: count of calls, notes, WhatsApp messages
   - **Owners with ZERO activity — highlight these**

**Efficient approach:** Instead of querying per-owner, query ALL activities in the time window, then group by `hubspot_owner_id`.

```bash
# All calls in last hour
curl -s -X POST -H "Authorization: Bearer $HUBSPOT_ACCESS_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{
    "filterGroups": [{"filters": [{"propertyName": "hs_timestamp", "operator": "GTE", "value": "UNIX_MS_1HR_AGO"}]}],
    "properties": ["hs_call_title", "hs_call_body", "hs_timestamp", "hubspot_owner_id"],
    "sorts": [{"propertyName": "hs_timestamp", "direction": "DESCENDING"}],
    "limit": 100
  }' "https://api.hubapi.com/crm/v3/objects/calls/search"
```

Repeat for notes and communications. **PAGINATE WITH `after` IF >100 RESULTS** — busy owners can easily exceed 100 calls in an hour.

## Workflow 1A: Call Metrics Report (Dials + Connected)

**Purpose:** Report total dials and connected calls per owner for a time period (hourly, daily, etc.). This is different from simple activity tracking — it requires parsing `hs_call_disposition`.

**Steps:**

1. **Fetch ALL calls in the time window** (GTE/LTE on `hs_timestamp`)
2. **CRITICAL: Paginate through ALL pages** — if an owner has 107 calls, you need to fetch pages until `paging.next` is absent
3. For each owner, count:
   - **Total dials:** all calls regardless of status
   - **Connected:** calls where `hs_call_disposition` = Connected UUID
4. Calculate **connection rate:** (connected / total dials) x 100%
5. Format report with:
   - Top performers by total dials
   - Best connection rates
   - Owners with zero connections (red flag)

## Workflow 2: Daily Action Item Review

**Purpose:** Read ALL notes, call logs, and WhatsApp logs from the past 24 hours. Extract action items with dates/times. Build per-owner action item list.

**Steps:**

1. **Fetch all notes** from last 24h (paginate — there can be thousands due to automated booking notes)
2. **Filter out automated notes** — skip notes with body starting with "Topmate Booking Confirmed" or your equivalent automated note prefix
3. **Fetch all calls** from last 24h
4. **Fetch all WhatsApp communications** from last 24h
5. **For each activity**, get the associated contact via `/associations/contacts`
6. **Parse action items** from the text body (see patterns below)
7. **Group by owner** and format the report
8. **Send via WhatsApp** or your preferred channel

### Action Item Patterns to Detect

Scan `hs_note_body`, `hs_call_body`, and `hs_communication_body` for these patterns:

| Pattern | Example | Action |
|---------|---------|--------|
| **RCB / Requested Callback** | "RCB at 7 PM tomorrow", "requested callback at 3 PM" | Follow-up call at specified time |
| **Call back / Connect back** | "will call back after lunch", "connect back Monday" | Follow-up call at inferred time |
| **After X minutes/hours** | "calling after 30 minutes", "will call in 2 hours" | Follow-up relative to note timestamp |
| **Tomorrow / specific day** | "call tomorrow at 4 PM", "connect on Monday" | Follow-up on specified day |
| **Interested / wants info** | "interested in April cohort", "wants pricing details" | Send information |
| **Payment pending** | "will make payment by evening", "checking with family" | Payment follow-up |
| **Send document/link** | "send brochure", "share program details" | Send material |
| **Meeting scheduled** | "demo at 5 PM Thursday" | Calendar event |

**Time resolution rules (customize to your timezone):**
- "after 30 minutes" -> note timestamp + 30 min
- "tomorrow at 7 PM" -> next day 7:00 PM local
- "Monday" -> next Monday, default 10:00 AM local if no time specified
- "after lunch" -> same day 2:00 PM local
- "evening" -> same day 6:00 PM local
- "morning" -> next day 10:00 AM local (if logged after working hours)

### Report Format

```
DAILY ACTION ITEM REPORT — {date}

{Owner Name} ({owner email})
-------------------------------
1. RCB: {Contact Name} — call back at 7:00 PM today
   Source: Call log at 11:30 AM — "He mentioned calling after 30 minutes for confirmation"
2. Follow-up: {Contact Name} — send pricing details
   Source: Note at 2:15 PM — "interested in April cohort, wants pricing"
3. OVERDUE: {Contact Name} — was supposed to call back at 3 PM yesterday
   Source: Note at 2:00 PM yesterday

{Next Owner Name}
-------------------------------
...

Summary:
- Total action items: X
- Overdue: X
- Due today: X
- Due tomorrow: X
```

## Workflow 3: Missed Follow-up Alerts

**Purpose:** When a scheduled follow-up time passes and no new call/WhatsApp is logged for that contact, send an alert.

**Steps:**

1. Maintain list of pending action items with deadlines (from Workflow 2)
2. At each hourly check (Workflow 1), look for action items whose deadline has passed
3. For each overdue item, check if the owner logged ANY activity for that specific contact since the deadline:
   - Search calls with `hubspot_owner_id = owner` AND `hs_timestamp >= deadline_unix_ms`
   - Search communications with same filter
4. If NO activity found -> send alert:

```
MISSED FOLLOW-UP ALERT

Owner: {name}
Contact: {contact name} ({phone})
Was supposed to: Call back at 7:00 PM
Source: Call log from 11:30 AM — "calling after 30 minutes"
Time overdue: 2h 15m

No call or WhatsApp logged since deadline.
```

## HTML Stripping (CRITICAL)

Call bodies (`hs_call_body`) and communication bodies (`hs_communication_body`) contain HTML from HubSpot and CTI integrations. You MUST strip HTML before displaying or parsing.

**Strip HTML before any processing:**
```bash
# Using sed to strip HTML tags
echo "$body" | sed 's/<[^>]*>//g; s/&nbsp;/ /g; s/&amp;/\&/g; s/&lt;/</g; s/&gt;/>/g; s/&#[0-9]*;//g' | tr -s ' '
```

**Common HTML patterns in call logs (from CTI integrations like Exotel):**
- `<strong>From : </strong> +1234567890 <br>` -> strip to "From: +1234567890"
- `<strong>Call Status : </strong> Completed<br>` -> strip to "Call Status: Completed"
- `<div style="" dir="auto"><p style="margin:0;">rcb at 7pm</p></div>` -> strip to "rcb at 7pm"

**Use `hs_body_preview` for display** — it's already clean text. Use full body (`hs_call_body`/`hs_note_body`) only for deep parsing when preview is truncated.

## Action Item Categorization (Priority-Based)

When displaying action items, categorize them by urgency:

### HIGH PRIORITY — Has specific time/date
These have an explicit callback time. Show the **parsed deadline** prominently.
- "RCB at 7 PM" -> **Deadline: 7:00 PM today**
- "call back tomorrow at 4pm" -> **Deadline: 4:00 PM tomorrow**
- "calling after 30 minutes" -> **Deadline: {note_time + 30min}**
- "connect on Monday" -> **Deadline: Monday 10:00 AM**

### MEDIUM PRIORITY — Has vague time reference
- "will call back after lunch" -> **Deadline: ~2:00 PM**
- "connect back later" -> **Deadline: same day, within 2-3 hours**
- "by evening" -> **Deadline: ~6:00 PM**
- "in a meeting, rcb" -> **Deadline: within 1-2 hours of note time**

### LOW PRIORITY — Action needed but no deadline
- "interested in April cohort" -> Send info
- "wants pricing details" -> Send material
- "checking with family" -> Follow up next day
- "DNP" / "Not Answering" -> Retry call

## Filtering Automated Content

**Skip these when extracting action items:**
- Notes with automated prefixes (e.g., booking confirmation notes) — these are system-generated
- Notes with `hubspot_owner_id = null` — system-generated
- CTI raw call metadata lines (From/To/Call Status/Display Number/Recording) — these are auto-logged by the CTI, not written by the owner. Only extract action items from the **owner-written portion** of call bodies.
- Communications that are outbound sales templates (identical boilerplate sent to multiple contacts within the same hour)

**How to identify owner-written vs auto-logged call bodies:**
- **Auto-logged (CTI):** Contains `<strong>From : </strong>` or `<strong>Call Status : </strong>` — this is CTI metadata. No action items here unless there's additional text.
- **Owner-written:** Plain text or `<div><p>` wrapped text like "rcb at 7pm", "in a meeting, rcb", "DNP", "followup call : DNP", "Call back tomorrow at 4pm"
- **Mixed:** Some calls have BOTH CTI metadata AND owner notes. Extract action items only from the owner-written portion.

## Pagination (CRITICAL)

**HubSpot search returns max 100 results per page.** For busy owners with >100 calls/notes/activities in a time window, YOU MUST PAGINATE or you'll undercount.

**MANDATORY: Use Python with requests library for ALL HubSpot queries that need pagination.** Do NOT use bash/curl loops — they are error-prone and fail to properly accumulate results across pages.

**Python pagination template (REQUIRED):**

```python
import requests
import json

def fetch_all_activities(api_url, token, filters, properties):
    """Fetch ALL pages from HubSpot search API."""
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json"
    }

    payload = {
        "filterGroups": filters,
        "properties": properties,
        "sorts": [{"propertyName": "hs_timestamp", "direction": "ASCENDING"}],
        "limit": 100
    }

    all_results = []
    after = None

    while True:
        if after:
            payload["after"] = after

        response = requests.post(api_url, headers=headers, json=payload)
        data = response.json()

        all_results.extend(data.get("results", []))

        # Check for next page
        after = data.get("paging", {}).get("next", {}).get("after")
        if not after:
            break

    return all_results
```

**When to paginate:**
- **ALWAYS** when fetching calls, notes, or communications for activity reports
- **ALWAYS** when counting total dials or connected calls
- Even if you "think" there won't be >100 results — someone might have a busy day

## Search Operators Reference

| Operator | Use For |
|----------|---------|
| `GTE` | Timestamp >= (activities after a time) |
| `LTE` | Timestamp <= (activities before a time) |
| `EQ` | Exact match (owner ID, channel type) |
| `CONTAINS_TOKEN` | Text search in bodies |
| `HAS_PROPERTY` | Property is not empty |

## Cron Schedule Setup

For automated recurring checks, configure in `~/.openclaw/openclaw.json`:

```json5
{
  cron: {
    enabled: true,
    jobs: [
      {
        name: "hourly-activity-check",
        // Adjust schedule to your business hours in UTC
        schedule: "30 7-16 * * 1-6",  // e.g., 12:30 PM - 10:00 PM IST (UTC: 7:00-16:30), Mon-Sat
        message: "Run hourly activity tracking. Check all owner activity in the last hour. Send summary. Highlight owners with zero activity."
      },
      {
        name: "daily-action-review",
        schedule: "30 6 * * 1-6",  // e.g., 12:00 PM IST (UTC 6:30), Mon-Sat
        message: "Run daily action item review. Go through all notes, calls, and WhatsApp logs from the last 24 hours. Extract all action items with deadlines. Send full report grouped by owner."
      }
    ]
  }
}
```

## CRITICAL: Timezone Handling

**ALL times MUST be displayed in your configured timezone.** Never display raw UTC times to users.

HubSpot API returns `hs_timestamp` as **UTC Unix milliseconds**. You MUST convert every timestamp before displaying:

**Conversion example (IST — update offset for your timezone):**
```bash
python3 -c "from datetime import datetime,timezone,timedelta; tz=timezone(timedelta(hours=5,minutes=30)); print(datetime.fromtimestamp(UNIX_MS/1000,tz=tz).strftime('%d/%m/%Y %I:%M %p'))"
```

**NEVER manually calculate Unix timestamps. Always use python datetime with your timezone.**

**In reports:** Always suffix times with your timezone abbreviation. Example: "Logged at 2:15 PM IST" not "Logged at 2:15 PM".

## CRITICAL: No Hallucination

**ONLY include data you actually received from HubSpot API responses.** Never fabricate, infer, or guess.

Rules:
- Every contact name, owner name, call body, and note body in your report MUST come from an actual API response
- If an owner had 0 calls, 0 notes, 0 communications — report "No activity", do NOT invent entries
- Quote the actual `hs_body_preview` or cleaned `hs_call_body` — do not paraphrase into something that wasn't said
- Every action item must trace back to a real HubSpot object ID
- If pagination is incomplete (you hit rate limits or timeouts), say "partial data" rather than filling gaps with guesses
- When associating a note/call to a contact, use the actual `/associations/contacts` endpoint — do not guess the contact name from the call title alone (call titles can be wrong or auto-generated)

**A shorter accurate report is always better than a longer report with fabricated items.**

## Other Important Notes

- The `hs_call_body` and `hs_communication_body` may contain HTML tags — strip them before parsing
- Note bodies (`hs_note_body`) are plain text or light HTML
- Association type **194** = call-to-contact, use v4 associations API
- When paginating through large result sets, respect the 100 req/10s rate limit
- `hs_body_preview` is a clean text preview — use this for quick scanning, `hs_note_body`/`hs_call_body` for full content
