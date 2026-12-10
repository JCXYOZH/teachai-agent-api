import hashlib
import logging
from typing import List, Optional
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.errors import AppError
from app.models.chat import CourseChatMessage, CourseChatSession
from app.models.course import Course
from app.models.media import MediaAsset
from app.models.user import User
from app.schemas.chat import ChatMessageAudioView
from app.services.media_storage import LocalMediaStorage
from app.services.provider_registry import EDGE_TTS_SPEC
from app.services.providers import ProviderConfigService, ResolvedProvider
from app.services.speech_text import markdown_to_speech_text, split_speech_text
from app.services.tts import SynthesizedAudio, audio_duration_ms, synthesize_speech

logger = logging.getLogger(__name__)

CHAT_TTS_VOICE = "zh-CN-XiaoxiaoNeural"
CHAT_TTS_MODEL = "edge-tts"
CHAT_TTS_SPEED = 1.0


class ChatAudioService:
    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        self.db = db
        self.settings = settings
        self.storage = LocalMediaStorage(settings)

    async def get_or_create(
        self, owner: User, course_id: UUID, message_id: UUID
    ) -> ChatMessageAudioView:
        course = await self.db.scalar(
            select(Course).where(
                Course.id == course_id,
                Course.owner_id == owner.id,
                Course.deleted_at.is_(None),
            )
        )
        if course is None:
            raise AppError(404, "COURSE_NOT_FOUND", "Course not found")

        session = await self.db.scalar(
            select(CourseChatSession).where(
                CourseChatSession.owner_id == owner.id,
                CourseChatSession.course_id == course.id,
            )
        )
        if session is None:
            raise AppError(404, "CHAT_MESSAGE_NOT_FOUND", "Chat message not found")

        message = await self.db.scalar(
            select(CourseChatMessage)
            .where(
                CourseChatMessage.id == message_id,
                CourseChatMessage.owner_id == owner.id,
                CourseChatMessage.session_id == session.id,
            )
            .with_for_update()
        )
        if message is None:
            raise AppError(404, "CHAT_MESSAGE_NOT_FOUND", "Chat message not found")
        if message.role != "assistant":
            raise AppError(
                422,
                "CHAT_AUDIO_NOT_AVAILABLE",
                "Only teacher answers can be converted to audio",
            )
        if message.stage_id is None:
            raise AppError(
                409,
                "CHAT_AUDIO_STAGE_UNAVAILABLE",
                "The classroom stage for this answer is no longer available",
            )

        speech_text = markdown_to_speech_text(message.content)
        if not speech_text:
            raise AppError(
                422,
                "CHAT_AUDIO_NO_TEXT",
                "This answer does not contain text that can be spoken",
            )

        resolved = await ProviderConfigService(
            self.db, self.settings
        ).resolve_tts_provider(
            owner,
            EDGE_TTS_SPEC.id,
            CHAT_TTS_MODEL,
            CHAT_TTS_VOICE,
        )
        content_hash = _content_hash(
            provider_id=resolved.spec.id,
            model=resolved.tts_model or "",
            voice=resolved.tts_voice or "",
            speed=CHAT_TTS_SPEED,
            text=speech_text,
        )
        action_id = f"chat:{message.id}"
        asset = await self._find_asset(owner.id, message, action_id)

        if (
            asset is not None
            and asset.content_hash == content_hash
            and self.storage.exists(owner.id, asset.id, asset.storage_key)
        ):
            if message.audio_media_id != asset.id:
                message.audio_media_id = asset.id
                await self.db.commit()
            return self._view(asset, message.id, created=False)

        audio = await self._synthesize(resolved, speech_text)
        media_id = asset.id if asset is not None else uuid4()
        saved = await self.storage.save_bytes(
            owner.id, media_id, "audio", audio.format, audio.data
        )
        if asset is None:
            asset = MediaAsset(
                id=media_id,
                owner_id=owner.id,
                course_id=course.id,
                stage_id=message.stage_id,
                scene_id=message.scene_id,
                action_id=action_id,
                kind="audio",
            )
            self.db.add(asset)

        asset.course_id = course.id
        asset.stage_id = message.stage_id
        asset.scene_id = message.scene_id
        asset.action_id = action_id
        asset.provider_id = resolved.spec.id
        asset.model_name = resolved.tts_model
        asset.voice = resolved.tts_voice
        asset.format = audio.format
        asset.mime_type = audio.mime_type
        asset.size_bytes = saved.size_bytes
        asset.duration_ms = audio.duration_ms
        asset.sha256 = saved.sha256
        asset.content_hash = content_hash
        asset.storage_key = saved.storage_key
        asset.media_metadata = {
            "purpose": "teacher_chat_reply",
            "message_id": str(message.id),
            "text_chars": len(speech_text),
            "speed": CHAT_TTS_SPEED,
        }
        # The message FK points at the media row, so the insert/update must
        # reach PostgreSQL before the message link is flushed.
        await self.db.flush()
        message.audio_media_id = asset.id
        await self.db.commit()
        await self.db.refresh(asset)
        return self._view(asset, message.id, created=True)

    async def _find_asset(
        self, owner_id: UUID, message: CourseChatMessage, action_id: str
    ) -> Optional[MediaAsset]:
        if message.audio_media_id is not None:
            linked = await self.db.scalar(
                select(MediaAsset)
                .where(
                    MediaAsset.id == message.audio_media_id,
                    MediaAsset.owner_id == owner_id,
                    MediaAsset.kind == "audio",
                )
                .with_for_update()
            )
            if linked is not None:
                return linked
        return await self.db.scalar(
            select(MediaAsset)
            .where(
                MediaAsset.owner_id == owner_id,
                MediaAsset.kind == "audio",
                MediaAsset.action_id == action_id,
            )
            .order_by(MediaAsset.created_at.desc())
            .limit(1)
            .with_for_update()
        )

    async def _synthesize(
        self, resolved: ResolvedProvider, text: str
    ) -> SynthesizedAudio:
        chunks = split_speech_text(text, self.settings.tts_max_text_chars)
        if not chunks:
            raise AppError(
                422,
                "CHAT_AUDIO_NO_TEXT",
                "This answer does not contain text that can be spoken",
            )

        audio_chunks: List[SynthesizedAudio] = []
        total_bytes = 0
        for chunk in chunks:
            audio = await synthesize_speech(
                resolved,
                chunk,
                speed=CHAT_TTS_SPEED,
                timeout=self.settings.tts_generation_timeout_seconds,
                max_bytes=self.settings.tts_max_audio_bytes,
            )
            if audio.format != "mp3":
                raise AppError(
                    502,
                    "CHAT_AUDIO_INVALID_FORMAT",
                    "Teacher answer audio must be MP3",
                )
            payload = audio.data if not audio_chunks else _strip_id3(audio.data)
            total_bytes += len(payload)
            if total_bytes > self.settings.tts_max_audio_bytes:
                raise AppError(
                    502,
                    "CHAT_AUDIO_TOO_LARGE",
                    "Generated teacher answer audio exceeds the size limit",
                )
            audio_chunks.append(
                SynthesizedAudio(
                    data=payload,
                    format=audio.format,
                    mime_type=audio.mime_type,
                    duration_ms=audio.duration_ms,
                )
            )

        combined = b"".join(item.data for item in audio_chunks)
        durations = [item.duration_ms for item in audio_chunks]
        duration_ms = (
            sum(item for item in durations if item is not None)
            if all(item is not None for item in durations)
            else audio_duration_ms(combined, "mp3")
        )
        return SynthesizedAudio(
            data=combined,
            format="mp3",
            mime_type="audio/mpeg",
            duration_ms=duration_ms,
        )

    def _view(
        self, asset: MediaAsset, message_id: UUID, *, created: bool
    ) -> ChatMessageAudioView:
        return ChatMessageAudioView(
            message_id=message_id,
            media_id=asset.id,
            content_url=f"{self.settings.api_v1_prefix}/media/{asset.id}/content",
            format=asset.format,
            mime_type=asset.mime_type,
            size_bytes=asset.size_bytes,
            duration_ms=asset.duration_ms,
            voice=asset.voice or CHAT_TTS_VOICE,
            created=created,
        )


def _content_hash(
    *, provider_id: str, model: str, voice: str, speed: float, text: str
) -> str:
    material = f"{provider_id}\n{model}\n{voice}\n{speed:.2f}\n{text}"
    return hashlib.sha256(material.encode("utf-8")).hexdigest()


def _strip_id3(data: bytes) -> bytes:
    if len(data) < 10 or data[:3] != b"ID3":
        return data
    size = (
        (data[6] & 0x7F) << 21
        | (data[7] & 0x7F) << 14
        | (data[8] & 0x7F) << 7
        | (data[9] & 0x7F)
    )
    offset = 10 + size
    return data[offset:] if offset < len(data) else data
