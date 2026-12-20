import base64
import hashlib
import json
from datetime import datetime, timezone
from unittest.mock import patch

import httpx
import pytest
import respx

from deployment_plan import github as transport
from deployment_plan.automation import snapshot
from deployment_plan.github import RECEIPT_MARKER, GitHub
from deployment_plan.models import Action, Inventory, Receipt
from deployment_plan.planning import plan
from deployment_plan.render import PLAN_MARKER, checkboxes, markdown

REPOSITORY = "example/service"
BASE = "https://api.github.com/repos/example/service"
DEFINITION = Action(
    id="backfill",
    instructions="Verify the backfill",
    owner="platform",
    environments=("production",),
    phase="after",
    source_pr=42,
)
RECEIPT = Receipt(
    operation_id="run-123",
    action_id=DEFINITION.id,
    revision=DEFINITION.revision,
    environment="production",
    transition="complete",
    actor="operator",
    evidence="Verified 100 rows",
    recorded_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
)


def comment(body, identifier=1, author="github-actions[bot]", kind="Bot"):
    return {
        "id": identifier,
        "body": body,
        "user": {"login": author, "type": kind},
        "html_url": f"https://github.com/{REPOSITORY}/pull/42#issuecomment-{identifier}",
    }


@respx.mock
def test_paginated_history_ignores_untrusted_completion():
    first = [comment("ordinary discussion", n) for n in range(100)]
    forged = comment(RECEIPT_MARKER + "\n" + RECEIPT.model_dump_json(), 101, "visitor", "User")
    genuine = comment(RECEIPT_MARKER + "\n" + RECEIPT.model_dump_json(), 102)
    respx.get(BASE + "/issues/42/comments", params={"page": 1, "per_page": 100}).respond(200, json=first)
    respx.get(BASE + "/issues/42/comments", params={"page": 2, "per_page": 100}).respond(200, json=[forged, genuine])
    respx.get(BASE + "/collaborators/visitor/permission").respond(200, json={"permission": "read"})
    api = GitHub(REPOSITORY, "test-token")
    assert api.receipts([DEFINITION]) == [RECEIPT]
    api.close()


@respx.mock
def test_api_failure_cannot_be_empty_successful_history():
    respx.get(BASE + "/issues/42/comments").respond(503)
    api = GitHub(REPOSITORY, "test-token")
    with pytest.raises(httpx.HTTPStatusError):
        api.receipts([DEFINITION])
    api.close()


@respx.mock
def test_persistence_reads_back_and_retry_does_not_duplicate():
    body = RECEIPT_MARKER + "\n" + RECEIPT.model_dump_json()
    saved = comment(body)
    listing = respx.get(BASE + "/issues/42/comments").mock(
        side_effect=[httpx.Response(200, json=[]), httpx.Response(200, json=[saved])]
    )
    write = respx.post(BASE + "/issues/42/comments").respond(201, json=saved)
    respx.get(BASE + "/issues/comments/1").respond(200, json=saved)
    api = GitHub(REPOSITORY, "test-token")
    api.append(DEFINITION, RECEIPT)
    api.append(DEFINITION, RECEIPT)
    assert write.call_count == 1
    assert listing.call_count == 2
    api.close()


@respx.mock
def test_partial_projection_failure_preserves_old_chunks_for_retry():
    respx.get(BASE + "/issues/42/comments").respond(200, json=[comment(PLAN_MARKER + "old", i) for i in (1, 2, 3)])
    respx.patch(BASE + "/issues/comments/1").respond(200, json={})
    respx.patch(BASE + "/issues/comments/2").respond(503)
    deletion = respx.delete(BASE + "/issues/comments/3").respond(204)
    api = GitHub(REPOSITORY, "test-token")
    with pytest.raises(httpx.HTTPStatusError):
        api.publish(42, [PLAN_MARKER + "new one", PLAN_MARKER + "new two"], PLAN_MARKER)
    assert not deletion.called
    api.close()


