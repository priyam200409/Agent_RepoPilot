
import base64
import json
from contextlib import contextmanager

import httpx
import pytest

import backend.app.github_loader as loader
from backend.app.github_loader import (
    MAX_FILE_SIZE,
    MAX_FILE_RESPONSE_SIZE,
    MAX_METADATA_RESPONSE_SIZE,
    MAX_TREE_RESPONSE_SIZE,
    fetch_file_content,
    filter_analyzable_files,
    is_text_file,
    parse_github_url,
)


class FakeStreamResponse:
    def __init__(
        self,
        body=b"",
        *,
        status_code=200,
        headers=None,
        chunks=None,
    ):
        self.status_code = status_code
        self.headers = headers or {}
        self.request = httpx.Request(
            "GET",
            "https://api.github.com/test",
        )
        self._body = body
        self._chunks = chunks if chunks is not None else [body]

    def raise_for_status(self):
        response = httpx.Response(
            self.status_code,
            headers=self.headers,
            request=self.request,
        )
        response.raise_for_status()

    def iter_bytes(self):
        yield from self._chunks


def install_stream_mock(monkeypatch, response):
    @contextmanager
    def fake_stream(*args, **kwargs):
        yield response

    monkeypatch.setattr(loader.httpx, "stream", fake_stream)


def make_json_response(data):
    return FakeStreamResponse(
        json.dumps(data).encode("utf-8"),
        headers={"content-type": "application/json"},
    )


def test_parse_github_url():
    assert parse_github_url(
        "https://github.com/priyam200409/Agent_RepoPilot"
    ) == ("priyam200409", "Agent_RepoPilot")


def test_parse_github_url_accepts_git_suffix():
    assert parse_github_url(
        "https://github.com/priyam200409/Agent_RepoPilot.git"
    ) == ("priyam200409", "Agent_RepoPilot")


@pytest.mark.parametrize(
    "url",
    [
        "https://google.com/test",
        "https://github.com.evil.com/user/repo",
        "https://user@github.com/user/repo",
        "https://github.com:8443/user/repo",
        "https://github.com/user/repo?tab=readme",
        "https://github.com/user/repo#readme",
        "https://github.com/user/repo/extra",
        "https://github.com/user/%2e%2e",
        "ftp://github.com/user/repo",
        "",
    ],
)
def test_parse_github_url_rejects_invalid_urls(url):
    with pytest.raises(ValueError):
        parse_github_url(url)


def test_parse_github_url_accepts_www_hostname():
    assert parse_github_url(
        "https://www.github.com/owner/repo"
    ) == ("owner", "repo")


def test_is_text_file():
    assert is_text_file("backend/app/main.py")
    assert is_text_file("Dockerfile")
    assert not is_text_file("assets/logo.png")


def test_filter_analyzable_files():
    files = [
        {"path": "main.py", "size": 100},
        {"path": "README.md", "size": 200},
        {"path": "image.png", "size": 100},
        {"path": "large.py", "size": MAX_FILE_SIZE + 1},
    ]

    result = filter_analyzable_files(files)

    assert [file["path"] for file in result] == [
        "main.py",
        "README.md",
    ]


def test_filter_analyzable_files_rejects_invalid_metadata():
    files = [
        {"path": "valid.py", "size": 100},
        {"path": "negative.py", "size": -1},
        {"path": "unknown.py"},
        {"path": "string.py", "size": "100"},
        {"path": "boolean.py", "size": True},
        None,
    ]

    result = filter_analyzable_files(files)

    assert [file["path"] for file in result] == ["valid.py"]


def test_filter_analyzable_files_accepts_maximum_file_size():
    files = [{"path": "main.py", "size": MAX_FILE_SIZE}]

    assert filter_analyzable_files(files) == files


def test_fetch_file_content_rejects_invalid_base64(monkeypatch):
    response = make_json_response(
        {"encoding": "base64", "content": "%%%invalid%%%"}
    )
    install_stream_mock(monkeypatch, response)

    with pytest.raises(ValueError, match="Invalid Base64"):
        fetch_file_content("owner", "repo", "main.py")


