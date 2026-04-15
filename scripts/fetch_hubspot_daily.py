#!/usr/bin/env python3
"""
Deterministic HubSpot Daily Data Fetcher
Fetches ALL calls, notes, and WhatsApp logs for a given date (default: yesterday)
Outputs structured JSON grouped by owner.

Usage:
  python3 fetch_hubspot_daily.py                  # yesterday
  python3 fetch_hubspot_daily.py --date 2026-04-07 # specific date
  python3 fetch_hubspot_daily.py --today           # today so far
"""

import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone

try:
    import requests
except ImportError:
    print("ERROR: 'requests' not installed. Run: pip3 install requests", file=sys.stderr)
    sys.exit(1)

# --- CONFIGURATION ---
# Set your timezone offset here (default: IST = UTC+5:30)
LOCAL_TZ = timezone(timedelta(hours=5, minutes=30))
TZ_LABEL = "IST"

API_BASE = "https://api.hubapi.com"

# --- Owner Directory ---
# Populate this with your team's HubSpot owner details.
# Fetch owner IDs via:
#   curl -s -H "Authorization: Bearer $HUBSPOT_ACCESS_TOKEN" \
#     "https://api.hubapi.com/crm/v3/owners" | jq '.results[] | {id, email, firstName, lastName}'
#
# Format:
#   "OWNER_ID": {"name": "Full Name", "email": "user@company.com", "phone": "+1234567890", "group": "WA_GROUP_JID_OR_None"}
OWNERS = {
    # Example entries (replace with your actual team):
    # "12345678": {"name": "Jane Doe", "email": "jane@yourcompany.com", "phone": "+1234567890", "group": "120363400000000000@g.us"},
    # "87654321": {"name": "John Smith", "email": "john@yourcompany.com", "phone": "+0987654321", "group": None},
}

# --- Call Disposition Mapping ---
# These are standard HubSpot disposition UUIDs. Update if your portal uses custom dispositions.
DISPOSITION_MAP = {
    "f240bbac-87c9-4f6e-bf70-924b57d47db7": "Connected",
    "73a0d17f-1163-4015-bdd5-ec830791da20": "No Answer",
    "9d9162e7-6cf3-4944-bf63-4dff82258764": "Busy",
    "a4c4c377-d246-4b32-a13b-75a56a4cd0ff": "Left live message",
    "b2cf5968-551e-4856-9783-52b3da59a7d0": "Left voicemail",
    "17b47fee-58de-441e-a44c-c6300d46f273": "Wrong number",
}

# --- Automated note prefixes to filter out ---
# Notes starting with these strings are system-generated and will be skipped.
AUTOMATED_NOTE_PREFIXES = [
    "Topmate Booking Confirmed",
    # Add your own automated note prefixes here
]


def strip_html(text):
    if not text:
        return ""
    text = re.sub(r'<[^>]+>', ' ', text)
    text = re.sub(r'&nbsp;', ' ', text)
    text = re.sub(r'&amp;', '&', text)
    text = re.sub(r'&lt;', '<', text)
    text = re.sub(r'&gt;', '>', text)
    text = re.sub(r'&#\d+;', '', text)
    return re.sub(r'\s+', ' ', text).strip()


def ts_to_local(ts_str):
    """Convert HubSpot timestamp (ISO or Unix ms) to local datetime string."""
    try:
        if ts_str.isdigit():
            dt = datetime.fromtimestamp(int(ts_str) / 1000, tz=LOCAL_TZ)
        else:
            dt = datetime.fromisoformat(ts_str.replace('Z', '+00:00')).astimezone(LOCAL_TZ)
        return dt.strftime(f"%d/%m/%Y %I:%M %p {TZ_LABEL}")
    except Exception:
        return ts_str


