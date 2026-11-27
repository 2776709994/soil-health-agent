import io
import json

from engine import baidu_search


def test_baidu_reports_missing_credential(monkeypatch):
    monkeypatch.setattr(baidu_search, "baidu_api_key", lambda: "")
    assert baidu_search.search_web("盐碱地")["status"] == "unconfigured"


def test_baidu_shapes_results_and_keeps_source_links(monkeypatch):
    monkeypatch.setattr(baidu_search, "baidu_api_key", lambda: "test-credential")
    data = {"references": [
        {"title": "无效链接", "url": "javascript:alert(1)"},
        {"title": "原始发布", "url": "https://example.com/standard", "content": "测试摘要", "date": "2026-11-20"},
    ]}

    class SearchEndpoint:
        def open(self, request, *, timeout):
            assert request.full_url == baidu_search.ENDPOINT
            assert request.get_header("Authorization") == "Bearer test-credential"
            payload = json.loads(request.data)
            assert payload["messages"] == [{"role": "user", "content": "盐碱地"}]
            assert payload["resource_type_filter"] == [{"type": "web", "top_k": 1}]
            return io.BytesIO(json.dumps(data).encode())

    monkeypatch.setattr(baidu_search, "build_opener", lambda _: SearchEndpoint())
    result = baidu_search.search_web(" 盐碱地 ", count=1)
    assert result == {"status": "ok", "source": "百度搜索", "results": [{
        "title": "原始发布", "url": "https://example.com/standard",
        "website": "example.com", "date": "2026-11-20", "snippet": "测试摘要",
    }]}
