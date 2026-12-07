from fastapi.testclient import TestClient

import main

client = TestClient(main.app, base_url="http://localhost")


def test_refuses_foreign_host_and_origin():
    assert client.post("/api/chat", json={"message": "hi"}, headers={"host": "evil.test"}).status_code == 400
    assert client.post("/api/chat", json={"message": "hi"}, headers={"origin": "http://evil.test"}).status_code == 403


def test_refuses_bad_input():
    assert client.post("/api/chat", json={"message": ""}).status_code == 422
    assert client.post("/api/chat", json={"message": "hi", "session_id": "--help"}).status_code == 422


def test_streams_cli_output_with_message_on_stdin(tmp_path, monkeypatch):
    fake = tmp_path / "claude"
    fake.write_text("#!/bin/sh\ncat\n")
    fake.chmod(0o755)
    monkeypatch.setattr(main, "CLAUDE", str(fake))
    assert client.post("/api/chat", json={"message": "--version"}).text == "--version"


def test_reports_missing_cli(monkeypatch):
    monkeypatch.setattr(main, "CLAUDE", "/nope/claude")
    assert '"is_error": true' in client.post("/api/chat", json={"message": "hi"}).text
