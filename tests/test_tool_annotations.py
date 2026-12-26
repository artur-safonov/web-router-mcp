import runpy
import sys
from types import SimpleNamespace

import pytest
from mcp.shared.memory import create_connected_server_and_client_session

from web_router import config


@pytest.mark.parametrize("advanced", [False, True], ids=["compact", "advanced"])
@pytest.mark.parametrize("heal_enabled", [False, True], ids=["no-heal", "heal"])
async def test_tools_list_annotations(monkeypatch, advanced, heal_enabled):
    # Register each variant independently without reading .env or starting Docker.
    settings = SimpleNamespace(advanced=advanced, heal_enabled=heal_enabled)
    monkeypatch.setattr(config, "load_settings", lambda: settings)
    monkeypatch.delitem(sys.modules, "web_router.server", raising=False)
    server = runpy.run_module("web_router.server")["mcp"]

    async with create_connected_server_and_client_session(server) as client:
        result = await client.list_tools()

    expected = {"search", "fetch", "crawl", "map"}
    if advanced:
        expected.add("status")
    assert {tool.name for tool in result.tools} == expected
    for tool in result.tools:
        assert tool.annotations is not None
        # exclude_unset distinguishes explicit false values from omitted fields.
        assert tool.annotations.model_dump(exclude_unset=True) == {
            "readOnlyHint": False,
            "destructiveHint": tool.name == "status" or heal_enabled,
            "idempotentHint": False,
            "openWorldHint": tool.name != "status",
        }
