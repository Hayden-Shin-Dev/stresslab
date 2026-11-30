"""Exercise the authenticated preview and the same evidence on the worker."""

from datetime import timedelta

from fastapi.testclient import TestClient

import api
import article_body
import contracts as c
import news_feed
from test_api import FakeQueue, FakeTokens, H
from test_debate import make, run


SOURCE = "https://news.google.com/rss/articles/local-preview"
PUBLISHER = "https://publisher.example/article"
BODY = "이 기사의 첫 번째 원문 문단입니다. " * 16 + "\n\n" + "이 문단도 원문 근거에 포함됩니다. " * 16


def test_preview_is_bound_to_user_and_article_and_reused_by_worker(monkeypatch):
    async def feed(topic):
        return {"articles": [{"title": "기사 제목", "url": SOURCE, "publisher": "언론사"}]}

    fetched = []

    def read(source):
        fetched.append(source)
        return PUBLISHER, BODY

    monkeypatch.setattr(news_feed, "latest", feed)
    monkeypatch.setattr(article_body, "read_article", read)
    orch, store, sender = make()
    queue = FakeQueue()
    client = TestClient(api.create_app(api.Deps(queue, store, FakeTokens(), allow_dev_user_header=True)))
    selection = {"kind": "news", "id": SOURCE}
    assert client.post("/api/news/preview", json=selection).status_code == 401
    assert client.post("/api/news/preview", headers=H, json={**selection, "id": PUBLISHER}).json()["status"] == "unavailable"
    preview = client.post("/api/news/preview", headers=H, json=selection).json()
    assert preview["status"] == "ready" and "\n\n" in preview["excerpt"]
    assert fetched == [SOURCE]
    pinned = {**selection, "preview_id": preview["preview_id"]}
    request = {"prepare_only": True, "selected_sources": [pinned]}
    assert client.post("/api/debates", headers={"X-User-Id": "u2"}, json=request).status_code == 409
    assert client.post("/api/debates", headers=H, json={**request, "selected_sources": [{**pinned, "id": PUBLISHER}]}).status_code == 409
    assert client.post("/api/debates", headers=H, json=request).status_code == 202
    run(orch.handle(c.DebateRequest.model_validate(queue.sent[-1][2])))
    source = next(event["payload"]["sources"][0] for _, event in sender.sent if event["type"] == "debate.evidence_ready")
    assert source["excerpt"] == preview["excerpt"] and len(source["excerpt"]) > 240
    assert source["url"] == PUBLISHER and source["publisher"] == "언론사"
    assert fetched == [SOURCE]
    owner, url, expiry, article = store.news_previews[pinned["preview_id"]]
    store.news_previews[pinned["preview_id"]] = owner, url, expiry - timedelta(hours=2), article
    assert client.post("/api/debates", headers=H, json=request).status_code == 409


def test_restricted_and_failed_articles_have_no_preview_id(monkeypatch):
    urls = [SOURCE + "-restricted", SOURCE + "-offline"]

    async def feed(topic):
        return {"articles": [{"title": "기사", "url": url} for url in urls]}

    def read(url):
        if url == urls[0]:
            raise article_body.ArticleAccessRestricted("원문 접근 제한")
        raise OSError("offline")

    monkeypatch.setattr(news_feed, "latest", feed)
    monkeypatch.setattr(article_body, "read_article", read)
    _, store, _ = make()
    client = TestClient(api.create_app(api.Deps(FakeQueue(), store, FakeTokens(), allow_dev_user_header=True)))
    for url, status in zip(urls, ("restricted", "unavailable")):
        result = client.post("/api/news/preview", headers=H, json={"kind": "news", "id": url}).json()
        assert result["status"] == status and "excerpt" not in result and "preview_id" not in result
    assert store.news_previews == {}


def test_manual_excerpt_keeps_user_provenance_without_fetching_publisher(monkeypatch):
    async def feed(topic):
        return {"articles": [{"title": "제한 기사", "publisher": "언론사", "url": SOURCE}]}

    def read(url):
        raise AssertionError("Manual excerpts must not fetch the publisher")

    monkeypatch.setattr(news_feed, "latest", feed)
    monkeypatch.setattr(article_body, "read_article", read)
    orch, store, sender = make()
    queue = FakeQueue()
    client = TestClient(api.create_app(api.Deps(queue, store, FakeTokens(), allow_dev_user_header=True)))
    selection = {"kind": "news", "id": SOURCE}
    excerpt = "사용자가 읽은 첫 문단입니다.\n\n비용은 추후 공개 예정입니다."
    for invalid in ("  \n", "가" * (c.NEWS_EXCERPT_MAX_LENGTH + 1)):
        assert client.post("/api/news/preview", headers=H, json={**selection, "user_excerpt": invalid}).status_code == 422

    preview = client.post("/api/news/preview", headers=H, json={**selection, "user_excerpt": f"  {excerpt}\n"}).json()
    assert preview["excerpt"] == excerpt and preview["content_status"] == "user_excerpt"
    assert preview["url"] == SOURCE and preview["publisher"] == "언론사"
    body = {"prepare_only": True, "selected_sources": [{**selection, "preview_id": preview["preview_id"]}]}
    assert client.post("/api/debates", json=body, headers=H).status_code == 202
    run(orch.handle(c.DebateRequest.model_validate(queue.sent[-1][2])))
    event = next(event for _, event in sender.sent if event["type"] == "debate.evidence_ready")
    evidence = event["payload"]["sources"][0]
    assert evidence["excerpt"] == excerpt and evidence["content_status"] == "user_excerpt"
