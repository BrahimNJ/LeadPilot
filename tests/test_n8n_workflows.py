"""The n8n workflows in integrations/n8n stay in step with the API they call."""

import json
import re
import shutil
import subprocess
import time
from pathlib import Path

import pytest

from app.domain.events import EventType
from app.main import create_app
from app.models import WebhookDelivery
from app.routers.memory import AskIn
from app.schemas import LeadIn, TaskIn
from app.webhooks.dispatcher import body_of
from app.webhooks.signing import sign

WORKFLOWS = sorted((Path(__file__).parent.parent / "integrations/n8n/workflows").glob("*.json"))
EXPRESSION = re.compile(r"\{\{.*?\}\}")


def load(path):
    return json.loads(path.read_text(encoding="utf-8"))


def nodes_of(type_):
    for path in WORKFLOWS:
        for node in load(path)["nodes"]:
            if node["type"] == type_:
                yield path.name, node


def api_routes():
    # From the OpenAPI document: `app.routes` nests the included routers.
    routes = set()
    for path, operations in create_app().openapi()["paths"].items():
        pattern = re.sub(r"\{\w+\}", "[^/]+", path)
        routes.update((method.upper(), f"^{pattern}$") for method in operations)
    return routes


def test_there_are_workflows():
    assert len(WORKFLOWS) >= 3


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_a_workflow_is_well_formed_and_imported_inactive(path):
    workflow = load(path)
    names = [node["name"] for node in workflow["nodes"]]

    assert workflow["active"] is False
    assert len(names) == len(set(names))
    for source, outputs in workflow["connections"].items():
        assert source in names
        for output in outputs["main"]:
            assert all(link["node"] in names for link in output)


def test_every_http_node_calls_a_real_endpoint_with_the_api_key():
    routes = api_routes()
    for workflow, node in nodes_of("n8n-nodes-base.httpRequest"):
        params = node["parameters"]
        url = params["url"]
        assert url.startswith("={{ $env.LEADPILOT_URL }}/"), (workflow, node["name"])
        path = EXPRESSION.sub("1", url.removeprefix("={{ $env.LEADPILOT_URL }}"))
        method = params["method"]
        assert any(m == method and re.match(p, path) for m, p in routes), (workflow, method, path)
        assert params["genericAuthType"] == "httpHeaderAuth"
        assert "httpHeaderAuth" in node["credentials"]


@pytest.mark.parametrize(
    ("suffix", "schema"), [("/tasks", TaskIn), ("/intake/leads", LeadIn), ("/ask", AskIn)]
)
def test_request_bodies_only_use_fields_the_api_knows(suffix, schema):
    bodies = [
        node["parameters"]["jsonBody"]
        for _, node in nodes_of("n8n-nodes-base.httpRequest")
        if node["parameters"]["url"].endswith(suffix) and "jsonBody" in node["parameters"]
    ]

    assert bodies
    for body in bodies:
        fields = set(re.findall(r'^\s*"(\w+)":', body, re.MULTILINE))
        assert fields <= set(schema.model_fields), fields - set(schema.model_fields)


def test_switches_route_on_events_that_exist():
    events = {str(e) for e in EventType}
    for _, node in nodes_of("n8n-nodes-base.switch"):
        for rule in node["parameters"]["rules"]["values"]:
            for condition in rule["conditions"]["conditions"]:
                assert condition["rightValue"] in events


def test_event_webhooks_keep_the_raw_body_for_the_signature():
    for workflow, node in nodes_of("n8n-nodes-base.webhook"):
        assert node["parameters"]["options"]["rawBody"] is True, workflow


# The Code node runs in n8n's Node.js; this runs the same code in plain Node, with stand-ins
# for what n8n provides ($env, $input and the binary helper).
HARNESS = """
const [code, secret, header, raw] = process.argv.slice(1);
const $env = { LEADPILOT_WEBHOOK_SECRET: secret };
const $input = { first: () => ({ json: { headers: { 'x-leadpilot-signature': header } } }) };
const helpers = { getBinaryDataBuffer: async () => Buffer.from(raw, 'utf8') };
const run = new Function('$env', '$input', 'require', `return (async () => {${code}})();`);
run.call({ helpers }, $env, $input, require)
  .then((out) => console.log(JSON.stringify(out)))
  .catch((err) => { console.log(JSON.stringify({ error: err.message })); });
"""


