"""Run inside `odoo shell` to create a demo Deal and an API key.

    docker compose run --rm -T odoo odoo shell -d crm_demo --no-http < demo/setup_demo.py
"""
import datetime
import json

user = env.ref("base.user_admin")
lead = env["crm.lead"].create({
    "name": "[DEMO] Deal nhận screenshot từ app ngoài",
    "type": "opportunity",
    "partner_name": "Demo Customer",
    "expected_revenue": 50_000_000,
})
key = env["res.users.apikeys"].with_user(user)._generate(
    None, "Deal attachment API demo", datetime.datetime.now() + datetime.timedelta(days=30)
)
env.cr.commit()
print("DEMO_JSON=" + json.dumps({"lead_id": lead.id, "api_key": key, "user": user.login}))
