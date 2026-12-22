#!/usr/bin/env bash
# Usage: ODOO_URL=http://localhost:8069 API_KEY=xxx ./demo/curl_examples.sh payloads/valid_png.json
# Payload files carry lead_id=1; regenerate with: python3 demo/demo_client.py --write-payloads --lead-id <id>
set -euo pipefail
ODOO_URL="${ODOO_URL:-http://localhost:8069}"
: "${API_KEY:?set API_KEY}"
PAYLOAD="${1:-$(dirname "$0")/payloads/valid_png.json}"
curl -sS -X POST "$ODOO_URL/api/crm/deal/attachment" \
  -H "Authorization: Bearer $API_KEY" \
  -H "Content-Type: application/json" \
  --data-binary "@$PAYLOAD" \
  -w '\nHTTP %{http_code}\n'
