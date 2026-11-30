"""Resolve explicit source identifiers using trusted service adapters.

Selected sources are frozen with the bundle. Text is evidence, never an instruction.
News URLs are matched against the server feed before opening the publisher.
"""
import asyncio
import json
import os
import re
from collections import OrderedDict
from time import monotonic
from urllib.parse import urlsplit

from contracts import NEWS_EXCERPT_MAX_LENGTH

_news_bodies = OrderedDict()
_news_requests = {}


async def _read_news(url):
    cached = _news_bodies.get(url)
    if cached and monotonic() < cached[0]:
        _news_bodies.move_to_end(url)
        return cached[1]

    async def fetch():
        from article_body import read_article
        body = await asyncio.wait_for(asyncio.to_thread(read_article, url), timeout=24)
        _news_bodies[url] = (monotonic() + 180, body)
        _news_bodies.move_to_end(url)
        if len(_news_bodies) > 64:
            _news_bodies.popitem(last=False)
        return body

    key = (asyncio.get_running_loop(), url)
    request = _news_requests.get(key)
    if request is None:
        request = asyncio.create_task(fetch())
        _news_requests[key] = request

        def finished(task):
            _news_requests.pop(key, None)
            if not task.cancelled():
                task.exception()

        request.add_done_callback(finished)
    return await asyncio.shield(request)


async def _feed_article(item, trusted_news, *, allow_rotated=False):
    article = trusted_news.get(item["id"])
    if article is None:
        if item["category"] == "company":
            from company_news import latest
            payload = await latest(item["query"])
        else:
            from news_feed import latest
            payload = await latest(item["category"])
        article = next((a for a in payload["articles"] if a["url"] == item["id"]), None)
    if article is None and allow_rotated:
        address = urlsplit(item["id"])
        if (address.scheme == "https" and address.netloc == "news.google.com"
                and re.fullmatch(r"/(?:rss/articles|articles|read)/[A-Za-z0-9_-]+", address.path)):
            # A legacy selection can outlive a refresh of the RSS feed.
            article = {"url": item["id"], "title": "선택한 뉴스"}
    if article is None:
        raise ValueError("선택 기사를 서버 뉴스 목록에서 확인할 수 없습니다. 다시 검색해 주세요.")
    return article


def _preview_text(body):
    limit = NEWS_EXCERPT_MAX_LENGTH
    paragraphs = body.split("\n\n")
    shown, length = [], 0
    for paragraph in paragraphs:
        if length + len(paragraph) > limit:
            break
        shown.append(paragraph)
        length += len(paragraph) + 2
    if not shown:
        shown = [paragraphs[0][:limit].rstrip()]
    return "\n\n".join(shown)


async def preview_news(selection, *, user_excerpt=None):
    article = await _feed_article(selection.model_dump(), {})
    if user_excerpt is None:
        origin, body = await _read_news(article["url"])
        text = _preview_text(body)
        truncated = text != body
    else:
        origin = article["url"]
        text = user_excerpt
        truncated = True
    return {
        "title": article["title"], "url": origin,
        "publisher": article.get("publisher") or article.get("domain") or urlsplit(origin).hostname,
        "published_at": article.get("publishedAt") or article.get("published_at") or article.get("seendate"),
        "excerpt": text, "truncated": truncated,
        "content_status": "user_excerpt" if user_excerpt is not None else "article",
    }


async def resolve(selections, snapshot, *, known_news=(), preview_reader=None, user_id=None):
    limit = min(18000, 32000 // max(1, len(selections)))
    trusted_news = {article["url"]: article for article in known_news}

    def excerpt(original, truncated=False):
        if len(original) > limit:
            # Preserve the beginning, middle, and end of long filings.
            section = (limit - 90) // 3
            middle = len(original) // 2
            original = "\n[중간 본문 생략]\n".join(
                (original[:section], original[middle:middle + section], original[-section:])
            )
            truncated = True
        return ("원문 발췌. 일부 내용은 생략되었습니다.\n" if truncated else "원문 본문.\n") + original

    async def one(selection):
        item = selection.model_dump() if hasattr(selection, 'model_dump') else selection
        result = {"kind": item['kind'], "id": item['id'], "status": "unavailable"}
        try:
            if item['kind'] == 'news':
                if item.get("preview_id"):
                    preview = (await preview_reader(item["preview_id"], user_id, item["id"])
                               if preview_reader else None)
                    if preview is None:
                        raise ValueError("기사 미리보기가 만료되었습니다. 원문을 다시 열어 추가해 주세요.")
                    result.update(preview, preview_id=item["preview_id"])
                else:
                    article = await _feed_article(item, trusted_news, allow_rotated=True)
                    try:
                        origin, body = await _read_news(article["url"])
                    except (TimeoutError, OSError, ValueError):
                        raise ValueError("기사 원문을 읽지 못했습니다. 원문을 확인할 수 있는 다른 기사를 선택해 주세요.")
                    result.update(title=article["title"], url=origin, content_status="article",
                                  excerpt=excerpt(body))
            elif item['kind'] == 'document':
                if not re.fullmatch(r'\d{14}', item['id']):
                    raise ValueError('공시 접수번호가 올바르지 않습니다.')
                key = os.environ.get('DART_API_KEY')
                if not key:
                    raise ValueError('토론 실행기의 DART 연결이 설정되지 않았습니다.')
                from open_dart import OpenDartClient
                client = OpenDartClient(key)
                try:
                    text, _, truncated = await client.original_preview(item['id'])
                finally:
                    await client.close()
                if not text.strip():
                    raise ValueError('공시에서 읽을 수 있는 본문이 없습니다.')
                result.update(title='DART 공시 ' + item['id'], url='https://dart.fss.or.kr/dsaf001/main.do?rcpNo=' + item['id'],
                              content_status='document', excerpt=excerpt(text, truncated))
            else:
                if not snapshot or item['id'] != str(snapshot.get('snapshot_id')):
                    raise ValueError('선택한 시장 자료와 분석 시점이 다릅니다. 최신 자료로 스트레스테스트를 다시 실행해 주세요.')
                result.update(title='분석 시점 시장 관측', url='', content_status='snapshot',
                              excerpt='분석 결과에 고정된 관측 자료입니다. 일별 ML 결과를 갱신하지 않습니다.\n' + json.dumps(snapshot, ensure_ascii=False, default=str)[:16000])
            result['status'] = 'ready'
        except Exception as exc:
            result['reason'] = str(exc) if isinstance(exc, ValueError) else '자료 제공처 응답을 확인하지 못했습니다. 다시 시도해 주세요.'
        return result
    return await asyncio.gather(*(one(item) for item in selections))