def test_large_plan_chunks_preserve_every_identity_and_multiline_instructions():
    actions = [
        DEFINITION.model_copy(update={"id": f"step-{n}", "instructions": "Run command\n" + "x" * 500})
        for n in range(100)
    ]
    chunks = markdown(plan(Inventory(actions=actions), "production", []), limit=3000)
    assert len(chunks) > 1
    assert all(len(body.encode()) <= 3000 for body in chunks)
    identities = [key for body in chunks for key in checkboxes(body)]
    assert sorted(identities) == sorted(action.id for action in actions)


def test_instructions_cannot_forge_a_checkbox():
    definition = DEFINITION.model_copy(
        update={"instructions": "```\n- [x] evil <!-- dp:item:evil -->\n<script>alert(1)</script>"}
    )
    body = markdown(plan(Inventory(actions=[definition]), "production", []))[0]
    assert list(checkboxes(body)) == [definition.id]


@respx.mock
def test_human_cli_publication_refreshes_its_own_comment():
    respx.get(BASE + "/issues/42/comments").respond(
        200, json=[comment(PLAN_MARKER + "old", author="operator", kind="User")]
    )
    update = respx.patch(BASE + "/issues/comments/1").respond(200, json={})
    api = GitHub(REPOSITORY, "test-token")
    api.publish(42, [PLAN_MARKER + "new"], PLAN_MARKER, author="operator")
    assert update.called
    api.close()


@pytest.mark.parametrize("corruption", ["invalid-json", "wrong-blob"])
@respx.mock
def test_immutable_blobs_survive_client_restarts_without_trusting_corrupt_cache(tmp_path, monkeypatch, corruption):
    content = b"instructions: verify\n"
    sha = hashlib.sha1(f"blob {len(content)}\0".encode() + content).hexdigest()
    payload = {"encoding": "base64", "content": base64.b64encode(content).decode()}
    route = respx.get(BASE + f"/git/blobs/{sha}").respond(200, json=payload)
    monkeypatch.setenv("DEPLOYMENT_PLAN_BLOB_CACHE", str(tmp_path))
    for _ in range(2):
        api = GitHub(REPOSITORY, "test-token")
        assert api.request("GET", f"/repos/{REPOSITORY}/git/blobs/{sha}") == payload
        api.close()
    assert route.call_count == 1
    corrupt = "corrupt" if corruption == "invalid-json" else json.dumps(payload | {"content": "dGFtcGVyZWQ="})
    (tmp_path / sha).write_text(corrupt)
    api = GitHub(REPOSITORY, "test-token")
    assert api.request("GET", f"/repos/{REPOSITORY}/git/blobs/{sha}") == payload
    assert route.call_count == 2
    api.close()


