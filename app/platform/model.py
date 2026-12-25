"""call_model(): the single entry point for model calls.

Before a call: the task must be registered, the provider must be approved for
the task's data class, any image is re-encoded without metadata, and the call must fit the daily and monthly limits on
calls and cost, counted at its worst case. After it: output is validated
against the task's schema, and usage is recorded. Logs hold token counts and
cost only, never prompts or outputs.

Tasks registered with search may use web search (search_text). The model
rarely searches when asked for structured output, so those calls return plain
text; turn it into structured data with a second, ordinary call_model task.
"""

import base64
import json
import logging
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
from urllib.parse import urlsplit

import httpx
from google.cloud import firestore as fs
from pydantic import BaseModel, ValidationError

from app.platform import config, firestore, images

logger = logging.getLogger("selfmax")


class DataClass(StrEnum):
    """The data classes in docs/ARCHITECTURE.md."""

    LOW = "A"
    PERSONAL = "B"
    HIGHLY_SENSITIVE = "C"


@dataclass(frozen=True)
class Task:
    data_class: DataClass
    max_output_tokens: int  # includes thinking tokens
    search: bool = False  # may use web search; only through search_text


# Meal tasks allow 2,048 tokens: a plate of many items with questions ran past 1,024 and was cut off.
TASKS = {
    "body.meal_estimate": Task(DataClass.PERSONAL, max_output_tokens=2048),
    "body.meal_photo_estimate": Task(DataClass.PERSONAL, max_output_tokens=2048),
    "body.meal_recheck": Task(DataClass.PERSONAL, max_output_tokens=2048),  # a corrected meal draft as text, no photo
    "growth.next_steps": Task(DataClass.PERSONAL, max_output_tokens=1024),
    "skin.summary": Task(DataClass.PERSONAL, max_output_tokens=1024),
    "skin.routine_check": Task(DataClass.PERSONAL, max_output_tokens=1024),
    "skin.ingredient_explain": Task(DataClass.LOW, max_output_tokens=1024),  # only an ingredient name
    "skin.product_lookup": Task(DataClass.LOW, max_output_tokens=2048, search=True),  # only a product's name and brand
    "skin.product_notes": Task(DataClass.LOW, max_output_tokens=1024),  # the lookup's own notes, to structure
    "skin.product_photo": Task(DataClass.PERSONAL, max_output_tokens=1024),  # a photo of a product's packaging
}

# Approved processors: SELFMAX sends no Class C data to OpenRouter.
OPENROUTER_DATA_CLASSES = {DataClass.LOW, DataClass.PERSONAL}

# Conservative preflight bounds for custom models. Reported OpenRouter charges take precedence.
INPUT_USD, OUTPUT_USD = 3e-6, 15e-6
IMAGE_WORST_TOKENS = 3000
SEARCH_ALLOWANCE = 0.04

DAILY_CALLS, DAILY_USD = 40, 0.20
MONTHLY_CALLS, MONTHLY_USD = 600, 3.00

USAGE = "platform_model_usage"


class ModelUnavailable(Exception):
    def __init__(self, reason: str):  # not_configured, limit_reached, failed, invalid_output
        super().__init__(reason)
        self.reason = reason


@dataclass
class Usage:
    calls: int = 0
    cost_usd: float = 0.0


class UsageLedger:
    """Calls and cost per UTC day and month, in Firestore."""

    def totals(self, day: str, month: str) -> tuple[Usage, Usage]:
        docs = [firestore.client().collection(USAGE).document(key).get() for key in (day, month)]
        return tuple(Usage(**(doc.to_dict() or {})) if doc.exists else Usage() for doc in docs)

    def record(self, day: str, month: str, cost_usd: float) -> None:
        batch = firestore.client().batch()
        for key in (day, month):
            ref = firestore.client().collection(USAGE).document(key)
            batch.set(ref, {"calls": fs.Increment(1), "cost_usd": fs.Increment(cost_usd)}, merge=True)
        batch.commit()


def get_client() -> httpx.Client | None:
    if not config.OPENROUTER_API_KEY:
        return None
    return httpx.Client(headers={"Authorization": f"Bearer {config.OPENROUTER_API_KEY}"}, timeout=60)


def get_ledger() -> UsageLedger:
    return UsageLedger()


