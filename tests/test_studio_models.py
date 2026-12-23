"""Studio model routing contract, without sending secrets off host."""
import io
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from rag_tech_retriever.api.routes import cocreate as routes
from rag_tech_retriever.common import provider


def test_only_valid_model_ids_leave_transport(monkeypatch):
    def opener(handler):
        assert isinstance(handler, provider._NoRedirect)
        def respond(req, timeout):
            assert req.full_url == "https://example.org/v1/models"
            assert timeout == 8
            return io.BytesIO(json.dumps({"data": [{"id": "abc", "secret": "hidden"}, {},
                                                   {"id": "abc"}, {"id": " "}, {"id": 4}]}).encode())
        return SimpleNamespace(open=respond)
    monkeypatch.setattr(provider.urllib.request, "build_opener", opener)
    assert provider.available_models({"base_url": "https://example.org/v1", "api_key": "test"}) == ["abc"]


@pytest.mark.parametrize("role,model,status", [
    ("builder", "secondary", 200), ("judge", "", 200), ("critic", "unknown", 422),
    ("mirror", "secondary", 422), ("future", "", 200),
])
def test_studio_model_allowlist(monkeypatch, role, model, status):
    calls = []
    def respond(cfg, body, *_):
        calls.append(body["model"])
        return {"choices": [{"message": {"content": "ok"}}]}
    config = {"model": "primary", "api_key": "fixture", "base_url": "https://example.org/v1"}
    connection = SimpleNamespace(load=lambda: config)
    context = SimpleNamespace(
        settings=SimpleNamespace(settings_path=Path(__file__).resolve().parents[1] / "config/settings.yaml"),
        store=None, search=SimpleNamespace(connection=connection), config={},
    )
    monkeypatch.setattr(routes, "available_models", lambda cfg: ["secondary"])
    monkeypatch.setattr(routes.cocreate, "post_chat", respond)
    app = FastAPI()
    app.include_router(routes.create_router(context))
    with TestClient(app) as client:
        response = client.post("/api/cocreate/studio", json={"role": role, "model": model, "goal": "read"})
        assert response.status_code == status
        assert calls == ([model or "primary"] if status == 200 else [])
        assert config["model"] == "primary"
