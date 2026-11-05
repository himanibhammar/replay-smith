"""Comprehensive unit tests for HAR 1.2 traffic parser."""

from pathlib import Path
import pytest
from replaysmith.engine.ingestion.parsers.har_parser import HAR12Parser

FIXTURES_DIR = Path(__file__).parent / "fixtures" / "har"


@pytest.fixture
def parser() -> HAR12Parser:
    return HAR12Parser()


def test_parse_valid_single_entry(parser: HAR12Parser) -> None:
    har_content = {
        "log": {
            "version": "1.2",
            "creator": {"name": "Test", "version": "1.0"},
            "entries": [
                {
                    "startedDateTime": "2026-11-05T10:00:00.000Z",
                    "time": 50.0,
                    "request": {
                        "method": "GET",
                        "url": "https://api.test.com/v1/ping",
                        "httpVersion": "HTTP/1.1",
                        "headers": [{"name": "Accept", "value": "application/json"}],
                        "queryString": [{"name": "test", "value": "1"}],
                        "cookies": [{"name": "c1", "value": "v1"}],
                        "headersSize": 100,
                        "bodySize": 0,
                    },
                    "response": {
                        "status": 200,
                        "statusText": "OK",
                        "httpVersion": "HTTP/1.1",
                        "headers": [{"name": "Content-Type", "value": "application/json"}],
                        "cookies": [],
                        "content": {"size": 15, "mimeType": "application/json", "text": "{\"ok\":true}"},
                        "redirectURL": "",
                        "headersSize": 100,
                        "bodySize": 15,
                    },
                    "timings": {"send": 5.0, "wait": 40.0, "receive": 5.0},
                }
            ],
        }
    }
    result = parser.parse(har_content)
    assert result.is_successful is True
    assert len(result.interactions) == 1
    assert result.target_origin == "https://api.test.com"
    inter = result.interactions[0]
    assert inter.request.method == "GET"
    assert inter.request.normalized_url == "https://api.test.com/v1/ping?test=1"
    assert inter.request.query_params[0].name == "test"
    assert inter.request.cookies[0].name == "c1"
    assert inter.response is not None
    assert inter.response.status_code == 200
    assert inter.response.body.json_payload == {"ok": True}
    assert inter.duration_ms == 50.0


def test_parse_generic_rest_fixture(parser: HAR12Parser) -> None:
    fixture_path = FIXTURES_DIR / "generic_rest.har"
    content = fixture_path.read_text(encoding="utf-8")
    result = parser.parse(content)
    assert result.is_successful is True
    assert len(result.interactions) == 5
    assert result.target_origin == "https://api.example.com"
    methods = [i.request.method for i in result.interactions]
    assert methods == ["GET", "POST", "GET", "PUT", "DELETE"]


def test_parse_empty_entries_list(parser: HAR12Parser) -> None:
    har_content = {"log": {"version": "1.2", "creator": {"name": "T", "version": "1"}, "entries": []}}
    result = parser.parse(har_content)
    assert result.is_successful is False
    assert any("contains zero entries" in err for err in result.errors)


def test_parse_malformed_json(parser: HAR12Parser) -> None:
    result = parser.parse("{malformed-json-here]")
    assert result.is_successful is False
    assert any("Malformed JSON in HAR archive" in err for err in result.errors)


def test_parse_missing_required_fields(parser: HAR12Parser) -> None:
    # Missing 'log'
    res1 = parser.parse({"foo": "bar"})
    assert res1.is_successful is False
    assert any("Missing or invalid 'log' root container" in err for err in res1.errors)

    # Missing 'entries' inside 'log'
    res2 = parser.parse({"log": {"version": "1.2"}})
    assert res2.is_successful is False
    assert any("missing the required 'entries' field" in err for err in res2.errors)


def test_incomplete_response_handling(parser: HAR12Parser) -> None:
    fixture_path = FIXTURES_DIR / "incomplete_responses.har"
    content = fixture_path.read_text(encoding="utf-8")
    result = parser.parse(content)
    assert result.is_successful is True
    assert len(result.interactions) == 2
    timeout_inter = result.interactions[0]
    assert timeout_inter.response.is_incomplete is True
    assert timeout_inter.response.status_code == 0
    assert len(result.warnings) > 0


def test_redirect_chain_handling(parser: HAR12Parser) -> None:
    fixture_path = FIXTURES_DIR / "redirect_chain.har"
    content = fixture_path.read_text(encoding="utf-8")
    result = parser.parse(content)
    assert result.is_successful is True
    assert len(result.interactions) == 3
    assert result.interactions[0].response.status_code == 301
    assert result.interactions[0].response.redirect_url == "https://example.com/new-page"
    assert result.interactions[1].response.status_code == 302
    assert result.interactions[1].response.redirect_url == "https://example.com/target"


def test_binary_and_multipart_handling(parser: HAR12Parser) -> None:
    fixture_path = FIXTURES_DIR / "multipart_and_binary.har"
    content = fixture_path.read_text(encoding="utf-8")
    result = parser.parse(content)
    assert result.is_successful is True
    assert len(result.interactions) == 2

    # Multipart entry
    multipart_inter = result.interactions[0]
    assert multipart_inter.request.body.mime_type.startswith("multipart/form-data")
    assert multipart_inter.request.body.form_data.get("user_id") == "12345"

    # Binary base64 response
    binary_inter = result.interactions[1]
    assert binary_inter.response.body.is_binary is True
    assert binary_inter.response.body.encoding == "base64"
    assert binary_inter.is_api_call is False  # png is classified as non-API static asset


def test_dominant_host_determination(parser: HAR12Parser) -> None:
    fixture_path = FIXTURES_DIR / "demoshop_motivating.har"
    content = fixture_path.read_text(encoding="utf-8")
    result = parser.parse(content)
    assert result.is_successful is True
    assert len(result.interactions) == 10
    assert result.target_origin == "http://localhost:8001"
