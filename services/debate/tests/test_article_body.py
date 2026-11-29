import article_body as article


def test_plain_http_publisher_link_is_upgraded_before_connect(monkeypatch):
    seen = []
    class Response:
        status = 200
        headers = __import__('email.message', fromlist=['Message']).Message()
        headers['Content-Type'] = 'text/html; charset=utf-8'
        def getheader(self, key): return None
        def read1(self, size):
            if getattr(self, 'done', False): return b''
            self.done = True
            return ('<div id="article_text">'+('실제 기사 본문입니다. '*30)+'</div>').encode()
    class Connection:
        def __init__(self, host, **kwargs): seen.append(host)
        def request(self, *args, **kwargs): pass
        def getresponse(self): return Response()
        def close(self): pass
    monkeypatch.setattr(article, '_PublicHTTPS', Connection)
    url, body = article.read_article('http://publisher.example/news?id=1')
    assert url == 'https://publisher.example/news?id=1'
    assert seen == ['publisher.example'] and '실제 기사 본문' in body
