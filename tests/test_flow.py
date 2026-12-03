from app.core.security import create_access_token
from app.modules.flow.schemas import clean_update_user, parse_flow_state

TOKEN = create_access_token({"sub": 29, "login": "komang", "roles": ["General", "Admin"], "ccId": 1})
base_headers = {"Authorization": f"Bearer {TOKEN}"}


def test_parse_flow_state():
    # 1. HTML with style color
    label, color = parse_flow_state("<div style='color:red'>New Entry</div>")
    assert label == "New Entry"
    assert color == "red"

    # 2. Plain text
    label, color = parse_flow_state("Void")
    assert label == "Void"
    assert color is None

    # 3. Malformed / malicious style (expression or url)
    label, color = parse_flow_state("<span style='color:expression(alert(1))'>Test</span>")
    assert label == "Test"
    assert color is None

    label, color = parse_flow_state("<span style='color:url(http://evil.com)'>Test2</span>")
    assert label == "Test2"
    assert color is None

    # 4. Entities and whitespace
    label, color = parse_flow_state("&nbsp; Approved &amp; Signed <b>Done</b>   ")
    assert label == "Approved & Signed Done"


def test_clean_update_user():
    assert clean_update_user("Aline  :: Marketing Manager,Marketing") == "Aline"
    assert clean_update_user("JohnDoe") == "JohnDoe"
    assert clean_update_user(None) == ""


def test_flow_get_disabled_transitions(client):
    response = client.get("/v1/forms/129/records/2/flow", headers=base_headers)
    assert response.status_code in (403, 404, 500, 503)


def test_transition_disabled(client):
    response = client.post(
        "/v1/forms/129/records/2/flow/transitions",
        json={"from": 0, "to": 1},
        headers=base_headers,
    )
    # Since ENABLE_FLOW_TRANSITIONS is False by default, expects 501 or 403
    assert response.status_code in (403, 501)
