import json
import time
import random
from typing import TypedDict, Optional, List, Dict, Any, Generator
import openai
from openai import (
    OpenAI,
    APIStatusError,
    RateLimitError,
    APIConnectionError,
    APITimeoutError,
)
from pydantic import BaseModel
from settings import settings
import logging
import tiktoken
from llm.jsonl_logger import JSONLLogger

logger = logging.getLogger(__name__)


# --- DTOs ---
class Usage(TypedDict):
    prompt_tokens: int
    completion_tokens: int
    total_tokens: int


class LLMResponse(BaseModel):
    content: str
    model: str
    usage: Usage
    cost_usd: Optional[float]
    finish_reason: Optional[str]
    meta: Dict[str, Any]
    raw: Optional[Any]  # For debugging or extended use


# --- Custom Exceptions ---
class LLMClientError(Exception):
    """Base exception for LLM client errors."""

    pass


class LLMRetryableError(LLMClientError):
    """Exception for errors that can be retried."""

    pass


class LLMRateLimitError(LLMRetryableError):
    """Exception for rate limit errors (429)."""

    pass


class LLMTimeoutError(LLMRetryableError):
    """Exception for timeout errors."""

    pass


class LLMServiceError(LLMRetryableError):
    """Exception for upstream service errors (5xx)."""

    pass

class VisionError(Exception):
    """Base exception for vision errors."""
    pass

