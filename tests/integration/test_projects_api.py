import uuid

BASE = "/api/v1/projects"


def create(client, **body):
    body.setdefault("title", "Test Novel")
    return client.post(BASE, json=body)


def test_create_and_get_project(client):
    created = create(client, title="Cổ Chân Nhân", primary_language="zh")
    assert created.status_code == 201
    data = created.json()
    assert data["slug"] == "co-chan-nhan"
    assert data["status"] == "created"
    assert data["settings"]["external_content_allowed"] is False
    fetched = client.get(f"{BASE}/{data['id']}")
    assert fetched.status_code == 200
    assert fetched.json()["title"] == "Cổ Chân Nhân"


def test_pure_cjk_title_gets_a_fallback_slug(client):
    data = create(client, title="蛊真人").json()
    assert data["slug"].startswith("project-")


def test_same_title_twice_gets_distinct_slugs(client):
    first = create(client, title="Same").json()
    second = create(client, title="Same").json()
    assert first["slug"] == "same"
    assert second["slug"] != first["slug"]
    assert second["slug"].startswith("same-")


def test_explicit_duplicate_slug_is_a_conflict(client):
    assert create(client, slug="fixed").status_code == 201
    response = create(client, slug="fixed")
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "conflict"


def test_unknown_project_is_404(client):
    response = client.get(f"{BASE}/{uuid.uuid4()}")
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


def test_invalid_input_is_422_and_does_not_echo_input(client):
    response = client.post(BASE, json={"title": "", "unexpected": "secret-value-xyz"})
    assert response.status_code == 422
    assert "secret-value-xyz" not in response.text
    assert response.json()["error"]["code"] == "validation_failed"


def test_bad_slug_and_language_are_rejected(client):
    assert create(client, slug="Bad Slug").status_code == 422
    assert create(client, primary_language="not a language").status_code == 422


def test_list_hides_archived_by_default_and_paginates(client):
    ids = [create(client, title=f"Novel {i}").json()["id"] for i in range(3)]
    client.patch(f"{BASE}/{ids[0]}", json={"status": "archived"})

    visible = client.get(BASE).json()
    assert visible["total"] == 2
    assert {p["id"] for p in visible["items"]} == set(ids[1:])

    everything = client.get(BASE, params={"include_archived": True}).json()
    assert everything["total"] == 3

    page = client.get(BASE, params={"limit": 1, "offset": 1}).json()
    assert len(page["items"]) == 1
    assert page["total"] == 2


def test_patch_updates_only_given_fields_and_keeps_slug(client):
    data = create(client, title="Before", description="keep me").json()
    patched = client.patch(
        f"{BASE}/{data['id']}",
        json={"title": "After", "settings": {"external_content_allowed": True}},
    ).json()
    assert patched["title"] == "After"
    assert patched["description"] == "keep me"
    assert patched["slug"] == data["slug"]
    assert patched["settings"]["external_content_allowed"] is True
    assert patched["updated_at"] >= data["updated_at"]


def test_patch_cannot_set_system_managed_status(client):
    data = create(client).json()
    assert client.patch(f"{BASE}/{data['id']}", json={"status": "ready"}).status_code == 422


def test_unknown_settings_keys_are_rejected(client):
    assert create(client, settings={"nonsense": 1}).status_code == 422
