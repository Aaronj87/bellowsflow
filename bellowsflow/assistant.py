"""Intelligent Workflow Assistant.

With a configured OpenAI-compatible provider, the assistant asks the
model for a workflow JSON, validates it against the workflow schema, and
returns it as an UNSAVED draft for human review. It never saves and never
runs anything by itself.

Without a provider there is no fake generation: the only offline path is
one clearly labeled canned demo mapping ("triage support tickets" style
descriptions return a bundled template, labeled as a canned demo).
"""
import json
import os
import urllib.request

from .schema import validate_workflow

SYSTEM_PROMPT = (
    "You design workflows for BellowsFlow. Reply with ONLY a JSON object in "
    "this format: {\"format_version\": 1, \"nodes\": [{\"id\": \"n1\", "
    "\"type\": \"manual_trigger\", \"name\": \"Start\", \"config\": {}, "
    "\"position\": {\"x\": 40, \"y\": 40}}], \"edges\": [{\"from_node\": "
    "\"n1\", \"from_port\": \"out\", \"to_node\": \"n2\"}]}. Node types: "
    "manual_trigger, text_input, ai_model, http_request, json_parse, "
    "transform, condition, human_approval, delay, format_output, end. "
    "Reference upstream values like {{node_id.output.field}}. A condition "
    "node has ports 'true' and 'false'; all others use port 'out'. No "
    "cycles. Always start with manual_trigger and finish with end."
)

CANNED_DEMO = [
    (("triage", "support", "ticket"), "Customer Support Classification"),
    (("classify", "support"), "Customer Support Classification"),
    (("draft", "email"), "Email Drafting with Human Approval"),
    (("invoice", "extract"), "Document Information Extraction"),
]


def canned_demo_match(description, template_names):
    text = description.lower()
    for keywords, template_name in CANNED_DEMO:
        if all(k in text for k in keywords) and template_name in template_names:
            return template_name
    return None


def generate(description, provider):
    """provider: {base_url, model, api_key_env}. Returns (definition, meta)."""
    base_url = (provider.get("base_url") or "").rstrip("/")
    model = provider.get("model") or "gpt-4o-mini"
    api_key = ""
    env_name = provider.get("api_key_env")
    if env_name:
        api_key = os.environ.get(env_name, "")
        if not api_key:
            raise ValueError(
                f"Environment variable '{env_name}' is not set; no API key "
                "is available for the assistant.")
    body = json.dumps({
        "model": model,
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": description},
        ],
        "temperature": 0.2,
    }).encode("utf-8")
    req = urllib.request.Request(
        base_url + "/chat/completions", data=body, method="POST",
        headers={"Content-Type": "application/json",
                 **({"Authorization": f"Bearer {api_key}"} if api_key else {})},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    text = data["choices"][0]["message"]["content"].strip()
    if text.startswith("```"):
        text = text.strip("`")
        if text.startswith("json"):
            text = text[4:]
    definition = json.loads(text)
    errors = validate_workflow(definition)
    if errors:
        raise ValueError("The model returned an invalid workflow: "
                         + " ".join(errors))
    return definition, {"ai_generated": True, "model": model,
                        "note": "AI-generated draft. Review before saving or running."}
