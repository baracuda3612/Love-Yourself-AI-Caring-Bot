"""Fetch a single bounded Telegram image for a Coach request."""

import asyncio
from base64 import b64encode
from io import BytesIO

from aiogram.exceptions import TelegramAPIError
from aiohttp import ClientError

IMAGE_MIME_TYPES = frozenset({"image/jpeg", "image/png", "image/webp"})
_MAX_BYTES = 5 * 1024 * 1024


class CoachImageError(ValueError):
    """A user-facing failure to read the attachment."""


def _check_size(size: int | None) -> None:
    if size is not None and size > _MAX_BYTES:
        raise CoachImageError("Фото завелике. Надішли зображення розміром до 5 МБ.")


class _ImageBuffer(BytesIO):
    def write(self, chunk):
        _check_size(self.tell() + len(chunk))
        return super().write(chunk)


async def load_coach_image(bot, file_id: str, *, file_size: int | None = None) -> str:
    _check_size(file_size)
    try:
        async with asyncio.timeout(10):
            file = await bot.get_file(file_id)
            _check_size(file.file_size)
            if not file.file_path:
                raise OSError("Telegram returned no file path")
            with _ImageBuffer() as destination:
                await bot.download_file(file.file_path, destination=destination)
                data = destination.getvalue()
    except (TelegramAPIError, ClientError, OSError):
        # Download exceptions can contain a Telegram URL with the bot token.
        raise CoachImageError("Не вдалося завантажити фото. Надішли його ще раз.") from None

    if data.startswith(b"\xff\xd8\xff"):
        mime = "image/jpeg"
    elif data.startswith(b"\x89PNG\r\n\x1a\n"):
        mime = "image/png"
    elif data.startswith(b"RIFF") and data[8:12] == b"WEBP":
        mime = "image/webp"
    else:
        raise CoachImageError("Не вдалося прочитати зображення. Надішли фото у форматі JPG, PNG або WebP.")
    return f"data:{mime};base64,{b64encode(data).decode('ascii')}"
