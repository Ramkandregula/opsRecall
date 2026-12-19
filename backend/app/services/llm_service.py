"""Configurable LLM service supporting OpenAI, OpenAI-compatible, Gemini, and Anthropic."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import AsyncIterator

from anthropic import AsyncAnthropic
from openai import AsyncOpenAI

from app.config import get_settings

logger = logging.getLogger(__name__)


class LLMNotConfiguredError(RuntimeError):
    """Raised when an LLM operation is requested without a configured API key."""


class LLMService:
    """Thin async abstraction over configurable LLM providers."""

    def __init__(
        self,
        provider: str | None = None,
        api_key: str | None = None,
        model: str | None = None,
        base_url: str | None = None,
        temperature: float | None = None,
        timeout: float = 15.0,
        max_retries: int = 0,
    ) -> None:
        settings = get_settings()
        self.provider = (provider or settings.llm_provider or "openai").lower()
        self.api_key = api_key if api_key is not None else settings.llm_api_key
        self.model = model or settings.llm_model
        self.base_url = base_url if base_url is not None else settings.llm_base_url
        self.temperature = temperature if temperature is not None else settings.llm_temperature
        self.timeout = timeout
        self.max_retries = max_retries

    @property
    def is_configured(self) -> bool:
        return bool(self.api_key and self.api_key.strip())

    def _openai_client(self) -> AsyncOpenAI:
        if not self.is_configured:
            raise LLMNotConfiguredError(
                "LLM_API_KEY is not configured. Set LLM_API_KEY in .env to enable AI reasoning."
            )
        kwargs: dict = {"api_key": self.api_key, "timeout": self.timeout, "max_retries": self.max_retries}
        if self.base_url:
            kwargs["base_url"] = self.base_url
        elif self.provider == "gemini":
            kwargs["base_url"] = "https://generativelanguage.googleapis.com/v1beta/openai/"
        return AsyncOpenAI(**kwargs)

    def _anthropic_client(self) -> AsyncAnthropic:
        if not self.is_configured:
            raise LLMNotConfiguredError(
                "LLM_API_KEY is not configured. Set LLM_API_KEY in .env to enable AI reasoning."
            )
        return AsyncAnthropic(api_key=self.api_key, timeout=self.timeout, max_retries=self.max_retries)

    async def complete(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        temperature: float | None = None,
        max_tokens: int = 1600,
        json_mode: bool = False,
    ) -> str:
        temp = self.temperature if temperature is None else temperature

        if self.provider == "anthropic":
            client = self._anthropic_client()
            try:
                msg = await asyncio.wait_for(
                    client.messages.create(
                        model=self.model,
                        max_tokens=max_tokens,
                        temperature=temp,
                        system=system_prompt,
                        messages=[{"role": "user", "content": user_prompt}],
                    ),
                    timeout=self.timeout + 1.0,
                )
                return "".join(
                    block.text for block in msg.content if getattr(block, "type", None) == "text"
                ).strip()
            finally:
                await client.close()

        client = self._openai_client()
        try:
            kwargs: dict = {
                "model": self.model,
                "temperature": temp,
                "max_tokens": max_tokens,
                "messages": [
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            }
            if json_mode:
                kwargs["response_format"] = {"type": "json_object"}
            resp = await asyncio.wait_for(
                client.chat.completions.create(**kwargs),
                timeout=self.timeout + 1.0,
            )
            return (resp.choices[0].message.content or "").strip()
        finally:
            await client.close()

    async def complete_json(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        temperature: float | None = None,
        max_tokens: int = 1600,
    ) -> dict:
        raw = await self.complete(
            system_prompt,
            user_prompt,
            temperature=temperature,
            max_tokens=max_tokens,
            json_mode=(self.provider != "anthropic"),
        )
        cleaned = raw.strip()
        if cleaned.startswith("```"):
            lines = cleaned.splitlines()
            if len(lines) >= 3:
                cleaned = "\n".join(lines[1:-1]).strip()
        return json.loads(cleaned)

    async def stream_complete(
        self,
        system_prompt: str,
        user_prompt: str,
        *,
        temperature: float | None = None,
        max_tokens: int = 1600,
    ) -> AsyncIterator[str]:
        temp = self.temperature if temperature is None else temperature

        if self.provider == "anthropic":
            client = self._anthropic_client()
            try:
                async with client.messages.stream(
                    model=self.model,
                    max_tokens=max_tokens,
                    temperature=temp,
                    system=system_prompt,
                    messages=[{"role": "user", "content": user_prompt}],
                ) as stream:
                    async for text in stream.text_stream:
                        if text:
                            yield text
            finally:
                await client.close()
            return

        client = self._openai_client()
        try:
            stream = await client.chat.completions.create(
                model=self.model,
                temperature=temp,
                max_tokens=max_tokens,
                stream=True,
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_prompt},
                ],
            )
            async for chunk in stream:
                delta = chunk.choices[0].delta.content if chunk.choices else None
                if delta:
                    yield delta
        finally:
            await client.close()
