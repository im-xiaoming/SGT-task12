{
    "name": "CRM Deal Attachment API",
    "summary": "REST endpoint to upload base64 screenshots from external apps into CRM Deals",
    "version": "19.0.1.0.0",
    "category": "Sales/CRM",
    "license": "LGPL-3",
    "depends": ["crm"],
    "data": [
        "data/ir_config_parameter.xml",
    ],
    "external_dependencies": {"python": ["PIL"]},
    "installable": True,
    "application": False,
}