def call_model[T: BaseModel](task_name: str, system: str, prompt: str, schema: type[T], image: bytes | None = None) -> tuple[T, str]:
    """Run a registered task, optionally with one image. Returns the validated
    output and the model name to record with it. Raises ModelUnavailable, or
    images.InvalidImage for an image that cannot be read."""
    text, model_name, _ = _call(task_name, system, prompt, schema, image, search=False)
    try:
        return schema.model_validate_json(text), model_name
    except ValidationError:
        logger.warning("model task=%s returned invalid output", task_name)
        raise ModelUnavailable("invalid_output")


def search_text(task_name: str, system: str, prompt: str) -> tuple[str, str, list[str]]:
    """Run a search task: the model may use web search. Returns its plain-text
    answer, the model name, and the sites the answer was grounded on (names such
    as "example.com", not links; empty if it did not search). Raises ModelUnavailable."""
    if not TASKS[task_name].search:
        raise ModelUnavailable("not_approved")
    return _call(task_name, system, prompt, None, None, search=True)


def _json_schema(schema: type[BaseModel]) -> dict:
    """The model's schema with every field required: it leaves out fields that have a default."""
    result = schema.model_json_schema()
    for part in (result, *result.get("$defs", {}).values()):
        if "properties" in part:
            part["required"] = list(part["properties"])
    return result


def _call(
    task_name: str, system: str, prompt: str, schema: type[BaseModel] | None, image: bytes | None, search: bool
) -> tuple[str, str, list[str]]:
    task = TASKS[task_name]
    if task.data_class not in OPENROUTER_DATA_CLASSES:
        raise ModelUnavailable("not_approved")
    if image is not None:
        image = images.clean_jpeg(image)
    if not config.OPENROUTER_API_KEY:
        raise ModelUnavailable("not_configured")
    model_name = config.OPENROUTER_MODEL
    content = [{"type": "text", "text": prompt}]
    if image is not None:
        encoded = base64.b64encode(image).decode("ascii")
        content.append({"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{encoded}"}})
    payload = {
        "model": model_name,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": content}],
        "max_tokens": task.max_output_tokens,
        "reasoning": {"effort": "low"},  # thinking is billed as output
        "provider": {"zdr": True, "data_collection": "deny", "require_parameters": True, "allow_fallbacks": False,
                     "max_price": {"prompt": 3, "completion": 15}},
    }
    if schema:
        payload["response_format"] = {
            "type": "json_schema", "json_schema": {"name": schema.__name__, "schema": _json_schema(schema), "strict": False},
        }
    if search:
        payload["plugins"] = [{"id": "web", "engine": "exa", "max_results": 3}]

    now = datetime.now(UTC)
    day, month = now.strftime("%Y-%m-%d"), now.strftime("%Y-%m")
    ledger = get_ledger()
    daily, monthly = ledger.totals(day, month)
    # Worst case: a token per character of input, and every output token used.
    worst_input = len((system + prompt + json.dumps(payload.get("response_format"))).encode())
    if image is not None:
        worst_input += IMAGE_WORST_TOKENS
    worst_usd = worst_input * INPUT_USD + task.max_output_tokens * OUTPUT_USD
    if search:
        worst_usd += SEARCH_ALLOWANCE
    if (
        daily.calls >= DAILY_CALLS
        or monthly.calls >= MONTHLY_CALLS
        or daily.cost_usd + worst_usd > DAILY_USD
        or monthly.cost_usd + worst_usd > MONTHLY_USD
    ):
        logger.warning("model task=%s refused: limit reached", task_name)
        raise ModelUnavailable("limit_reached")

    cost_usd = 0.0
    try:
        with get_client() as client:
            response = client.post("https://openrouter.ai/api/v1/chat/completions", json=payload)
            response.raise_for_status()
            result = response.json()
        usage = result.get("usage") or {}
        cost_usd = worst_usd if usage.get("cost") is None else max(0, float(usage["cost"]))
        logger.info("model task=%s model=%s cost_usd=%.5f", task_name, model_name, cost_usd)
        choice = result["choices"][0]
        message = choice["message"]
        if choice.get("finish_reason") != "stop" or not isinstance(message.get("content"), str):
            raise ModelUnavailable("invalid_output")
        sources = []
        if search:
            for annotation in message.get("annotations") or []:
                host = urlsplit(annotation.get("url_citation", {}).get("url", "")).hostname
                if host and host not in sources:
                    sources.append(host)
        return message["content"], model_name, sources
    except ModelUnavailable:
        raise
    except Exception as error:
        logger.warning("model task=%s failed: %s", task_name, type(error).__name__)
        raise ModelUnavailable("failed") from None
    finally:
        ledger.record(day, month, cost_usd)
