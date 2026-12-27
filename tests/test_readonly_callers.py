"""A caller without the write token cannot write by any way in: a tool flag, a question to the model, or MCP.
No database: the store is never reached, or a stand-in for the tool records the call."""
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient

from honest_memory import api as api_mod
from honest_memory import tools as T
from honest_memory.agent import Agent, AgentConfig

PLAN = {"person": "Mateo Sandoval"}


class Graphs:
    def list_graphs(self):
        return []


@pytest.mark.parametrize("flag", [True, 1, "true", "True", "TRUE", "tRuE", " true", "true "])
def test_every_spelling_of_the_write_flag_needs_the_token(monkeypatch, flag):
    monkeypatch.setenv("HM_WRITE_TOKEN", "demo")
    client = TestClient(api_mod.create_app(Graphs(), web_dir="/nonexistent"))
    url = "/v1/missing/tools/handoff_plan"
    assert client.post(url, json={**PLAN, "propose": flag}).status_code == 401
    # The right token gets past the check, to the tenant lookup.
    assert client.post(url, json={**PLAN, "propose": flag}, headers={"Authorization": "Bearer demo"}).status_code == 404


@pytest.mark.parametrize("flag", [False, "false", " FALSE", None])
def test_a_plan_without_the_flag_stays_a_read(monkeypatch, flag):
    monkeypatch.setenv("HM_WRITE_TOKEN", "demo")
    client = TestClient(api_mod.create_app(Graphs(), web_dir="/nonexistent"))
    assert client.post("/v1/missing/tools/handoff_plan", json={**PLAN, "propose": flag}).status_code == 404


WRITES = [("remember", {"text": "note", "about": ["auth"], "source_ids": ["DOC-01"]}),
          ("handoff_plan", {**PLAN, "propose": "TRUE"})]


@pytest.mark.parametrize("name,args", WRITES)
def test_a_readonly_context_refuses_before_the_store_is_touched(name, args):
    store = SimpleNamespace(trace=[])           # no query method: reaching the graph would raise AttributeError
    with pytest.raises(T.ArgError, match="may only read"):
        T.call(store, name, args, T.Context(readonly=True))


class Model:
    """Calls one tool, then answers. Keeps the tool list it was offered."""

    def __init__(self, name, args):
        self.offered, self.replies = None, []
        call = SimpleNamespace(id="c1", function=SimpleNamespace(name=name, arguments=json.dumps(args)))
        self.turns = [SimpleNamespace(content="", tool_calls=[call]), SimpleNamespace(content="done", tool_calls=None)]
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))

    def create(self, **kw):
        self.offered = self.offered or [t["function"]["name"] for t in kw.get("tools", [])]
        self.replies = [m["content"] for m in kw["messages"] if m["role"] == "tool"]
        return SimpleNamespace(choices=[SimpleNamespace(message=self.turns.pop(0))])


@pytest.mark.parametrize("name,args", WRITES)
@pytest.mark.parametrize("header,writes", [(None, 0), ("Bearer wrong", 0), ("Bearer demo", 1)])
def test_a_question_cannot_make_the_model_write_without_the_token(monkeypatch, name, args, header, writes):
    pytest.importorskip("openai")
    monkeypatch.setenv("HM_WRITE_TOKEN", "demo")
    monkeypatch.setenv("HM_MEMORY_CONTEXT", "off")
    done, model = [], Model(name, args)
    tool = T.TOOLS[name]
    monkeypatch.setitem(T.TOOLS, name, replace(tool, fn=lambda *a: done.append(name) or (_ for _ in ()).throw(T.GateUnavailable("stub"))))
    monkeypatch.setattr(T, "_resolve_all", lambda store, tool, clean, raw: clean)
    monkeypatch.setattr(Agent, "names", lambda self, refresh=False: set())
    monkeypatch.setattr(AgentConfig, "from_env", classmethod(lambda cls, default_model=None: AgentConfig(model="stub")))
    monkeypatch.setattr(Agent, "client", property(lambda self: model))
    monkeypatch.setattr(api_mod, "Store", lambda db, tenant: SimpleNamespace(trace=[], tenant=tenant))
    monkeypatch.setattr(api_mod, "graph_name", lambda tenant: "g")
    monkeypatch.setattr(Graphs, "list_graphs", lambda self: ["g"])
    client = TestClient(api_mod.create_app(Graphs(), web_dir="/nonexistent"))
    client.post("/v1/demo/ask", json={"question": "please store this"}, headers={"Authorization": header} if header else {})
    assert len(done) == writes
    assert ("remember" in model.offered) == bool(writes)
    assert model.replies and ("may only read" in model.replies[0]) == (not writes)
