import json

import httpx
import pytest
import respx

from bichon_mcp import server

BASE = "http://bichon.test"
SEARCH = f"{BASE}/api/v1/search-messages"


@pytest.fixture(autouse=True)
def client(monkeypatch):
    monkeypatch.setenv("BICHON_BASE_URL", BASE)
    monkeypatch.setenv("BICHON_ACCESS_TOKEN", "t")
    monkeypatch.setattr(server, "_client", None)
    server._stats_cache.clear()
    with respx.mock(assert_all_called=False) as m:
        yield m


def env(i, subject="s", frm="a@x.com", date=1000, account=1):
    return {"id": f"{i}", "account_id": account, "subject": subject, "from": frm,
            "date": date, "thread_id": "t"}


def body(route, n=-1):
    return json.loads(route.calls[n].request.content)


def test_iso_to_ts_milliseconds():
    assert server._iso_to_ts("2026-01-01") == 1767225600000
    assert server._iso_to_ts("2026-01-01", end_of_day=True) == 1767225600000 + 86_400_000
    assert server._iso_to_ts("garbage") is None
    assert server._iso_to_ts(None) is None


async def test_search_sends_ms_dates(client):
    route = client.post(SEARCH).mock(return_value=httpx.Response(200, json={"items": []}))
    await server.search_emails("q", date_from="2026-01-01", date_to="2026-01-31")
    f = body(route)["filter"]
    assert f["since"] == 1767225600000
    assert f["before"] == 1769904000000  # 2026-02-01 00:00 UTC (date_to inclusive)


async def test_search_empty_shape(client):
    client.post(SEARCH).mock(return_value=httpx.Response(200, json={"items": []}))
    assert await server.search_emails("q") == {"count": 0, "items": []}


async def test_search_dedupes(client):
    items = [env("1"), env("2"), env("3", subject="other")]
    client.post(SEARCH).mock(return_value=httpx.Response(200, json={"items": items}))
    res = await server.search_emails("q")
    assert res["count"] == 2
    assert [e["id"] for e in res["items"]] == ["1", "3"]


async def test_list_tools_shape(client):
    client.get(f"{BASE}/api/v1/minimal-account-list").mock(return_value=httpx.Response(200, json=[]))
    client.get(f"{BASE}/api/v1/list-mailboxes/1").mock(
        return_value=httpx.Response(200, json={"mailboxes": []}))
    assert await server.list_accounts() == {"count": 0, "items": []}
    assert await server.list_mailboxes(1) == {"count": 0, "items": []}


async def test_sender_summary_exact_match(client):
    route = client.post(SEARCH).mock(return_value=httpx.Response(
        200, json={"items": [env("1")], "total_items": 1}))
    res = await server.get_sender_summary("A@X.com")
    assert body(route)["filter"]["from"] == "a@x.com"
    assert res["count"] == 1


async def test_sender_summary_fallback_partial(client):
    def handler(request):
        f = json.loads(request.content)["filter"]
        if "from" in f:
            return httpx.Response(200, json={"items": [], "total_items": 0})
        return httpx.Response(200, json={"items": [
            env("1", frm="Bob <a@x.com>"), env("2", frm="other@y.com")], "total_items": 2})
    client.post(SEARCH).mock(side_effect=handler)
    res = await server.get_sender_summary("a@x.com")
    assert res["count"] == 1


async def test_sender_summary_none(client):
    client.post(SEARCH).mock(return_value=httpx.Response(200, json={"items": [], "total_items": 0}))
    assert await server.get_sender_summary("a@x.com") == {"email": "a@x.com", "count": 0}
