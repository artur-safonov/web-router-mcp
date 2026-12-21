# web-router

Локальный MCP-сервер, через который Codex ищет в интернете и читает страницы.
Сначала работают бесплатные локальные движки. Платные API подключаются автоматически, только если локальный результат не прошёл проверку качества.

## Как устроено

| Операция | Порядок попыток |
| --- | --- |
| `search` | SearXNG → DuckDuckGo (ddgs) → Parallel → Exa → Tavily → Firecrawl |
| `fetch` | Crawl4AI → HTTP + trafilatura/pypdf → Firecrawl → Parallel → Exa → Tavily |
| `crawl` | только локально (Crawl4AI пачками по 10, недостающее через HTTP) |
| `map` | sitemap.xml + ссылки со стартовой страницы |
| `status` | здоровье Docker, SearXNG, Crawl4AI, ключи и паузы платных сервисов, расход за 24 ч |

Проверки качества (`src/web_router/quality.py`):

- поиск считается плохим, если результатов нет, их меньше трёх или меньше 30% из них содержат слова запроса;
- страница считается плохой при HTTP-коде 4xx/5xx, признаках Cloudflare или капчи, заголовке страницы блокировки, ошибке детектора ботов, тексте короче 200 символов или странице из одних ссылок;
- короткая страница принимается без платных сервисов, если Crawl4AI и HTTP вернули одинаково короткий текст.

Ответ каждого вызова содержит `attempts` со всеми попытками и `provider`, который выдал результат.
Кэш в SQLite (`data/web_router.sqlite`) хранит поиск 6 часов и страницы 24 часа. Журнал расхода пишется в `data/usage.jsonl`.

## Платные сервисы и паузы

Ключи лежат в `.env` (`PARALLEL_API_KEY`, `EXA_API_KEY`, `TAVILY_API_KEY`, `FIRECRAWL_API_KEY`). Порядок задают `WEB_ROUTER_PAID_SEARCH_ORDER` и `WEB_ROUTER_PAID_FETCH_ORDER`. `WEB_ROUTER_PAID_ENABLED=0` выключает платные сервисы целиком.

После ошибки сервис ставится на паузу: неверный ключ 24 ч, нет кредитов 6 ч, лимит частоты 10 мин, ошибка сервера 3 мин.
После пополнения баланса вызови `status` с `reset_cooldowns=true`.

## Надёжность локального стека

- SearXNG опрашивает сразу пять поисковиков (Google CSE, Bing, Brave, Yahoo, Yandex). Если один из них отвечает капчей или 429, SearXNG сам ставит его на паузу и отдаёт выдачу остальных. DuckDuckGo внутри SearXNG выключен, потому что с этого IP он отвечает капчей. Он используется отдельно через ddgs.
- Результаты без нормального адреса (например рекламные редиректы `/go/v1/...`) отбрасываются.
- `docker/docker-compose.yml`: SearXNG (`127.0.0.1:18080`), Crawl4AI (`127.0.0.1:11235`) и autoheal, у всех `restart: unless-stopped`, healthcheck и ротация логов. Autoheal перезапускает зависшие контейнеры.
- Docker Desktop запускается при входе в Windows (`AutoStart` в настройках Docker Desktop).
- Задача Планировщика `\\WebRouter\\web-router-watchdog` (`scripts/install-autostart.ps1`) запускает `python -m web_router.ensure` через 45 с после входа и затем каждые 5 минут. Сторож поднимает Docker Desktop, выполняет `docker compose up -d` и перезапускает нездоровые контейнеры. Лог в `data/ensure.log`.
- Сам MCP-сервер при сетевой ошибке локального сервиса запускает то же восстановление и повторяет запрос.

## Команды

```powershell
uv sync                               # окружение
uv run --group dev pytest -q          # юнит-тесты
uv run python scripts/smoke.py        # живая проверка без платных сервисов
uv run python scripts/smoke.py --paid # то же с платными
uv run python -m web_router.ensure    # ручной запуск сторожа
docker compose -f docker/docker-compose.yml ps
```

Подключение в Codex (`~/.codex/config.toml`):

```toml
[mcp_servers.web_router]
command = 'D:\projects\tools\web-router\.venv\Scripts\python.exe'
args = ["-m", "web_router"]
cwd = 'D:\projects\tools\web-router'
startup_timeout_sec = 30
tool_timeout_sec = 300
```

Пакет `mcp` закреплён на `<2`, потому что в версии 2 модуль FastMCP переименован.