# --- OpenAI Client ---
class OpenAIClient:
    def __init__(self):
        print("[OpenAIClient.__init__] Initializing OpenAI client...")
        try:
            self.client = OpenAI(
                api_key=settings.OPENAI_API_KEY,
                base_url=settings.OPENAI_BASE_URL,
                organization=settings.OPENAI_ORG,
                timeout=settings.OPENAI_TIMEOUT_S,
                max_retries=0,  # Handled by custom retry logic
            )
            print("[OpenAIClient.__init__] OpenAI client initialized successfully.")
        except Exception as e:
            print(
                f"[OpenAIClient.__init__] ERROR: Failed to initialize OpenAI client: {e}"
            )
            logger.error(f"Failed to initialize OpenAI client: {e}")
            raise  # Re-raise to propagate the error
        # Simple cost map for demonstration. In a real app, this might be more dynamic.
        self.cost_per_token = {
            "gpt-4o-mini": {"prompt": 0.00000015, "completion": 0.0000006},
            "gpt-4.1-mini": {"prompt": 0.000001, "completion": 0.000003},
            "gpt-4.1-nano": {"prompt": 0.0000005, "completion": 0.0000015},
            "gpt-3.5-turbo": {
                "prompt": 0.0000005,
                "completion": 0.0000015,
            },  # Adding a common model for completeness
        }
        # In-memory LRU/TTL cache for idempotency, can be replaced by a more robust solution like Redis
        self.response_cache = (
            {}
        )  # {trace_id: LLMResponse} - simplified for now, no TTL/LRU

        # Setup JSON logging
        self.jsonl_logger = JSONLLogger()

    def build_messages(
        self,
        state: Dict[str, Any],
        current_user_message: str,
        extra_user_content: Optional[str] = None,
        history_key: str = "message_history",
        history_tail: int = 2,
    ) -> List[Dict[str, str]]:
        """
        Construct chat messages for the LLM using a shared policy:
        - Prepend a system message with rolling summary if available in state["summary"].
        - Include the last `history_tail` messages from short-term history (role + message).
        - Append the current user message (or `extra_user_content` if provided).
        """
        messages: List[Dict[str, str]] = []

        # 1) Rolling summary as a system primer
        summary_text = state.get("summary")
        if summary_text:
            messages.append({"role": "system", "content": f"Summary: {summary_text}"})

        # 2) Short-term memory tail
        history = state.get(history_key, []) or []
        for entry in history[-history_tail:]:
            role = entry.get("role", "user")
            content = entry.get("message", "")
            messages.append({"role": role, "content": content})

        # 3) Optional extra content. Do NOT append current_user_message, because
        # it is already in the short-term history (pushed earlier by agents).
        if extra_user_content is not None and extra_user_content != "":
            messages.append({"role": "user", "content": extra_user_content})

        return messages

    def _get_encoding(self, model: str):
        try:
            return tiktoken.encoding_for_model(model)
        except KeyError:
            logger.warning(f"Encoding not found for model {model}, using cl100k_base.")
            return tiktoken.get_encoding("cl100k_base")

    def _count_tokens(self, messages: list[dict], model: str) -> int:
        """Returns the number of tokens used by a list of messages."""
        encoding = self._get_encoding(model)
        num_tokens = 0
        for message in messages:
            # Every message follows <im_start>{role/name}
            # {content}<im_end>

            num_tokens += 4
            for key, value in message.items():
                if value:
                    num_tokens += len(encoding.encode(value))
                if key == "name":  # If there's a name, role is omitted
                    num_tokens -= 1
        num_tokens += 2  # Every reply is primed with <im_start>assistant
        return num_tokens

    def _calculate_cost(
        self, model: str, prompt_tokens: int, completion_tokens: int
    ) -> Optional[float]:
        pricing = self.cost_per_token.get(model)
        if not pricing:
            return None

        cost = (prompt_tokens * pricing["prompt"]) + (
            completion_tokens * pricing["completion"]
        )
        return cost

    def _handle_response(
        self, response: Any, model: str, metadata: Dict[str, Any]
    ) -> LLMResponse:
        content = response.choices[0].message.content if response.choices else ""
        prompt_tokens = response.usage.prompt_tokens if response.usage else 0
        completion_tokens = response.usage.completion_tokens if response.usage else 0
        total_tokens = response.usage.total_tokens if response.usage else 0
        finish_reason = response.choices[0].finish_reason if response.choices else None

        usage = Usage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
        )
        cost_usd = self._calculate_cost(model, prompt_tokens, completion_tokens)

        logger.info(
            f"LLM call finished. Model: {model}, "
            f"Prompt tokens: {prompt_tokens}, Completion tokens: {completion_tokens}, "
            f"Total tokens: {total_tokens}, Cost: {cost_usd:.6f} USD, "
            f"Finish reason: {finish_reason}, Trace ID: {metadata.get('trace_id')}"
        )

        self.jsonl_logger.log_call(
            {
                "model": model,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": total_tokens,
                "cost_usd": cost_usd,
                "finish_reason": finish_reason,
                "trace_id": metadata.get("trace_id"),
                "user_id": metadata.get("user_id"),
                "success": True,
                "error_message": None,
            }
        )

        return LLMResponse(
            content=content,
            model=model,
            usage=usage,
            cost_usd=cost_usd,
            finish_reason=finish_reason,
            meta=metadata,
            raw=response,
        )

    def chat(
        self,
        messages: list[dict],
        system: str | None = None,
        tools: list | None = None,
        model: str | None = None,
        temperature: float = 0.2,
        max_tokens: int | None = None,
        metadata: dict | None = None,  # trace_id, user_id
        stream: bool = False,
    ) -> LLMResponse | Generator[str, None, None]:
        if metadata is None:
            metadata = {}

        trace_id = metadata.get("trace_id")
        user_id = metadata.get("user_id")

        if trace_id and trace_id in self.response_cache and not stream:
            logger.info(f"Deduplicating LLM call for trace_id: {trace_id}")
            return self.response_cache[trace_id]

        request_messages = list(messages)  # Create a mutable copy
        if system:
            request_messages.insert(0, {"role": "system", "content": system})

        if not model:
            model = settings.OPENAI_DEFAULT_MODEL

        prompt_tokens = self._count_tokens(request_messages, model)

        # Prepare tool_choice if tools are provided
        tool_choice_param = "auto" if tools else None

        request_payload = {
            "model": model,
            "messages": request_messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": stream,
        }
        if tools:
            request_payload["tools"] = tools
            request_payload["tool_choice"] = tool_choice_param

        num_retries = 0
        current_model = model
        last_exception = None
        fallback_used = False

        while num_retries <= settings.OPENAI_MAX_RETRIES:
            try:
                logger.debug(
                    f"Calling OpenAI API with model: {current_model}, retry: {num_retries}, "
                    f"Trace ID: {trace_id}, User ID: {user_id}. Request Payload: {json.dumps(request_payload, ensure_ascii=False)}"  # Added request payload
                )
                response = self.client.chat.completions.create(**request_payload)

                if stream:
                    return self._handle_stream_response(
                        response,
                        current_model,
                        metadata,
                        prompt_tokens,
                        num_retries,
                        fallback_used,
                    )
                else:
                    llm_response = self._handle_response(
                        response, current_model, metadata
                    )
                    llm_response.meta["retry_count"] = num_retries
                    llm_response.meta["fallback_used"] = fallback_used
                    if trace_id:
                        self.response_cache[trace_id] = llm_response
                    return llm_response

            except RateLimitError as e:
                logger.warning(
                    f"Rate limit hit. Retrying {num_retries + 1}/{settings.OPENAI_MAX_RETRIES} "
                    f"with exponential backoff. Error: {e}, Trace ID: {trace_id}"
                )
                last_exception = LLMRateLimitError(f"Rate limit hit: {e}")
            except (APIStatusError, APIConnectionError, APITimeoutError) as e:
                if isinstance(e, APITimeoutError):
                    logger.warning(
                        f"Timeout hit. Retrying {num_retries + 1}/{settings.OPENAI_MAX_RETRIES} "
                        f"with exponential backoff. Error: {e}, Trace ID: {trace_id}"
                    )
                    last_exception = LLMTimeoutError(f"API timeout: {e}")
                elif e.status_code >= 500:
                    logger.warning(
                        f"Service error (5xx). Retrying {num_retries + 1}/{settings.OPENAI_MAX_RETRIES} "
                        f"with exponential backoff. Error: {e}, Trace ID: {trace_id}"
                    )
                    last_exception = LLMServiceError(f"API service error: {e}")
                elif e.status_code == 401:
                    logger.error(
                        f"Unauthorized API call (401). Check API key. Error: {e}, Trace ID: {trace_id}"
                    )
                    raise LLMClientError(
                        f"Unauthorized API call: {e}"
                    ) from e  # Added explicit 401 check
                else:  # 4xx errors that are not rate limits are considered non-retryable for now
                    logger.error(
                        f"Non-retryable API error (4xx). Error: {e}, Trace ID: {trace_id}"
                    )
                    raise LLMClientError(f"Non-retryable API error: {e}") from e
            except Exception as e:
                logger.error(
                    f"Unexpected error calling OpenAI API: {e}, Trace ID: {trace_id}"
                )
                raise LLMClientError(f"Unexpected error: {e}") from e

            num_retries += 1
            if num_retries <= settings.OPENAI_MAX_RETRIES:
                sleep_base = 0.5
                sleep_time = sleep_base * (2 ** (num_retries - 1)) + random.uniform(
                    0, sleep_base * 0.5
                )
                logger.info(
                    f"Sleeping for {sleep_time:.2f} seconds before retry. Trace ID: {trace_id}"
                )
                time.sleep(sleep_time)

        # Fallback logic after all retries are exhausted
        if (
            settings.OPENAI_FALLBACK_MODEL
            and current_model != settings.OPENAI_FALLBACK_MODEL
        ):
            logger.warning(
                f"Retries exhausted for {model}. Attempting fallback to {settings.OPENAI_FALLBACK_MODEL}. Trace ID: {trace_id}."
            )
            request_payload["model"] = settings.OPENAI_FALLBACK_MODEL
            current_model = settings.OPENAI_FALLBACK_MODEL
            fallback_used = True
            try:
                response = self.client.chat.completions.create(**request_payload)
                logger.info(
                    f"Fallback successful using model: {current_model}, Trace ID: {trace_id}"
                )
                if stream:
                    return self._handle_stream_response(
                        response,
                        current_model,
                        metadata,
                        prompt_tokens,
                        num_retries,
                        fallback_used,
                    )
                else:
                    llm_response = self._handle_response(
                        response, current_model, metadata
                    )
                    llm_response.meta["retry_count"] = num_retries
                    llm_response.meta["fallback_used"] = fallback_used
                    if trace_id:
                        self.response_cache[trace_id] = llm_response
                    return llm_response
            except Exception as e:
                logger.error(
                    f"Fallback failed for {current_model}. Error: {e}, Trace ID: {trace_id}"
                )
                raise LLMClientError(
                    f"Fallback to {current_model} failed after retries. Last error: {last_exception or e}"
                ) from e

        if last_exception:
            logger.error(
                f"Final LLM call failed after all retries and fallback. Last exception: {last_exception}, Trace ID: {trace_id}"
            )  # Added this line
            raise last_exception
        logger.error(
            f"Failed to get response from LLM after all retries and fallback without a specific last_exception. Trace ID: {trace_id}"
        )  # Added this line
        raise LLMClientError(
            "Failed to get response from LLM after all retries and fallback."
        )

    def _handle_stream_response(
        self,
        response_generator: Any,
        model: str,
        metadata: Dict[str, Any],
        initial_prompt_tokens: int,
        retry_count: int,
        fallback_used: bool,
    ) -> Generator[str, None, None]:
        full_content = []
        completion_tokens = 0
        finish_reason = None
        # start_time = time.time()

        trace_id = metadata.get("trace_id")

        try:
            for chunk in response_generator:
                if chunk.choices:
                    delta = chunk.choices[0].delta
                    if delta.content:
                        full_content.append(delta.content)
                        completion_tokens += len(
                            self._get_encoding(model).encode(delta.content)
                        )  # Accurate token count
                        yield delta.content
                    if chunk.choices[0].finish_reason:
                        finish_reason = chunk.choices[0].finish_reason

            total_tokens = initial_prompt_tokens + completion_tokens
            usage = Usage(
                prompt_tokens=initial_prompt_tokens,
                completion_tokens=completion_tokens,
                total_tokens=total_tokens,
            )
            cost_usd = self._calculate_cost(
                model, initial_prompt_tokens, completion_tokens
            )

            logger.info(
                f"LLM stream finished. Model: {model}, "
                f"Prompt tokens: {initial_prompt_tokens}, Completion tokens: {completion_tokens}, "
                f"Total tokens: {total_tokens}, Cost: {cost_usd:.6f} USD, "
                f"Finish reason: {finish_reason}, Trace ID: {trace_id}, "
                f"Retry Count: {retry_count}, Fallback Used: {fallback_used}"
            )

            # self._log_to_jsonl({ # Добавим данные в JSONL
            #     "model": model,
            #     "prompt_tokens": initial_prompt_tokens,
            #     "completion_tokens": completion_tokens,
            #     "total_tokens": total_tokens,
            #     "cost_usd": cost_usd,
            #     "latency": time.time() - start_time,
            #     "trace_id": trace_id,
            #     "user_id": metadata.get("user_id"),
            #     "retry_count": retry_count,
            #     "fallback_used": fallback_used
            # })

        except Exception as e:
            logger.error(f"Error during streaming: {e}, Trace ID: {trace_id}")
            raise LLMClientError(f"Error during streaming: {e}") from e

    # def _log_to_jsonl(self, data: dict):
    #     """Запись данных вызова в JSONL файл"""
    #     log_entry = {
    #         "timestamp": time.time(),
    #         "model": data.get("model"),
    #         "prompt_tokens": data.get("prompt_tokens", 0),
    #         "completion_tokens": data.get("completion_tokens", 0),
    #         "total_tokens": data.get("total_tokens", 0),
    #         "cost_usd": data.get("cost_usd"),
    #         "latency": data.get("latency"),
    #         "trace_id": data.get("trace_id"),
    #         "user_id": data.get("user_id"),
    #         "retry_count": data.get("retry_count", 0),
    #         "fallback_used": data.get("fallback_used", False)
    #     }

    #     with open("llm_logs.jsonl", "a", encoding="utf-8") as f:
    #         f.write(json.dumps(log_entry) + "\n")

    def analyze_image(self, base64_image: bytes, prompt: str, max_tokens: int = 2000, temperature: float = 0.0) -> str:
        """Analyze image through Vision API"""
        try:
            content_type = "image/jpeg"  # default

            response = self.client.chat.completions.create(
                model=settings.OPENAI_VISION_MODEL,
                messages=[{
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {"type": "image_url", "image_url": {"url": f"data:{content_type};base64,{base64_image}"}}
                    ]
                }],
                max_tokens=max_tokens,
                temperature=temperature
            )

            content = response.choices[0].message.content
            if not content:
                raise VisionError("Empty response from vision API")

            logger.info(f"Vision API call successful. Model: {settings.OPENAI_VISION_MODEL}, Tokens used: {response.usage.total_tokens}")
            return content

        except Exception as e:
            logger.error(f"Vision API call failed: {e}")
            raise VisionError(f"Failed to analyze image: {e}") from e

llm = OpenAIClient()
