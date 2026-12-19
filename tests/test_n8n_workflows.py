"""The n8n workflows in integrations/n8n stay in step with the API they call."""

import json
import re
from pathlib import Path

import pytest

from app.domain.events import EventType
from app.main import create_app
from app.schemas import LeadIn, TaskIn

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


@pytest.mark.parametrize(("suffix", "schema"), [("/tasks", TaskIn), ("/intake/leads", LeadIn)])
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
