"""LLM adapteri. Bütün model çağırışları yalnız buradan keçir.

Hakatonda başqa AI agent platforması verilsə, yalnız `call_structured` funksiyasını dəyişmək kifayətdir.

Rejimlər:
  LLM_MODE=gemini  -> Google Gemini API, pulsuz açar (GEMINI_API_KEY)
  LLM_MODE=claude  -> Anthropic Claude API (ANTHROPIC_API_KEY)
  LLM_MODE=mock    -> internetsiz demo rejimi, sadə qaydalarla (AI-siz)
Default: GEMINI_API_KEY varsa gemini, ANTHROPIC_API_KEY varsa claude, heç biri yoxdursa mock.
"""
import os
import time
from pathlib import Path
from typing import Type, TypeVar

from pydantic import BaseModel, ValidationError

T = TypeVar("T", bound=BaseModel)

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE: Path | None = None


def load_env() -> None:
    """Layihə qovluğundakı .env faylını oxuyur (Windows-da Notepad-in yaratdığı .env.txt də qəbul olunur).

    Beləliklə server hansı əmrlə və hansı qovluqdan işə salınsa da açarlar tapılır.
    """
    global ENV_FILE
    for name in (".env", ".env.txt", "env.txt"):
        f = ROOT / name
        if f.exists():
            ENV_FILE = f
            for line in f.read_text("utf-8-sig").splitlines():
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key, val = key.strip(), val.split(" #")[0].strip().strip('"').strip("'")
                if val and not os.getenv(key):
                    os.environ[key] = val
            return


load_env()

CLAUDE_MODEL = os.getenv("CLAUDE_MODEL", "claude-opus-5-5")
EFFORT = os.getenv("CLAUDE_EFFORT", "low")  # low = sürətli demo; keyfiyyət üçün medium
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
# Əsas modelin pulsuz limiti bitsə, bu modelə keçilir
GEMINI_FALLBACK = os.getenv("GEMINI_FALLBACK_MODEL", "gemini-3.8-flash")


def mode() -> str:
    explicit = os.getenv("LLM_MODE")
    if explicit:
        return explicit
    if os.getenv("GEMINI_API_KEY"):
        return "gemini"
    return "claude" if os.getenv("ANTHROPIC_API_KEY") else "mock"


def status() -> dict:
    """Ekranda göstərmək üçün: hansı rejim, niyə, açar tapılıbmı."""
    key = os.getenv("GEMINI_API_KEY", "")
    return {
        "mode": mode(),
        "model": model_name(),
        "env_file": str(ENV_FILE) if ENV_FILE else None,
        "expected_env_file": str(ROOT / ".env"),
        "gemini_key_found": bool(key),
        "gemini_key_hint": (key[:4] + "…" + key[-3:]) if len(key) > 8 else None,
        "forced_mode": os.getenv("LLM_MODE"),
    }


def model_name() -> str:
    return {"gemini": GEMINI_MODEL, "claude": CLAUDE_MODEL}.get(mode(), "offline")


# ---------------------------------------------------------------- Gemini
_gclient = None


def _gemini(system: str, user: str, schema: Type[T], images: list[bytes] | None = None) -> T:
    global _gclient
    from google import genai
    from google.genai import errors, types

    if _gclient is None:
        _gclient = genai.Client(api_key=os.environ["GEMINI_API_KEY"])
    config = types.GenerateContentConfig(
        system_instruction=system,
        response_mime_type="application/json",
        response_json_schema=schema.model_json_schema(),
    )
    # Bəzi modellər JSON Schema-nı qəbul etməsə, SDK-nın öz sxem çevrilməsinə keçirik
    alt_config = types.GenerateContentConfig(
        system_instruction=system, response_mime_type="application/json", response_schema=schema)
    contents: list | str = user
    if images:
        contents = [types.Part.from_bytes(data=img, mime_type="image/jpeg") for img in images] + [user]
    last_err: Exception | None = None
    for model in dict.fromkeys([GEMINI_MODEL, GEMINI_FALLBACK]):
        for attempt in range(3):
            try:
                resp = _gclient.models.generate_content(model=model, contents=contents, config=config)
                return schema.model_validate_json(resp.text or "")
            except ValidationError as e:  # JSON pozulub: təkrar
                last_err = e
            except errors.ClientError as e:
                last_err = e
                if e.code == 429:  # pulsuz limit bitdi: növbəti modelə keç
                    break
                if e.code == 400 and config is not alt_config:
                    config = alt_config
                    continue
                if e.code in (400, 401, 403):
                    raise LLMError(f"Gemini açarı və ya sorğu xətası ({e.code}): {e.message}") from e
                break
            except errors.ServerError as e:
                last_err = e
                time.sleep(1.5)
    if isinstance(last_err, errors.ClientError) and last_err.code == 429:
        raise LLMError("Gemini pulsuz limiti bitdi. Bir az gözləyin və ya LLM_MODE=mock ilə demo rejiminə keçin") from last_err
    raise LLMError(f"Gemini cavab vermədi: {last_err}") from last_err


_client = None


def _get_client():
    global _client
    if _client is None:
        import anthropic

        _client = anthropic.Anthropic()
    return _client


class LLMError(Exception):
    pass


def call_structured(agent: str, system: str, user: str, schema: Type[T], images: list[bytes] | None = None) -> T:
    """Modeli çağırır və cavabı `schema` tipində qaytarır. `images`: JPEG şəkillər (foto yoxlama üçün)."""
    if mode() == "mock":
        from . import mock

        return mock.respond(agent, user, schema)
    if mode() == "gemini":
        try:
            return _gemini(system, user, schema, images)
        except LLMError:
            raise
        except Exception as e:  # noqa: BLE001  (şəbəkə xətaları və s.)
            raise LLMError(f"Gemini xətası: {e}") from e

    import anthropic

    import base64

    content: list | str = user
    if images:
        content = [{"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                 "data": base64.b64encode(img).decode()}} for img in images]
        content.append({"type": "text", "text": user})
    client = _get_client()
    try:
        response = client.beta.messages.parse(
            model=CLAUDE_MODEL,
            max_tokens=16000,
            system=system,
            messages=[{"role": "user", "content": content}],
            output_format=schema,
            output_config={"effort": EFFORT},
            # Təhlükəsizlik filtri sorğunu rədd etsə, server avtomatik uyğun modelə keçir.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except anthropic.RateLimitError as e:
        raise LLMError("Limitə çatıldı, bir az sonra yenidən cəhd edin") from e
    except anthropic.APIStatusError as e:
        raise LLMError(f"API xətası {e.status_code}: {e.message}") from e
    except anthropic.APIConnectionError as e:
        raise LLMError("İnternet bağlantısı yoxdur (LLM_MODE=mock ilə demo rejiminə keçin)") from e

    if response.stop_reason == "refusal":
        raise LLMError("Model sorğunu rədd etdi")
    if response.stop_reason == "max_tokens" or response.parsed_output is None:
        raise LLMError("Model cavabı tamamlanmadı")
    return response.parsed_output
