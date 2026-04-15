# HubSpot Activity Tracker — OpenClaw Skill

An [OpenClaw](https://openclaw.ai) agent skill that tracks sales rep activity in HubSpot — calls, notes, and WhatsApp logs — and delivers actionable reports directly into your team's WhatsApp channel.

## What it does

- **Hourly activity tracking** — monitors calls, notes, and WhatsApp logs per sales rep during business hours. Flags reps with zero activity.
- **Daily action item extraction** — parses note/call bodies for follow-up patterns (RCB, callbacks, payment prospects) and builds a prioritized action list per rep.
- **Missed follow-up alerts** — detects when a scheduled callback time passes with no logged activity and sends an alert.
- **Call metrics** — total dials, connected calls, connection %, talktime per rep with full pagination support.

## How it works

```
Rep asks a question in WhatsApp
        ↓
OpenClaw routes to the right skill
        ↓
Skill queries HubSpot API (calls, notes, communications)
        ↓
Filters, ranks, and formats the response
        ↓
Posts answer back in WhatsApp
```

No dashboards. No exports. The agent lives where the work happens.

## Setup

### Prerequisites

- [OpenClaw](https://openclaw.ai) installed and running with WhatsApp channel connected
- HubSpot account with API access (Private App token)
- Python 3.10+ with `requests` library

### 1. Install the skill

Copy the `SKILL.md` file and `scripts/` folder into your OpenClaw skills directory:

```bash
cp -r . ~/.agents/skills/hubspot-activity-tracker/
# or
cp -r . ~/.openclaw/workspace/skills/hubspot-activity-tracker/
```

### 2. Set your HubSpot token

```bash
export HUBSPOT_ACCESS_TOKEN="pat-na1-your-token-here"
# or add to ~/.openclaw/.env
echo "HUBSPOT_ACCESS_TOKEN=pat-na1-your-token-here" >> ~/.openclaw/.env
```

### 3. Configure your team

Fetch your HubSpot owner IDs:

```bash
curl -s -H "Authorization: Bearer $HUBSPOT_ACCESS_TOKEN" \
  "https://api.hubapi.com/crm/v3/owners" | jq '.results[] | {id, email, firstName, lastName}'
```

Then populate the `OWNERS` dict in `scripts/fetch_hubspot_daily.py` with your team's details.

### 4. Set your timezone

Update `LOCAL_TZ` and `TZ_LABEL` in `scripts/fetch_hubspot_daily.py` (defaults to IST):

```python
LOCAL_TZ = timezone(timedelta(hours=5, minutes=30))  # Change to your offset
TZ_LABEL = "IST"  # Change to your timezone label
```

### 5. (Optional) Schedule automated reports

Add cron jobs to `~/.openclaw/openclaw.json`:

```json5
{
  cron: {
    enabled: true,
    jobs: [
      {
        name: "hourly-activity-check",
        schedule: "30 7-16 * * 1-6",  // Adjust to your business hours in UTC
        message: "Run hourly activity tracking. Highlight owners with zero activity."
      },
      {
        name: "daily-action-review",
        schedule: "30 6 * * 1-6",  // Adjust to your preferred review time in UTC
        message: "Run daily action item review. Extract all action items with deadlines."
      }
    ]
  }
}
```

## Usage

### Standalone script

```bash
# Yesterday's data
python3 scripts/fetch_hubspot_daily.py

# Specific date
python3 scripts/fetch_hubspot_daily.py --date 2026-04-07

# Today so far
python3 scripts/fetch_hubspot_daily.py --today

# With contact name resolution (slower, more API calls)
python3 scripts/fetch_hubspot_daily.py --resolve-contacts

# Save to file
python3 scripts/fetch_hubspot_daily.py --output report.json
```

### Via OpenClaw agent

Once the skill is installed, your agent can respond to natural language queries in WhatsApp:

- "What did the team do today?"
- "Follow-ups from last week that need closing"
- "Who hasn't logged any calls in the last 2 hours?"
- "Show me call metrics for this week"

## File structure

```
├── SKILL.md                        # Agent skill definition
├── scripts/
│   └── fetch_hubspot_daily.py      # Deterministic data fetcher
└── README.md
```

## Key design decisions

- **Pagination is mandatory** — HubSpot search caps at 100 results per page. The script always paginates to avoid undercounting.
- **Disposition over status** — Connection % uses `hs_call_disposition` UUIDs, not `hs_call_status` (which is almost always "COMPLETED").
- **HTML stripping** — Call bodies from CTI integrations contain HTML. All bodies are stripped before display or parsing.
- **No hallucination guardrail** — The skill explicitly instructs the agent to only report data from actual API responses, never fabricate entries.

## License

MIT