def verify_in_node(secret, header, raw):
    code = next(
        node["parameters"]["jsCode"]
        for _, node in nodes_of("n8n-nodes-base.code")
        if node["name"] == "Verify signature"
    )
    result = subprocess.run(
        [NODE, "-e", HARNESS, code, secret, header, raw],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    return json.loads(result.stdout)


NODE = shutil.which("node")
needs_node = pytest.mark.skipif(NODE is None, reason="Node.js is not installed")


@needs_node
def test_the_n8n_check_accepts_what_leadpilot_signs():
    delivery = WebhookDelivery(
        payload={"id": "e1", "type": "deal.won", "data": {"deal": {"id": 3}}}
    )
    raw = body_of(delivery).decode()
    header = sign("whsec_shared", raw.encode(), int(time.time()))

    [item] = verify_in_node("whsec_shared", header, raw)

    assert item["json"]["type"] == "deal.won"
    assert item["json"]["data"] == {"deal": {"id": 3}}


@needs_node
@pytest.mark.parametrize(
    ("secret", "age", "tamper", "error"),
    [
        ("whsec_other", 0, False, "bad signature"),
        ("whsec_shared", 0, True, "bad signature"),
        ("whsec_shared", 600, False, "stale"),
        ("", 0, False, "not set"),
    ],
    ids=["wrong secret", "changed body", "replayed", "no secret"],
)
def test_the_n8n_check_refuses_anything_else(secret, age, tamper, error):
    raw = '{"data":{},"id":"e1","type":"deal.won"}'
    header = sign("whsec_shared", raw.encode(), int(time.time()) - age)

    result = verify_in_node(secret, header, raw.replace("won", "lost") if tamper else raw)

    assert error in result["error"]


@pytest.mark.parametrize("path", WORKFLOWS, ids=lambda p: p.name)
def test_workflow_names_say_they_belong_to_leadpilot(path):
    # In an n8n instance with many workflows, they sort and search together.
    assert load(path)["name"].startswith("LeadPilot: ")


BRIEF_HARNESS = """
const [code, response] = process.argv.slice(1);
const $input = { first: () => ({ json: JSON.parse(response) }) };
console.log(JSON.stringify(new Function('$input', code)($input)));
"""


@needs_node
@pytest.mark.parametrize(
    ("response", "expected"),
    [
        (
            {
                "mode": "agent",
                "answer": "Kibo is waiting on a security questionnaire.[1]",
                "citations": [{"number": 1, "title": "Email with Sarah Klein"}],
            },
            "*Pipeline brief*\nKibo is waiting on a security questionnaire.[1]\n\n"
            "_Sources_\n[1] Email with Sarah Klein",
        ),
        (
            {"mode": "offline", "passages": [{"title": "Note A"}, {"title": "Note B"}]},
            "*Pipeline brief* (offline: no AI key, the most relevant records)\n• Note A\n• Note B",
        ),
    ],
)
def test_the_weekly_brief_lists_the_answer_and_its_sources(response, expected):
    code = next(
        node["parameters"]["jsCode"]
        for _, node in nodes_of("n8n-nodes-base.code")
        if node["name"] == "Write the brief"
    )
    result = subprocess.run(
        [NODE, "-e", BRIEF_HARNESS, code, json.dumps(response)],
        capture_output=True,
        encoding="utf-8",
        check=True,
        timeout=30,
    )

    assert json.loads(result.stdout) == [{"json": {"text": expected}}]


MESSAGE_HARNESS = """
const [code, items] = process.argv.slice(1);
const $input = { all: () => JSON.parse(items).map((json) => ({ json })) };
const run = new Function('$input', `return (async () => {${code}})();`);
run($input).then((out) => console.log(JSON.stringify(out)));
"""


def proposals_message(items):
    code = next(
        node["parameters"]["jsCode"]
        for _, node in nodes_of("n8n-nodes-base.code")
        if node["name"] == "Write the message"
    )
    result = subprocess.run(
        [NODE, "-e", MESSAGE_HARNESS, code, json.dumps(items)],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    return json.loads(result.stdout)[0]["json"]["text"]


@needs_node
def test_the_proposals_message_lists_what_can_be_approved():
    proposal = {
        "id": 7,
        "status": "pending",
        "contact_id": 3,
        "summary": "No contact for 12 days.",
        "actions": [
            {"title": "Follow up on Kibo rollout", "problem": None},
            {"title": "Send the pricing grid", "problem": "an open task already has this title"},
        ],
    }

    text = proposals_message([proposal])

    assert "*Proposals waiting for review* (1)" in text
    assert "1. Follow up on Kibo rollout" in text
    assert "Send the pricing grid" not in text
    assert "POST /proposals/7/approve" in text


@needs_node
def test_a_quiet_day_says_so():
    assert proposals_message([]) == "*Proposals*: no quiet deal today."
