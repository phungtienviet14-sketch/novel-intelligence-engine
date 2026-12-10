import json
import logging

from nie_core.logging import JsonFormatter, RedactingFilter, redact, request_id_var


def _record(msg: str, **extra: object) -> logging.LogRecord:
    record = logging.LogRecord("t", logging.INFO, __file__, 1, msg, (), None)
    for key, value in extra.items():
        setattr(record, key, value)
    return record


def test_redacts_openai_style_keys():
    assert "sk-abcdef1234567890" not in redact("key is sk-abcdef1234567890 ok")


def test_redacts_bearer_tokens():
    out = redact("Authorization: Bearer abcdefghijklmnop1234")
    assert "abcdefghijklmnop1234" not in out


def test_redacts_key_value_pairs():
    out = redact('api_key=hunter2hunter2 password: "p4ssw0rd" token=abc123')
    assert "hunter2hunter2" not in out
    assert "p4ssw0rd" not in out
    assert "abc123" not in out


def test_redacts_url_passwords():
    out = redact("postgresql://nie:supersecret@db:5432/nie")
    assert "supersecret" not in out
    assert "nie:" in out


def test_plain_text_is_unchanged():
    assert redact("chapter 12 imported in 35 ms") == "chapter 12 imported in 35 ms"


def test_json_formatter_outputs_context_and_extras():
    token = request_id_var.set("req-123")
    try:
        record = _record("hello", project="p1", api_key="dummyvalue1")
        payload = json.loads(JsonFormatter().format(record))
    finally:
        request_id_var.reset(token)
    assert payload["msg"] == "hello"
    assert payload["level"] == "INFO"
    assert payload["request_id"] == "req-123"
    assert payload["project"] == "p1"
    assert payload["api_key"] == "[REDACTED]"
    assert "ts" in payload


def test_filter_redacts_formatted_message():
    record = logging.LogRecord("t", logging.INFO, __file__, 1, "token=%s", ("abcd1234efgh",), None)
    assert RedactingFilter().filter(record)
    assert "abcd1234efgh" not in record.getMessage()


def test_non_ascii_is_preserved_in_json():
    payload = json.loads(JsonFormatter().format(_record("Cổ Chân Nhân")))
    assert payload["msg"] == "Cổ Chân Nhân"
