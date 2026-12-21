from web_router.init_env import init_env

EXAMPLE = "# comment\nSEARXNG_SECRET=\nCRAWL4AI_API_TOKEN=\nEXA_API_KEY=\n"


def test_creates_env_with_random_secrets(tmp_path):
    (tmp_path / ".env.example").write_text(EXAMPLE, encoding="utf-8")
    assert init_env(tmp_path) == ["SEARXNG_SECRET", "CRAWL4AI_API_TOKEN"]
    values = dict(l.split("=", 1) for l in (tmp_path / ".env").read_text().splitlines() if "=" in l)
    assert len(values["SEARXNG_SECRET"]) == 64 and len(values["CRAWL4AI_API_TOKEN"]) == 64
    assert values["SEARXNG_SECRET"] != values["CRAWL4AI_API_TOKEN"]
    assert values["EXA_API_KEY"] == ""


def test_keeps_existing_values(tmp_path):
    (tmp_path / ".env").write_text("SEARXNG_SECRET=keep\nCRAWL4AI_API_TOKEN=also\nEXA_API_KEY=k\n", encoding="utf-8")
    assert init_env(tmp_path) == []
    assert "SEARXNG_SECRET=keep" in (tmp_path / ".env").read_text()


def test_adds_missing_variables(tmp_path):
    (tmp_path / ".env").write_text("EXA_API_KEY=k\n", encoding="utf-8")
    assert set(init_env(tmp_path)) == {"SEARXNG_SECRET", "CRAWL4AI_API_TOKEN"}