def fetch_all(token, url, filters, properties):
    """Paginate through ALL results from HubSpot search API."""
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    payload = {
        "filterGroups": filters,
        "properties": properties,
        "sorts": [{"propertyName": "hs_timestamp", "direction": "ASCENDING"}],
        "limit": 100,
    }
    all_results = []
    after = None
    pages = 0
    while True:
        if after:
            payload["after"] = after
        resp = requests.post(url, headers=headers, json=payload, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        all_results.extend(data.get("results", []))
        pages += 1
        after = data.get("paging", {}).get("next", {}).get("after")
        if not after:
            break
    return all_results, data.get("total", len(all_results))


def batch_get_associations(token, object_type, object_ids):
    """Batch get associated contact IDs. Returns {object_id: contact_id}."""
    url = f"{API_BASE}/crm/v4/associations/{object_type}/contacts/batch/read"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    result = {}
    # HubSpot batch limit is 100 per request
    for i in range(0, len(object_ids), 100):
        batch = object_ids[i:i+100]
        payload = {"inputs": [{"id": oid} for oid in batch]}
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=30)
            data = resp.json()
            for item in data.get("results", []):
                from_id = str(item.get("from", {}).get("id", ""))
                to_list = item.get("to", [])
                if from_id and to_list:
                    result[from_id] = str(to_list[0].get("toObjectId", ""))
        except Exception:
            pass
    return result


def batch_get_contacts(token, contact_ids):
    """Batch fetch contact details. Returns {contact_id: {name, phone, email, stage}}."""
    url = f"{API_BASE}/crm/v3/objects/contacts/batch/read"
    headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}
    result = {}
    unique_ids = list(set(cid for cid in contact_ids if cid))
    for i in range(0, len(unique_ids), 100):
        batch = unique_ids[i:i+100]
        payload = {
            "inputs": [{"id": cid} for cid in batch],
            "properties": ["firstname", "lastname", "phone", "email", "contact_engagement_stage"],
        }
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=30)
            data = resp.json()
            for item in data.get("results", []):
                cid = str(item["id"])
                props = item.get("properties", {})
                name = f"{props.get('firstname', '') or ''} {props.get('lastname', '') or ''}".strip()
                result[cid] = {
                    "id": cid,
                    "name": name or "Unknown",
                    "phone": props.get("phone", ""),
                    "email": props.get("email", ""),
                    "engagement_stage": props.get("contact_engagement_stage", ""),
                }
        except Exception:
            pass
    return result


def is_automated_note(body):
    """Check if a note body matches any automated note prefix."""
    for prefix in AUTOMATED_NOTE_PREFIXES:
        if body.startswith(prefix):
            return True
    return False


