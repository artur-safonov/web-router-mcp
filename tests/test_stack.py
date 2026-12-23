from dataclasses import replace

from web_router import stack
from web_router.config import load_settings


def test_disabled_heal_never_runs_commands(monkeypatch):
    def forbidden(*args, **kwargs):
        raise AssertionError("no command may run while self-heal is disabled")

    monkeypatch.setattr(stack, "_run", forbidden)
    monkeypatch.setattr(stack, "health", forbidden)
    report = stack.ensure_stack(replace(load_settings(), heal_enabled=False), reason="test")
    assert report["ok"] is False
    assert "WEB_ROUTER_HEAL_ENABLED" in report["error"]
