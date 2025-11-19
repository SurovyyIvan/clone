import pytest
import respx
from httpx import Response
import openai
from openai import RateLimitError, APIStatusError, APITimeoutError
import json
import time
import uuid

from llm.providers.openai_client import OpenAIClient, LLMResponse, Usage, LLMClientError, LLMRateLimitError, LLMTimeoutError, LLMServiceError
from settings import settings

# Mock settings for testing
@pytest.fixture(autouse=True)
def mock_settings(monkeypatch):
    monkeypatch.setattr(settings, "OPENAI_API_KEY", "test_key")
    monkeypatch.setattr(settings, "OPENAI_BASE_URL", "http://mock.openai.com/v1")
    monkeypatch.setattr(settings, "OPENAI_DEFAULT_MODEL", "gpt-4.1-mini")
    monkeypatch.setattr(settings, "OPENAI_FALLBACK_MODEL", "gpt-4o-mini")
    monkeypatch.setattr(settings, "OPENAI_TIMEOUT_S", 1)
    monkeypatch.setattr(settings, "OPENAI_MAX_RETRIES", 3)
    monkeypatch.setattr(settings, "OPENAI_ORG", None)
    monkeypatch.setattr(settings, "OPENAI_COST_PER_TOKEN", {
        "gpt-4o-mini": {"prompt": 0.00000015, "completion": 0.0000006},
        "gpt-4.1-mini": {"prompt": 0.000001, "completion": 0.000003},
        "gpt-4.1-nano": {"prompt": 0.0000005, "completion": 0.0000015},
        "gpt-3.5-turbo": {"prompt": 0.0000005, "completion": 0.0000015},
    })

@pytest.fixture
def openai_client():
    return OpenAIClient()

@pytest.fixture(autouse=True)
def mock_sleep(monkeypatch):
    # Prevent actual time.sleep during tests
    monkeypatch.setattr(time, "sleep", lambda x: None)

# --- Test Cases ---

