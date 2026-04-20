"""Telethon client: subscribe to a channel and forward raw messages."""

from __future__ import annotations

import logging
from typing import Awaitable, Callable, Optional

from telethon import TelegramClient, events

from forex_bot import config

logger = logging.getLogger(__name__)

RawHandler = Callable[[str], Awaitable[None]]


class TelegramSignalListener:
    def __init__(
        self,
        on_raw_message: RawHandler,
        *,
        api_id: int | None = None,
        api_hash: str | None = None,
        channel: str | None = None,
        session_name: str | None = None,
    ) -> None:
        self.on_raw_message = on_raw_message
        self.api_id = api_id if api_id is not None else config.TELEGRAM_API_ID
        self.api_hash = api_hash if api_hash is not None else config.TELEGRAM_API_HASH
        self.channel = channel if channel is not None else config.CHANNEL_USERNAME
        self.session_name = session_name if session_name is not None else config.TELEGRAM_SESSION_NAME
        self._client: Optional[TelegramClient] = None

    def _normalize_channel(self) -> str:
        c = self.channel.strip()
        if not c.startswith("@") and not c.lstrip("-").isdigit():
            return f"@{c}"
        return c

    def build_client(self) -> TelegramClient:
        if self._client is None:
            self._client = TelegramClient(self.session_name, self.api_id, self.api_hash)
        return self._client

    async def start(self) -> None:
        client = self.build_client()
        await client.start()
        logger.info("Telegram client authorized as %s", (await client.get_me()).username)

        channel = self._normalize_channel()

        @client.on(events.NewMessage(chats=channel))
        async def handler(event: events.NewMessage.Event) -> None:
            text = event.message.message or ""
            if not text.strip():
                return
            logger.debug("New message: %s", text.replace("\n", " ")[:200])
            await self.on_raw_message(text)

        logger.info("Listening on %s", channel)

    async def run_forever(self) -> None:
        await self.start()
        client = self.build_client()
        await client.run_until_disconnected()
