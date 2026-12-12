import json
from unittest.mock import MagicMock, Mock

import pytest
from oci.exceptions import ServiceError
from oci.generative_ai_inference import models

from extractor import vision
from extractor.worker import DocumentWorker
from scripts.sample_zip import sample_pdf


def _field(key, label, kind="string", applicability="required"):
    return {"key": key, "labels": [label], "label": label, "type": kind, "applicability": applicability}


def _fallback(monkeypatch, responses, *, model="meta.llama-test-vision", **settings):
    connection, signer, client = Mock(), Mock(), Mock()
    cursor = Mock()
    context = MagicMock()
    context.__enter__.return_value = cursor
    connection.cursor.return_value = context
    cursor.fetchone.return_value = (json.dumps({
        "enabled": "Y", "region": "us-ashburn-1", "model": model,
        "compartment": "ocid1.compartment.oc1..example", **settings,
    }),)
    client.chat.side_effect = responses
    factory = Mock(return_value=client)
    monkeypatch.setattr(vision, "GenerativeAiInferenceClient", factory)
    return vision.VisionFallback(connection, signer), cursor, client, factory


def _response(data, *, cohere=False):
    text = json.dumps(data) if not isinstance(data, str) else data
    if cohere:
        response = models.CohereChatResponseV2(finish_reason="COMPLETE", message=models.CohereAssistantMessageV2(
            content=[models.CohereTextContentV2(text=text)]))
    else:
        response = models.GenericChatResponse(choices=[models.ChatChoice(finish_reason="stop",
            message=models.AssistantMessage(content=[models.TextContent(text=text)]))])
    return Mock(data=Mock(chat_response=response))


@pytest.mark.parametrize("response,status", [
    (Mock(), "vision_ready"),
    (ServiceError(404, "NotAuthorizedOrNotFound", {}, "unavailable"), "vision_access_denied"),
])
def test_gemini_access_check_only_sends_fixed_text(monkeypatch, response, status):
    fallback, _, client, factory = _fallback(monkeypatch, [response], enabled="N")
    assert vision.probe_gemini(fallback.connection, fallback.signer) == status
    assert factory.call_args.kwargs["signer"] is fallback.signer
    details, = client.chat.call_args.args
    assert details.compartment_id == "ocid1.compartment.oc1..example"
    assert details.serving_mode.model_id == "google.gemini-2.5-flash"
    assert details.serving_mode.serving_type == "ON_DEMAND"
    message, = details.chat_request.messages
    content, = message.content
    assert content.type == "TEXT" and content.text == "Reply OK."


@pytest.mark.parametrize("model", ["meta.llama-test-vision", "cohere.command-a-vision"])
def test_only_required_unresolved_fields_use_regional_on_demand_vision(monkeypatch, model):
    reply = _response({"amount": {"value": "$ 25.000,00", "evidence": "Total: $ 25.000,00"},
                       "date": {"value": "2026-13-40", "evidence": "Fecha: 2026-13-40"},
                       "keep": {"value": "DUPLICATE", "evidence": "No. DUPLICATE"},
                       "optional": {"value": "NEW", "evidence": "Optional: NEW"}},
                      cohere=model.startswith("cohere."))
    fallback, cursor, client, factory = _fallback(monkeypatch, [reply], model=model)
    fields = [_field("amount", "Total", "currency"), _field("date", "Fecha", "date"),
              _field("keep", "No."), _field("optional", "Optional", applicability="optional")]
    fields[0]["definition"] = "Final amount payable, excluding subtotals."
    initial = [{"key": "amount", "status": "absent"},
               {"key": "date", "status": "invalid", "page": 2, "original": "?"},
               {"key": "keep", "status": "found", "original": "ORIGINAL", "method": "native"},
               {"key": "optional", "status": "absent"}]
    results = initial.copy()
    render = Mock(return_value=[(2, b"synthetic-image")])
    fallback(results, {"fields": fields}, render)
    render.assert_called_once_with([2])
    cursor.execute.assert_called_once_with("select inv_data.inv_vision_settings.snapshot() from dual")
    assert factory.call_args.args == ({"region": "us-ashburn-1"},)
    assert factory.call_args.kwargs["timeout"] == (3, 12)
    assert results[0] == {"key": "amount", "status": "found", "page": 2, "method": "genai",
                          "original": "$ 25.000,00", "normalized": "25000.00", "currency": None,
                          "evidence": "Total: $ 25.000,00"}
    assert results[1:] == initial[1:]
    details, = client.chat.call_args.args
    assert details.compartment_id == "ocid1.compartment.oc1..example"
    assert details.serving_mode.serving_type == "ON_DEMAND"
    assert details.serving_mode.model_id == model
    assert details.chat_request.api_format == ("COHEREV2" if model.startswith("cohere.") else "GENERIC")
    text, image = details.chat_request.messages[1].content
    assert {f["key"] for f in json.loads(text.text)} == {"amount", "date"}
    assert json.loads(text.text)[0]["description"] == "Final amount payable, excluding subtotals."
    assert image.image_url.url == "data:image/jpeg;base64,c3ludGhldGljLWltYWdl"
    assert not details.chat_request.tools