@respx.mock
def test_chat_non_streaming_success(openai_client):
    respx.post("http://mock.openai.com/v1/chat/completions").mock(
        return_value=Response(200, json={
            "choices": [{"message": {"content": "Hello World!"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            "model": "gpt-4.1-mini"
        })
    )
    
    metadata = {"trace_id": str(uuid.uuid4()), "user_id": 123}
    response = openai_client.chat(messages=[{"role": "user", "content": "Hi"}], metadata=metadata)

    assert isinstance(response, LLMResponse)
    assert response.content == "Hello World!"
    assert response.model == "gpt-4.1-mini"
    assert response.usage.prompt_tokens == 10
    assert response.usage.completion_tokens == 5
    assert response.usage.total_tokens == 15
    assert response.cost_usd is not None
    assert response.finish_reason == "stop"
    assert response.meta["trace_id"] == metadata["trace_id"]
    assert response.meta["user_id"] == metadata["user_id"]
    assert response.meta["retry_count"] == 0
    assert response.meta["fallback_used"] == False
    assert response.raw is not None

@respx.mock
def test_chat_streaming_success(openai_client):
    def generate_chunks():
        yield {"choices": [{"delta": {"content": "Hello"}, "finish_reason": None}]}
        yield {"choices": [{"delta": {"content": " World!"}, "finish_reason": "stop"}]}
    
    respx.post("http://mock.openai.com/v1/chat/completions").mock(
        return_value=Response(200, json=generate_chunks(), headers={"content-type": "text/event-stream"})
    )

    messages = [{"role": "user", "content": "Hi"}]
    metadata = {"trace_id": str(uuid.uuid4()), "user_id": 123}
    
    # Mock _count_tokens for streaming to provide a deterministic prompt_tokens
    openai_client._count_tokens = lambda m, mod: 10 

    chunks = list(openai_client.chat(messages=messages, stream=True, metadata=metadata))
    
    assert chunks == ["Hello", " World!"]

@respx.mock
def test_chat_retry_on_rate_limit(openai_client):
    # First two attempts fail with 429, third succeeds
    respx.post("http://mock.openai.com/v1/chat/completions").mock(side_effect=[
        Response(429, json={"error": {"message": "Rate limit exceeded"}}),
        Response(429, json={"error": {"message": "Rate limit exceeded"}}),
        Response(200, json={
            "choices": [{"message": {"content": "Success after retry"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            "model": "gpt-4.1-mini"
        })
    ])

    metadata = {"trace_id": str(uuid.uuid4()), "user_id": 123}
    response = openai_client.chat(messages=[{"role": "user", "content": "Hi"}], metadata=metadata)

    assert response.content == "Success after retry"
    assert respx.calls.call_count == 3
    assert response.meta["retry_count"] == 2 # 2 retries means 3 calls in total

@respx.mock
def test_chat_retry_exhausted_5xx(openai_client):
    # All retries fail with 500
    respx.post("http://mock.openai.com/v1/chat/completions").mock(side_effect=[
        Response(500, json={"error": {"message": "Internal server error"}}),
        Response(500, json={"error": {"message": "Internal server error"}}),
        Response(500, json={"error": {"message": "Internal server error"}}),
        Response(500, json={"error": {"message": "Internal server error"}}), # One more than max_retries for fallback attempt
    ])

    metadata = {"trace_id": str(uuid.uuid4()), "user_id": 123}
    with pytest.raises(LLMServiceError): # Expecting LLMServiceError after retries and fallback fail
        openai_client.chat(messages=[{"role": "user", "content": "Hi"}], metadata=metadata)
    
    assert respx.calls.call_count == settings.OPENAI_MAX_RETRIES + 2 # Initial + retries + fallback attempt

@respx.mock
def test_chat_fallback_success(openai_client):
    # Primary model fails, fallback succeeds
    respx.post("http://mock.openai.com/v1/chat/completions", content__contains=settings.OPENAI_DEFAULT_MODEL).mock(side_effect=[
        Response(500, json={"error": {"message": "Primary error"}}),
        Response(500, json={"error": {"message": "Primary error"}}),
        Response(500, json={"error": {"message": "Primary error"}}),
        Response(500, json={"error": {"message": "Primary error"}}),
    ])
    respx.post("http://mock.openai.com/v1/chat/completions", content__contains=settings.OPENAI_FALLBACK_MODEL).mock(
        return_value=Response(200, json={
            "choices": [{"message": {"content": "Fallback success"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            "model": settings.OPENAI_FALLBACK_MODEL
        })
    )

    metadata = {"trace_id": str(uuid.uuid4()), "user_id": 123}
    response = openai_client.chat(messages=[{"role": "user", "content": "Hi"}], metadata=metadata)

    assert response.content == "Fallback success"
    assert response.model == settings.OPENAI_FALLBACK_MODEL
    assert response.meta["fallback_used"] == True
    assert respx.calls.call_count == settings.OPENAI_MAX_RETRIES + 2 # Initial + retries for default + 1 for fallback

def test_cost_calculation(openai_client):
    model = "gpt-4.1-mini"
    prompt_tokens = 100
    completion_tokens = 50
    expected_cost = (prompt_tokens * 0.000001) + (completion_tokens * 0.000003) # Based on mock_settings
    
    cost = openai_client._calculate_cost(model, prompt_tokens, completion_tokens)
    assert cost == expected_cost

def test_idempotency_non_streaming(openai_client):
    trace_id = str(uuid.uuid4())
    messages = [{"role": "user", "content": "First call"}]
    metadata = {"trace_id": trace_id, "user_id": 123}

    respx.post("http://mock.openai.com/v1/chat/completions").mock(
        return_value=Response(200, json={
            "choices": [{"message": {"content": "First response"}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            "model": "gpt-4.1-mini"
        })
    )

    # First call, should hit the API
    response1 = openai_client.chat(messages=messages, metadata=metadata)
    assert response1.content == "First response"
    assert respx.calls.call_count == 1

    # Second call with the same trace_id, should return cached response
    response2 = openai_client.chat(messages=messages, metadata=metadata)
    assert response2.content == "First response"
    assert respx.calls.call_count == 1  # No new API call

@respx.mock
def test_llm_client_error(openai_client):
    respx.post("http://mock.openai.com/v1/chat/completions").mock(
        return_value=Response(400, json={"error": {"message": "Bad request"}})
    )
    with pytest.raises(LLMClientError, match="Non-retryable API error"):
        openai_client.chat(messages=[{"role": "user", "content": "Invalid request"}])

@respx.mock
def test_llm_timeout_error(openai_client):
    respx.post("http://mock.openai.com/v1/chat/completions").mock(side_effect=APITimeoutError(request=None)) # Mock APITimeoutError
    
    with pytest.raises(LLMTimeoutError): # Expecting LLMTimeoutError after retries and fallback fail
        openai_client.chat(messages=[{"role": "user", "content": "Timeout test"}])

    assert respx.calls.call_count == settings.OPENAI_MAX_RETRIES + 2 # Initial + retries + fallback attempt

@respx.mock
def test_llm_rate_limit_error(openai_client):
    respx.post("http://mock.openai.com/v1/chat/completions").mock(side_effect=RateLimitError(response=Response(429)))
    
    with pytest.raises(LLMRateLimitError): # Expecting LLMRateLimitError after retries and fallback fail
        openai_client.chat(messages=[{"role": "user", "content": "Rate limit test"}])
    
    assert respx.calls.call_count == settings.OPENAI_MAX_RETRIES + 2 # Initial + retries + fallback attempt
