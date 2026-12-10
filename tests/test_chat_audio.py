from typing import Any, Dict, List

from httpx import AsyncClient
from support import register_and_verify
from test_chat import build_classroom, login

from app.core.config import settings
from app.core.errors import AppError
from app.services.chat import ChatService
from app.services.tts import SynthesizedAudio

API = settings.api_v1_prefix


async def _send_answer(
    client: AsyncClient,
    headers: Dict[str, str],
    monkeypatch: Any,
    course_id: str,
    answer: str,
) -> Dict[str, Any]:
    async def fake_provider(
        self: ChatService, resolved: Any, user_prompt: str
    ) -> str:
        return answer

    monkeypatch.setattr(ChatService, "_call_provider", fake_provider)
    response = await client.post(
        f"{API}/courses/{course_id}/chat/messages",
        headers=headers,
        json={"message": "请解释这个问题"},
    )
    assert response.status_code == 200, response.text
    return response.json()


async def test_chat_audio_is_fixed_to_xiaoxiao_and_reused(
    client: AsyncClient, monkeypatch: Any
) -> None:
    headers = await login(client, "chat-audio@example.com")
    course_id = await build_classroom(client, headers, monkeypatch)
    reply = await _send_answer(
        client,
        headers,
        monkeypatch,
        course_id,
        "## 标题\n\n**重点**：$\\frac{1}{2}$。[链接](https://example.com)",
    )
    message_id = reply["reply"]["id"]
    calls: List[Dict[str, Any]] = []

    async def fake_synthesize(
        resolved: Any,
        text: str,
        *,
        speed: float,
        timeout: float,
        max_bytes: int,
    ) -> SynthesizedAudio:
        calls.append(
            {
                "provider": resolved.spec.id,
                "voice": resolved.tts_voice,
                "text": text,
                "speed": speed,
            }
        )
        return SynthesizedAudio(
            data=b"FAKE-MP3-AUDIO",
            format="mp3",
            mime_type="audio/mpeg",
            duration_ms=1200,
        )

    monkeypatch.setattr("app.services.chat_audio.synthesize_speech", fake_synthesize)

    first = await client.post(
        f"{API}/courses/{course_id}/chat/messages/{message_id}/audio",
        headers=headers,
    )
    assert first.status_code == 200, first.text
    body = first.json()
    assert body["created"] is True
    assert body["voice"] == "zh-CN-XiaoxiaoNeural"
    assert body["mime_type"] == "audio/mpeg"
    assert body["duration_ms"] == 1200
    assert calls[0]["provider"] == "edge-tts"
    assert calls[0]["voice"] == "zh-CN-XiaoxiaoNeural"
    assert calls[0]["speed"] == 1.0
    assert "重点" in calls[0]["text"]
    assert "**" not in calls[0]["text"]
    assert "https://" not in calls[0]["text"]

    content = await client.get(body["content_url"], headers=headers)
    assert content.status_code == 200
    assert content.content == b"FAKE-MP3-AUDIO"
    assert content.headers["content-type"].startswith("audio/mpeg")

    thread = await client.get(f"{API}/courses/{course_id}/chat", headers=headers)
    assert thread.status_code == 200, thread.text
    assistant = thread.json()["messages"][1]
    assert assistant["audio_media_id"] == body["media_id"]

    second = await client.post(
        f"{API}/courses/{course_id}/chat/messages/{message_id}/audio",
        headers=headers,
    )
    assert second.status_code == 200, second.text
    assert second.json()["created"] is False
    assert second.json()["media_id"] == body["media_id"]
    assert len(calls) == 1


async def test_chat_audio_splits_long_answers_and_strips_inner_id3_tags(
    client: AsyncClient, monkeypatch: Any
) -> None:
    headers = await login(client, "chat-audio-chunks@example.com")
    course_id = await build_classroom(client, headers, monkeypatch)
    reply = await _send_answer(
        client,
        headers,
        monkeypatch,
        course_id,
        "第一句。第二句。第三句。",
    )
    calls: List[str] = []
    id3_header = b"ID3\x04\x00\x00\x00\x00\x00\x00"

    async def fake_synthesize(
        resolved: Any,
        text: str,
        *,
        speed: float,
        timeout: float,
        max_bytes: int,
    ) -> SynthesizedAudio:
        calls.append(text)
        return SynthesizedAudio(
            data=id3_header + text.encode(),
            format="mp3",
            mime_type="audio/mpeg",
            duration_ms=100,
        )

    monkeypatch.setattr("app.services.chat_audio.synthesize_speech", fake_synthesize)
    monkeypatch.setattr(settings, "tts_max_text_chars", 4)
    response = await client.post(
        f"{API}/courses/{course_id}/chat/messages/{reply['reply']['id']}/audio",
        headers=headers,
    )
    assert response.status_code == 200, response.text
    assert len(calls) == 3
    content = await client.get(response.json()["content_url"], headers=headers)
    assert content.status_code == 200
    assert content.content == (
        id3_header
        + "第一句。".encode()
        + "第二句。".encode()
        + "第三句。".encode()
    )
    assert response.json()["duration_ms"] == 300


async def test_chat_audio_tts_failure_does_not_link_media(
    client: AsyncClient, monkeypatch: Any
) -> None:
    headers = await login(client, "chat-audio-failure@example.com")
    course_id = await build_classroom(client, headers, monkeypatch)
    reply = await _send_answer(
        client,
        headers,
        monkeypatch,
        course_id,
        "TEACHER-ANSWER",
    )

    async def fake_synthesize(
        resolved: Any,
        text: str,
        *,
        speed: float,
        timeout: float,
        max_bytes: int,
    ) -> SynthesizedAudio:
        raise AppError(502, "TTS_PROVIDER_ERROR", "Speech synthesis failed")

    monkeypatch.setattr("app.services.chat_audio.synthesize_speech", fake_synthesize)
    response = await client.post(
        f"{API}/courses/{course_id}/chat/messages/{reply['reply']['id']}/audio",
        headers=headers,
    )
    assert response.status_code == 502
    assert response.json()["error"]["code"] == "TTS_PROVIDER_ERROR"

    thread = await client.get(f"{API}/courses/{course_id}/chat", headers=headers)
    assert thread.status_code == 200
    assert thread.json()["messages"][1]["audio_media_id"] is None


async def test_chat_audio_rejects_user_message_and_other_owner(
    client: AsyncClient, monkeypatch: Any
) -> None:
    headers = await login(client, "chat-audio-owner@example.com")
    course_id = await build_classroom(client, headers, monkeypatch)
    reply = await _send_answer(
        client,
        headers,
        monkeypatch,
        course_id,
        "TEACHER-ANSWER",
    )

    user_response = await client.post(
        f"{API}/courses/{course_id}/chat/messages/{reply['question']['id']}/audio",
        headers=headers,
    )
    assert user_response.status_code == 422
    assert user_response.json()["error"]["code"] == "CHAT_AUDIO_NOT_AVAILABLE"

    other = await register_and_verify(
        client, "chat-audio-other@example.com", display_name="Other"
    )
    other_headers = {"Authorization": f"Bearer {other.json()['access_token']}"}
    other_response = await client.post(
        f"{API}/courses/{course_id}/chat/messages/{reply['reply']['id']}/audio",
        headers=other_headers,
    )
    assert other_response.status_code == 404
    assert other_response.json()["error"]["code"] == "COURSE_NOT_FOUND"
