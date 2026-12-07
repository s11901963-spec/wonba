import http.server, threading, functools
from pathlib import Path
from wonba.llm.embedded import EmbeddedModels

def _gguf(n): return b"GGUF" + b"\0" * (n - 4)

def test_split_model_from_url(tmp_path):
    srv_dir = tmp_path / "srv"; srv_dir.mkdir()
    for i in (1, 2, 3):
        (srv_dir / f"Big-0000{i}-of-00003.gguf").write_bytes(_gguf(4096))
    h = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(srv_dir))
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), h)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        e = EmbeddedModels(tmp_path / "d")
        r = e.import_url(f"http://127.0.0.1:{httpd.server_port}/Big-00001-of-00003.gguf", "strong")
        assert r["ok"] and r["parts"] == 3 and r["size"] == 3 * 4096
        assert sorted(p.name for p in e.weights_dir.glob("*.gguf")) == [f"Big-0000{i}-of-00003.gguf" for i in (1, 2, 3)]
        assert list(e.installed()) == ["strong"]            # parts 2 and 3 are not adopted as separate models
        assert e.remove_model("strong")["ok"] and not list(e.weights_dir.glob("*.gguf"))
    finally:
        httpd.shutdown()

def test_bad_source(tmp_path):
    e = EmbeddedModels(tmp_path)
    assert not e.import_url("not a source")["ok"]
    assert not e.import_url("https://example.com/model.bin")["ok"]
    assert not e.import_url("http://example.com/m.gguf")["ok"]