def test_fetch_file_content_rejects_non_utf8(monkeypatch):
    response = make_json_response(
        {
            "encoding": "base64",
            "content": base64.b64encode(b"\xff").decode(),
        }
    )
    install_stream_mock(monkeypatch, response)

    with pytest.raises(ValueError, match="valid UTF-8"):
        fetch_file_content("owner", "repo", "main.py")


def test_fetch_file_content_rejects_oversized_content(monkeypatch):
    oversized = b"a" * (MAX_FILE_SIZE + 1)
    response = make_json_response(
        {
            "encoding": "base64",
            "content": base64.b64encode(oversized).decode(),
        }
    )
    install_stream_mock(monkeypatch, response)

    with pytest.raises(ValueError, match="exceeds"):
        fetch_file_content("owner", "repo", "main.py")


def test_fetch_file_content_accepts_valid_base64_with_whitespace(
    monkeypatch,
):
    response = make_json_response(
        {
            "encoding": "base64",
            "content": "aGVs\nbG8=\n",
        }
    )
    install_stream_mock(monkeypatch, response)

    assert fetch_file_content("owner", "repo", "main.py") == "hello"


def test_fetch_file_content_propagates_http_error(monkeypatch):
    response = FakeStreamResponse(status_code=403)
    install_stream_mock(monkeypatch, response)

    with pytest.raises(httpx.HTTPStatusError):
        fetch_file_content("owner", "repo", "main.py")


def test_repository_tree_rejects_truncated_response(monkeypatch):
    response = make_json_response(
        {"truncated": True, "tree": []}
    )
    install_stream_mock(monkeypatch, response)

    with pytest.raises(ValueError, match="too large"):
        loader.fetch_repository_tree("owner", "repo", "main")


def test_repository_tree_rejects_file_limit(monkeypatch):
    response = make_json_response(
        {
            "truncated": False,
            "tree": [
                {
                    "type": "blob",
                    "path": f"file{i}.py",
                    "size": 1,
                }
                for i in range(loader.MAX_FILES + 1)
            ],
        }
    )
    install_stream_mock(monkeypatch, response)

    with pytest.raises(ValueError, match="file limit"):
        loader.fetch_repository_tree("owner", "repo", "main")


def test_bounded_response_rejects_oversized_content_length(
    monkeypatch,
):
    response = FakeStreamResponse(
        b"",
        headers={
            "content-length": str(MAX_METADATA_RESPONSE_SIZE + 1)
        },
    )
    install_stream_mock(monkeypatch, response)

    with pytest.raises(ValueError, match="size limit"):
        loader.get_bounded_response(
            "https://api.github.com/test",
            max_response_size=MAX_METADATA_RESPONSE_SIZE,
            timeout=10,
        )


@pytest.mark.parametrize(
    ("limit", "constant"),
    [
        (MAX_METADATA_RESPONSE_SIZE, MAX_METADATA_RESPONSE_SIZE),
        (MAX_TREE_RESPONSE_SIZE, MAX_TREE_RESPONSE_SIZE),
        (MAX_FILE_RESPONSE_SIZE, MAX_FILE_RESPONSE_SIZE),
    ],
)
def test_response_limits_are_positive_and_configured(limit, constant):
    assert limit == constant
    assert limit > 0


def test_bounded_response_rejects_oversized_stream_without_length(
    monkeypatch,
):
    response = FakeStreamResponse(
        chunks=[b"a" * 8, b"b" * 8],
    )
    install_stream_mock(monkeypatch, response)

    with pytest.raises(ValueError, match="size limit"):
        loader.get_bounded_response(
            "https://api.github.com/test",
            max_response_size=10,
            timeout=10,
        )


def test_bounded_response_accepts_body_within_limit(monkeypatch):
    response = FakeStreamResponse(
        chunks=[b"hello", b" world"]
    )
    install_stream_mock(monkeypatch, response)

    result = loader.get_bounded_response(
        "https://api.github.com/test",
        max_response_size=20,
        timeout=10,
    )

    assert result.content == b"hello world"