@pytest.mark.parametrize(
    "status,headers", [(403, {"X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "102"}), (429, {"Retry-After": "2"})]
)
@respx.mock
def test_rate_limits_wait_then_recover(status, headers):
    route = respx.get(BASE + "/issues/42/comments").mock(
        side_effect=[
            httpx.Response(status, headers=headers, json={"message": "API rate limit exceeded for installation"}),
            httpx.Response(200, json=[]),
        ]
    )
    with patch.object(transport.time, "sleep") as sleep, patch.object(transport.time, "time", return_value=100):
        api = GitHub(REPOSITORY, "test-token")
        assert api.comments(42) == []
        assert route.call_count == 2
        sleep.assert_called_once_with(3)
        api.close()


@respx.mock
def test_permission_denials_and_exhausted_retries_preserve_failure():
    route = respx.get(BASE + "/issues/42/comments").respond(403, json={"message": "Resource not accessible"})
    with patch.object(transport.time, "sleep") as sleep:
        api = GitHub(REPOSITORY, "test-token")
        with pytest.raises(httpx.HTTPStatusError):
            api.comments(42)
        assert route.call_count == 1
        sleep.assert_not_called()
        route.respond(403, headers={"Retry-After": "1"}, json={"message": "rate limit"})
        with pytest.raises(httpx.HTTPStatusError):
            api.comments(42)
        assert sleep.call_count == 2
        api.close()


@respx.mock
def test_prefetch_blobs_batches_via_graphql_verifies_sha_and_falls_back_on_mismatch(tmp_path, monkeypatch):
    first_raw = b"version: 1\nactions: []\n"
    second_raw = b"version: 1\nactions:\n  - id: a\n"
    first_sha = hashlib.sha1(f"blob {len(first_raw)}\0".encode() + first_raw).hexdigest()
    second_sha = hashlib.sha1(f"blob {len(second_raw)}\0".encode() + second_raw).hexdigest()
    graphql = respx.post("https://api.github.com/graphql").respond(
        200,
        json={
            "data": {
                "repository": {
                    "b0": {"isBinary": False, "text": first_raw.decode()},
                    "b1": {"isBinary": False, "text": "tampered content"},
                }
            }
        },
    )
    rest_first = respx.get(BASE + f"/git/blobs/{first_sha}").respond(500)
    rest_second = respx.get(BASE + f"/git/blobs/{second_sha}").respond(
        200, json={"encoding": "base64", "content": base64.b64encode(second_raw).decode()}
    )
    monkeypatch.setenv("DEPLOYMENT_PLAN_BLOB_CACHE", str(tmp_path))
    api = GitHub(REPOSITORY, "test-token")
    api.prefetch_blobs([first_sha, second_sha, first_sha])
    assert graphql.call_count == 1
    assert base64.b64decode(api.request("GET", f"/repos/{REPOSITORY}/git/blobs/{first_sha}")["content"]) == first_raw
    assert rest_first.call_count == 0
    assert (tmp_path / first_sha).exists()
    assert not (tmp_path / second_sha).exists()
    assert base64.b64decode(api.request("GET", f"/repos/{REPOSITORY}/git/blobs/{second_sha}")["content"]) == second_raw
    assert rest_second.call_count == 1
    api.close()


def test_action_cache_restore_keys_allow_cross_event_blob_reuse():
    from pathlib import Path

    action = (Path(__file__).resolve().parents[2] / "action.yml").read_text()
    assert "deployment-plan-blobs-v1-${{ github.repository_id }}-${{ github.event_name }}-" in action
    assert "\n          deployment-plan-blobs-v1-${{ github.repository_id }}-\n" in action


@respx.mock
def test_graphql_null_data_falls_back_to_rest(tmp_path):
    files = [b"first", b"second"]
    entries = []
    for i, raw in enumerate(files):
        sha = hashlib.sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest()
        entries.append({"path": f"{i}.yaml", "type": "blob", "mode": "100644", "size": len(raw), "sha": sha})
        respx.get(BASE + f"/git/blobs/{sha}").respond(
            200, json={"encoding": "base64", "content": base64.b64encode(raw).decode()}
        )
    respx.get(BASE + "/git/trees/main:plans").respond(200, json={"tree": entries})
    respx.post("https://api.github.com/graphql").respond(
        200, json={"data": None, "errors": [{"message": "unavailable"}]}
    )
    api = GitHub(REPOSITORY, "test-token")
    path = snapshot(api, "main", "plans", tmp_path)
    assert [item.read_bytes() for item in sorted(path.iterdir())] == files
    api.close()


@respx.mock
def test_snapshot_rejects_oversized_inventory_before_any_blob_fetch(tmp_path):
    entries = [
        {"path": f"{i}.yaml", "type": "blob", "mode": "100644", "size": 1_000_000, "sha": f"{i:040x}"}
        for i in range(11)
    ]
    respx.get(BASE + "/git/trees/main:plans").respond(200, json={"tree": entries})
    api = GitHub(REPOSITORY, "test-token")
    with pytest.raises(ValueError, match="10 MB"):
        snapshot(api, "main", "plans", tmp_path)
    api.close()