@pytest.mark.parametrize("settings", [{"enabled": "N"}, {"region": "bad.host"},
                                       {"model": "ocid1.generativeaiendpoint.oc1..example"}])
def test_disabled_or_invalid_configuration_never_renders_or_creates_client(monkeypatch, settings):
    fallback, _, _, factory = _fallback(monkeypatch, [], **settings)
    render = Mock()
    result = {"key": "date", "status": "absent"}
    results = [result]
    fallback(results, {"fields": [_field("date", "Fecha", "date")]}, render)
    render.assert_not_called()
    factory.assert_not_called()
    assert results == [result]


def test_no_settings_read_when_required_fields_are_found_or_already_ambiguous(monkeypatch):
    fallback, cursor, _, factory = _fallback(monkeypatch, [])
    render = Mock()
    fallback([{"key": "name", "status": "found"}, {"key": "date", "status": "ambiguous"}],
             {"fields": [_field("name", "Name"), _field("date", "Fecha", "date")]}, render)
    cursor.execute.assert_not_called()
    render.assert_not_called()
    factory.assert_not_called()


@pytest.mark.parametrize("responses", [
    [_response({"item": {"value": "One", "evidence": "Product: One"}}),
     _response({"item": {"value": "Two", "evidence": "Product: Two"}})],
    [_response({"item": {"value": "One", "evidence": "Other label: One"}}), _response({})],
    [_response('{"item":{"value":"One","value":"Two","evidence":"Product: One"}}')],
    [_response('Extra text\n```json\n{"item":{"value":"One","evidence":"Product: One"}}\n```')],
    [_response({"item": {"value": "One", "evidence": "Product: One"}}),
     ServiceError(403, "Forbidden", {}, "document text must stay out of the log")],
])
def test_conflicting_unsupported_or_unavailable_vision_keeps_original_result(monkeypatch, caplog, responses):
    fallback, _, _, _ = _fallback(monkeypatch, responses)
    result = {"key": "item", "status": "absent"}
    results = [result]
    fallback(results, {"fields": [_field("item", "Product")]},
             lambda _: [(1, b"first"), (2, b"second")][:len(responses)])
    assert results == [result]
    assert "document text" not in caplog.text


@pytest.mark.parametrize(("alias", "method"), [("Factura", "genai"), ("Factura No.", "native")])
def test_worker_uses_vision_only_if_the_real_pdf_is_missing_the_required_field(monkeypatch, alias, method):
    fallback, _, client, _ = _fallback(monkeypatch, [_response(
        '```json\n{"item":{"value":"DEMO-001","evidence":"Factura No.: DEMO-001"}}\n```',
    )], model="google.gemini-2.5-flash")
    worker = DocumentWorker(vision=fallback)
    try:
        # The shorter alias lacks a deterministic match against the complete printed label.
        template = {"fields": [_field("item", alias), _field("optional", "Optional", applicability="optional")]}
        result, pages = worker.extract(sample_pdf(), template, on_stage=Mock())
    finally:
        worker.close()
    assert result[0]["method"] == method
    assert result[1]["status"] == "absent"
    assert result[0]["normalized"] == "DEMO-001"
    assert result[0]["page"] == pages[0][0] == 1
    if method == "genai":
        client.chat.assert_called_once()
        assert client.chat.call_args.args[0].chat_request.messages[1].content[1].image_url.url.startswith(
            "data:image/jpeg;base64,/9j/")
    else:
        client.chat.assert_not_called()