def test_build_snapshot_rejects_total_content_limit(monkeypatch):
    monkeypatch.setattr(
        loader,
        "parse_github_url",
        lambda url: ("owner", "repo"),
    )
    monkeypatch.setattr(
        loader,
        "fetch_repository_metadata",
        lambda owner, repo, *, client: {
            "owner": owner,
            "repository": repo,
            "default_branch": "main",
        },
    )
    monkeypatch.setattr(
        loader,
        "fetch_repository_tree",
        lambda *args, client: [
            {"path": "first.py", "size": 10, "type": "blob"},
            {"path": "second.py", "size": 10, "type": "blob"},
        ],
    )

    content = "x" * (loader.MAX_TOTAL_CONTENT_SIZE // 2 + 1)
    monkeypatch.setattr(
        loader,
        "fetch_file_content",
        lambda *args, client: content,
    )

    with pytest.raises(ValueError, match="total content-size limit"):
        loader.build_repository_snapshot(
            "https://github.com/owner/repo"
        )


def test_fetch_repository_metadata_translates_404_to_not_found(
    monkeypatch,
):
    response = FakeStreamResponse(status_code=404)
    install_stream_mock(monkeypatch, response)

    with pytest.raises(
        ValueError,
        match="GitHub repository not found",
    ):
        loader.fetch_repository_metadata("owner", "missing")


@pytest.mark.parametrize("private,visibility", [(True, "private"), (False, "internal"), (None, None)])
def test_rejects_unverified_repository_visibility(monkeypatch, private, visibility):
    install_stream_mock(monkeypatch, make_json_response({
        "owner": {"login": "demo"}, "name": "repo", "default_branch": "main",
        "private": private, "visibility": visibility,
    }))
    with pytest.raises(ValueError, match="Only public"):
        loader.fetch_repository_metadata("demo", "repo")


def test_public_repository_metadata(monkeypatch):
    install_stream_mock(monkeypatch, make_json_response({
        "owner": {"login": "demo"}, "name": "repo", "default_branch": "main",
        "private": False, "visibility": "public",
    }))
    assert loader.fetch_repository_metadata("demo", "repo")["repository"] == "repo"


@pytest.mark.parametrize("path,reason", [
    ("src/node_modules/x/main.js", "generated"),
    ("DIST/main.js", "generated"),
    ("src/.env.production.json", "sensitive"),
    ("credentials.json", "sensitive"),
    ("../outside.py", "invalid"),
    ("src/building/app.py", None),
])
def test_file_filter_reasons(path, reason):
    assert loader.skip_reason({"path": path, "size": 5}) == reason


def test_symlinks_are_never_download_candidates():
    assert not filter_analyzable_files([{"path": "link.py", "mode": "120000", "size": 5}])


def test_snapshot_counts_skips_before_fetch(monkeypatch):
    files = ["main.py", "dist/app.js", ".env", "logo.png", "other.py"]
    monkeypatch.setattr(loader, "MAX_TOTAL_CONTENT_SIZE", 1)
    monkeypatch.setattr(loader, "fetch_repository_metadata", lambda *_, client: {
        "owner": "demo", "repository": "repo", "default_branch": "main",
    })
    monkeypatch.setattr(loader, "fetch_repository_tree", lambda *_, client: [
        {"path": path, "size": 1} for path in files
    ])

    def fetch(owner, repo, path, revision, *, client):
        assert path == "main.py"
        return "a"

    monkeypatch.setattr(loader, "fetch_file_content", fetch)
    snapshot = loader.build_repository_snapshot("https://github.com/demo/repo")
    assert len(snapshot.files) == 1
    assert snapshot.skipped == {"generated": 1, "sensitive": 1, "unsupported": 1, "budget": 1}


def test_hygiene_metadata_uses_only_boolean_indicators():
    tree = [{"path": p} for p in (".env.example", ".gitignore", ".github/SECURITY.md", "web/yarn.lock")]
    assert loader.hygiene_signals(tree) == {
        "tracked_env": False, "root_gitignore": True,
        "security_policy": True, "dependency_lock": True,
    }
    assert loader.hygiene_signals([{"path": "backend/.env.local"}])["tracked_env"]


def test_snapshot_fetches_tree_revision_and_rejects_mismatch(monkeypatch):
    revision = "a" * 40
    calls = []

    def fake_response(url, **kwargs):
        calls.append(url)
        return httpx.Response(200, json={"sha": "b" * 40, "encoding": "base64", "content": ""})

    monkeypatch.setattr(loader, "get_bounded_response", fake_response)
    with pytest.raises(ValueError, match="revision mismatch"):
        fetch_file_content("owner", "repo", "app.py", revision)
    assert calls == ["https://api.github.com/repos/owner/repo/git/blobs/" + revision]


def test_optional_auth_is_request_scoped_and_restricted_to_github(monkeypatch):
    calls = []

    @contextmanager
    def stream(method, url, **kwargs):
        calls.append(kwargs)
        yield FakeStreamResponse(b"ok")

    monkeypatch.setattr(loader.httpx, "stream", stream)
    monkeypatch.setenv("GITHUB_TOKEN", " mock-only ")
    url = "https://api.github.com/repos/demo/example"
    loader.get_bounded_response(url, max_response_size=10, timeout=10)
    for bad in ("https://api.github.com.invalid/test", "https://api.github.com@invalid/test",
                "http://api.github.com/test"):
        with pytest.raises(ValueError, match="GitHub API URL"):
            loader.get_bounded_response(bad, max_response_size=10, timeout=10)
    monkeypatch.delenv("GITHUB_TOKEN")
    loader.get_bounded_response(url, max_response_size=10, timeout=10)
    assert len(calls) == 2
    assert calls[0]["headers"]["Authorization"] == "Bearer mock-only"
    assert not calls[0]["follow_redirects"]
    assert "Authorization" not in calls[1]["headers"]
    assert "Authorization" not in loader.API_HEADERS


def test_snapshot_reuses_one_client_and_only_verified_blobs(monkeypatch):
    revision = "a" * 40
    paths = ["one.py", "two.py", "dist/ignored.js"]
    clients = []
    requests = []
    original = httpx.Client

    def respond(request):
        path = request.url.path
        requests.append(path)
        if path == "/repos/demo/repo":
            data = {"owner": {"login": "demo"}, "name": "repo",
                    "default_branch": "main", "private": False, "visibility": "public"}
        elif path == "/repos/demo/repo/git/trees/main":
            data = {"tree": [{"type": "blob", "path": name, "size": 2, "sha": revision}
                             for name in paths]}
        else:
            assert path == f"/repos/demo/repo/git/blobs/{revision}"
            data = {"sha": revision, "encoding": "base64", "content": "aGk="}
        return httpx.Response(200, json=data)

    def make_client(**kwargs):
        client = original(transport=httpx.MockTransport(respond), **kwargs)
        clients.append(client)
        return client

    monkeypatch.setattr(loader, "get_github_token", lambda: None)
    monkeypatch.setattr(loader.httpx, "Client", make_client)
    url = "https://github.com/demo/repo"
    snapshot = loader.build_repository_snapshot(url)
    assert [(f.path, f.content) for f in snapshot.files] == [("one.py", "hi"), ("two.py", "hi")]
    assert snapshot.skipped == {"generated": 1}
    assert len(requests) == 3 and len(clients) == 1 and clients[0].is_closed

    # A fresh snapshot downloads again and enforces the budget on both paths.
    monkeypatch.setattr(loader, "MAX_TOTAL_CONTENT_SIZE", 3)
    with pytest.raises(ValueError, match="total content-size limit"):
        loader.build_repository_snapshot(url)
    assert len(requests) == 6 and len(clients) == 2 and clients[1].is_closed


def test_parallel_blobs_preserve_order(monkeypatch):
    from threading import Barrier
    gate = Barrier(3, timeout=4)
    monkeypatch.setattr(loader, "fetch_repository_metadata", lambda *a, **kw: {
        "owner": "o", "repository": "r", "default_branch": "main"})
    monkeypatch.setattr(loader, "fetch_repository_tree", lambda *a, **kw: [
        {"path": f"{i}.py", "size": 1, "sha": str(i)*40} for i in range(3)])

    def read(owner, repo, path, sha, *, client):
        gate.wait()
        return path[0]

    monkeypatch.setattr(loader, "fetch_file_content", read)
    result = loader.build_repository_snapshot("https://github.com/o/r")
    assert [file.content for file in result.files] == ["0", "1", "2"]