def main():
    parser = argparse.ArgumentParser(description="Fetch HubSpot daily activity data")
    parser.add_argument("--date", help="Date in YYYY-MM-DD format (default: yesterday)")
    parser.add_argument("--today", action="store_true", help="Fetch today's data instead of yesterday")
    parser.add_argument("--output", help="Output file path (default: stdout)")
    parser.add_argument("--resolve-contacts", action="store_true", help="Resolve contact names for action items (slower, more API calls)")
    args = parser.parse_args()

    # Load token
    token = os.environ.get("HUBSPOT_ACCESS_TOKEN")
    if not token:
        env_path = os.path.expanduser("~/.openclaw/.env")
        if os.path.exists(env_path):
            with open(env_path) as f:
                for line in f:
                    if line.startswith("HUBSPOT_ACCESS_TOKEN="):
                        token = line.strip().split("=", 1)[1]
    if not token:
        print("ERROR: HUBSPOT_ACCESS_TOKEN not found. Set it in your environment or in ~/.openclaw/.env", file=sys.stderr)
        sys.exit(1)

    if not OWNERS:
        print("WARNING: OWNERS dict is empty. Populate it with your team's HubSpot owner details.", file=sys.stderr)
        print("  Fetch owner IDs: curl -s -H 'Authorization: Bearer $HUBSPOT_ACCESS_TOKEN' 'https://api.hubapi.com/crm/v3/owners'", file=sys.stderr)

    # Compute date range
    now_local = datetime.now(LOCAL_TZ)
    if args.date:
        target_date = datetime.strptime(args.date, "%Y-%m-%d").replace(tzinfo=LOCAL_TZ)
    elif args.today:
        target_date = now_local
    else:
        target_date = now_local - timedelta(days=1)

    start = target_date.replace(hour=0, minute=0, second=0, microsecond=0)
    end = target_date.replace(hour=23, minute=59, second=59, microsecond=0)
    start_ms = str(int(start.timestamp() * 1000))
    end_ms = str(int(end.timestamp() * 1000))
    date_str = target_date.strftime("%Y-%m-%d")

    print(f"Fetching data for {date_str} {TZ_LABEL} ({start_ms} to {end_ms})", file=sys.stderr)

    time_filters = [
        {"propertyName": "hs_timestamp", "operator": "GTE", "value": start_ms},
        {"propertyName": "hs_timestamp", "operator": "LTE", "value": end_ms},
    ]

    # --- Fetch ALL calls ---
    print("Fetching calls...", file=sys.stderr)
    calls, total_calls = fetch_all(
        token,
        f"{API_BASE}/crm/v3/objects/calls/search",
        [{"filters": time_filters}],
        ["hs_call_title", "hs_call_body", "hs_call_status", "hs_call_duration", "hs_call_disposition", "hs_timestamp", "hubspot_owner_id"],
    )
    print(f"  Fetched {len(calls)} calls (API total: {total_calls})", file=sys.stderr)

    # --- Fetch ALL notes (skip automated) ---
    print("Fetching notes...", file=sys.stderr)
    notes_raw, total_notes = fetch_all(
        token,
        f"{API_BASE}/crm/v3/objects/notes/search",
        [{"filters": time_filters}],
        ["hs_note_body", "hs_timestamp", "hubspot_owner_id", "hs_body_preview"],
    )
    # Filter out automated notes
    notes = []
    for n in notes_raw:
        body = n["properties"].get("hs_body_preview", "") or n["properties"].get("hs_note_body", "") or ""
        owner = n["properties"].get("hubspot_owner_id")
        if owner and not is_automated_note(body):
            notes.append(n)
    print(f"  Fetched {len(notes)} manual notes (filtered from {len(notes_raw)}, API total: {total_notes})", file=sys.stderr)

    # --- Fetch ALL WhatsApp communications ---
    print("Fetching WhatsApp communications...", file=sys.stderr)
    wa_filters = time_filters + [{"propertyName": "hs_communication_channel_type", "operator": "EQ", "value": "WHATS_APP"}]
    comms, total_comms = fetch_all(
        token,
        f"{API_BASE}/crm/v3/objects/communications/search",
        [{"filters": wa_filters}],
        ["hs_communication_body", "hs_body_preview", "hs_communication_channel_type", "hs_timestamp", "hubspot_owner_id"],
    )
    print(f"  Fetched {len(comms)} WhatsApp messages (API total: {total_comms})", file=sys.stderr)

    # --- Group by owner ---
    result = {
        "date": date_str,
        "fetched_at": now_local.strftime(f"%Y-%m-%d %H:%M:%S {TZ_LABEL}"),
        "totals": {"calls": len(calls), "notes": len(notes), "whatsapp": len(comms)},
        "owners": {},
    }

    # Initialize all known owners
    for oid, info in OWNERS.items():
        result["owners"][oid] = {
            "name": info["name"],
            "email": info["email"],
            "phone": info["phone"],
            "wa_group": info["group"],
            "calls": {"total": 0, "connected": 0, "no_answer": 0, "busy": 0, "other": 0, "no_outcome": 0, "talktime_ms": 0, "details": []},
            "notes": [],
            "whatsapp": [],
        }

    # Process calls
    for c in calls:
        p = c["properties"]
        oid = p.get("hubspot_owner_id")
        if oid not in result["owners"]:
            continue
        owner = result["owners"][oid]
        owner["calls"]["total"] += 1

        disp = p.get("hs_call_disposition")
        disp_label = DISPOSITION_MAP.get(disp, "No Outcome") if disp else "No Outcome"
        if disp_label == "Connected":
            owner["calls"]["connected"] += 1
        elif disp_label == "No Answer":
            owner["calls"]["no_answer"] += 1
        elif disp_label == "Busy":
            owner["calls"]["busy"] += 1
        elif disp_label == "No Outcome":
            owner["calls"]["no_outcome"] += 1
        else:
            owner["calls"]["other"] += 1

        dur = p.get("hs_call_duration")
        if dur and dur != "null":
            try:
                owner["calls"]["talktime_ms"] += int(dur)
            except ValueError:
                pass

        body = strip_html(p.get("hs_call_body", "") or "")
        owner["calls"]["details"].append({
            "id": c["id"],
            "title": p.get("hs_call_title", ""),
            "body": body[:500],
            "disposition": disp_label,
            "duration_ms": dur,
            "timestamp": ts_to_local(p.get("hs_timestamp", "")),
        })

    # Process notes
    for n in notes:
        p = n["properties"]
        oid = p.get("hubspot_owner_id")
        if oid not in result["owners"]:
            continue
        body = strip_html(p.get("hs_note_body", "") or p.get("hs_body_preview", "") or "")
        result["owners"][oid]["notes"].append({
            "id": n["id"],
            "body": body[:500],
            "timestamp": ts_to_local(p.get("hs_timestamp", "")),
        })

    # Process WhatsApp comms
    for w in comms:
        p = w["properties"]
        oid = p.get("hubspot_owner_id")
        if oid not in result["owners"]:
            continue
        body = strip_html(p.get("hs_body_preview", "") or p.get("hs_communication_body", "") or "")
        result["owners"][oid]["whatsapp"].append({
            "id": w["id"],
            "body": body[:500],
            "timestamp": ts_to_local(p.get("hs_timestamp", "")),
        })

    # Compute connection % per owner
    for oid, owner in result["owners"].items():
        total = owner["calls"]["total"]
        connected = owner["calls"]["connected"]
        owner["calls"]["connection_pct"] = round((connected / total * 100), 1) if total > 0 else 0
        owner["calls"]["talktime_min"] = round(owner["calls"]["talktime_ms"] / 60000, 1)

    # Resolve contacts for action items if requested (BATCH API)
    if args.resolve_contacts:
        print("Resolving contacts (batch API)...", file=sys.stderr)

        # Collect all call IDs and note IDs
        all_call_ids = [c["id"] for c in calls]
        all_note_ids = [n["id"] for n in notes]

        # Batch fetch associations: call->contact, note->contact
        print(f"  Batch associations: {len(all_call_ids)} calls, {len(all_note_ids)} notes...", file=sys.stderr)
        call_contact_map = batch_get_associations(token, "calls", all_call_ids) if all_call_ids else {}
        note_contact_map = batch_get_associations(token, "notes", all_note_ids) if all_note_ids else {}
        print(f"  Found {len(call_contact_map)} call->contact, {len(note_contact_map)} note->contact associations", file=sys.stderr)

        # Collect all unique contact IDs and batch fetch details
        all_contact_ids = list(set(list(call_contact_map.values()) + list(note_contact_map.values())))
        print(f"  Batch fetching {len(all_contact_ids)} unique contacts...", file=sys.stderr)
        contact_details = batch_get_contacts(token, all_contact_ids)
        print(f"  Resolved {len(contact_details)} contacts", file=sys.stderr)

        # Attach contact info to call details and notes
        for oid, owner in result["owners"].items():
            for call in owner["calls"]["details"]:
                contact_id = call_contact_map.get(call["id"])
                if contact_id and contact_id in contact_details:
                    call["contact"] = contact_details[contact_id]
            for note in owner["notes"]:
                contact_id = note_contact_map.get(note["id"])
                if contact_id and contact_id in contact_details:
                    note["contact"] = contact_details[contact_id]

    # Output
    output = json.dumps(result, indent=2, ensure_ascii=False)
    if args.output:
        with open(args.output, "w") as f:
            f.write(output)
        print(f"Output written to {args.output}", file=sys.stderr)
    else:
        print(output)


if __name__ == "__main__":
    main()
