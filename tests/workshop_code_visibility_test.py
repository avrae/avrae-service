"""
Workshop alias/snippet code must only be visible to a collection's owner and editors (DDBIPE-1551).

Runs against a real MongoDB/Redis:
    MONGO_URL=... REDIS_URL=... pytest tests/
"""

import os
from unittest import mock

import jwt
import pytest
from bson import ObjectId

pytestmark = pytest.mark.skipif(not os.getenv("MONGO_URL"), reason="requires MONGO_URL")

OWNER_ID = 900000000000000001
EDITOR_ID = 900000000000000002
OTHER_ID = 900000000000000003
JWT_SECRET = "workshop-code-visibility-test"


def auth(user_id):
    token = jwt.encode(
        {
            "iss": "avrae.io",
            "aud": "avrae.io",
            "id": str(user_id),
            "username": "u",
            "discriminator": "0",
            "avatar": None,
        },
        JWT_SECRET,
        algorithm="HS256",
    )
    return {"Authorization": token}


CALLERS = {"anonymous": {}, "other": auth(OTHER_ID), "editor": auth(EDITOR_ID), "owner": auth(OWNER_ID)}
CAN_EDIT = {"editor", "owner"}


@pytest.fixture(scope="module")
def client():
    import config

    with mock.patch.object(config, "JWT_SECRET", JWT_SECRET), mock.patch("workshop.collection.requests"):
        from app import app

        yield app.test_client()


@pytest.fixture(scope="module")
def collection(client):
    """A collection with an alias, a subalias and a snippet, each with two code versions."""

    def owner_call(method, path, **json):
        resp = client.open(f"/workshop/{path}", method=method, headers=CALLERS["owner"], json=json or None)
        assert resp.status_code in (200, 201), resp.json
        return resp.json["data"]

    delete_test_collections()
    try:
        coll_id = owner_call("POST", "collection", name="visibility test", description="d", image=None)["_id"]
        alias_id = owner_call("POST", f"collection/{coll_id}/alias", name="vtalias", docs="d")["_id"]
        subalias_id = owner_call("POST", f"alias/{alias_id}/alias", name="vtsub", docs="d")["_id"]
        snippet_id = owner_call("POST", f"collection/{coll_id}/snippet", name="vtsnippet", docs="d")["_id"]
        for kind, obj_id in (("alias", alias_id), ("alias", subalias_id), ("snippet", snippet_id)):
            for content in ("echo SECRET_OLD", "echo SECRET_ACTIVE"):
                owner_call("POST", f"{kind}/{obj_id}/code", content=content)
            owner_call("PUT", f"{kind}/{obj_id}/active-code", version=2)
        owner_call("PUT", f"collection/{coll_id}/editor/{EDITOR_ID}")

        yield {"coll": coll_id, "alias": alias_id, "snippet": snippet_id}
    finally:
        delete_test_collections()


def delete_test_collections():
    from app import mdb

    ids = [c["_id"] for c in mdb.workshop_collections.find({"owner": OWNER_ID}, ["_id"])]
    mdb.workshop_aliases.delete_many({"collection_id": {"$in": ids}})
    mdb.workshop_snippets.delete_many({"collection_id": {"$in": ids}})
    mdb.workshop_subscriptions.delete_many({"object_id": {"$in": ids}})
    mdb.workshop_collections.delete_many({"_id": {"$in": ids}})


def set_state(collection, state):
    # set directly: the API does not allow unpublishing
    from app import mdb

    mdb.workshop_collections.update_one({"_id": ObjectId(collection["coll"])}, {"$set": {"publish_state": state}})


def collectables(resp_data, endpoint):
    """Flattens a response into the alias/snippet dicts it contains."""
    if endpoint != "full":
        return [resp_data]
    out = list(resp_data["snippets"])
    stack = list(resp_data["aliases"])
    while stack:
        alias = stack.pop()
        out.append(alias)
        stack.extend(alias["subcommands"])
    return out


@pytest.mark.parametrize("state", ["PRIVATE", "UNLISTED", "PUBLISHED"])
@pytest.mark.parametrize("endpoint", ["full", "alias", "snippet"])
@pytest.mark.parametrize("caller", list(CALLERS))
def test_code_visibility(client, collection, state, endpoint, caller):
    set_state(collection, state)
    path = {
        "full": f"/workshop/collection/{collection['coll']}/full",
        "alias": f"/workshop/alias/{collection['alias']}",
        "snippet": f"/workshop/snippet/{collection['snippet']}",
    }[endpoint]
    resp = client.get(path, headers=CALLERS[caller])

    if state == "PRIVATE" and caller not in CAN_EDIT:
        assert resp.status_code == 403
        return

    assert resp.status_code == 200
    items = collectables(resp.json["data"], endpoint)
    assert len(items) == (3 if endpoint == "full" else 1)
    for item in items:
        assert item["name"] and "docs" in item and "entitlements" in item
        if caller in CAN_EDIT:
            assert item["code"] == "echo SECRET_ACTIVE"
        else:
            assert "code" not in item
            assert item["versions"] == []
        if caller in CAN_EDIT and endpoint != "full":
            assert len(item["versions"]) == 2


@pytest.mark.parametrize("kind", ["alias", "snippet"])
def test_code_versions_route_still_requires_editor(client, collection, kind):
    path = f"/workshop/{kind}/{collection[kind]}/code"
    assert client.get(path).status_code == 401
    assert client.get(path, headers=CALLERS["other"]).status_code == 403
    assert client.get(path, headers=CALLERS["editor"]).status_code == 200
