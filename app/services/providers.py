import logging
import time
from dataclasses import dataclass
from typing import Dict, List, Optional
from urllib.parse import urlsplit, urlunsplit
from uuid import UUID

import httpx
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.crypto import DecryptionError, decrypt_secret, encrypt_secret
from app.core.errors import AppError
from app.models.provider_config import ProviderConfig
from app.models.user import User
from app.schemas.provider import (
    ProviderConfigUpdate,
    ProviderTestRequest,
    ProviderTestResponse,
    ProviderView,
)
from app.services.provider_registry import (
    DEFAULT_GENERATION_PROVIDER_ID,
    EDGE_TTS_SPEC,
    PROVIDER_SPECS,
    ProviderSpec,
    get_provider_spec,
)
from app.services.safe_http import pinned_client
from app.services.url_guard import is_trusted_provider_url, validate_provider_base_url

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ProbeResult:
    success: bool
    message: str
    models: List[str]
    model: Optional[str] = None


def _has_default_scheme(url: str, spec: ProviderSpec) -> bool:
    """受信主机还必须保持运营方默认的协议（云厂商默认地址都是 HTTPS）。"""
    expected = urlsplit(spec.default_base_url).scheme.lower()
    if not expected:
        return True
    return urlsplit(url).scheme.lower() == expected


@dataclass
class ResolvedProvider:
    spec: ProviderSpec
    config: Optional[ProviderConfig]
    api_key: Optional[str]
    api_key_source: Optional[str]
    base_url: str
    default_model: str
    tts_base_url: Optional[str] = None
    tts_model: Optional[str] = None
    tts_voice: Optional[str] = None
    credential_unreadable: bool = False


def _secret_hint(secret: Optional[str]) -> Optional[str]:
    if not secret or len(secret) < 8:
        return None
    return f"****{secret[-4:]}"


def _secret_last4(secret: str) -> Optional[str]:
    return secret[-4:] if len(secret) >= 8 else None


def _hint_from_last4(last4: Optional[str]) -> Optional[str]:
    if not last4:
        return None
    return f"****{last4}"


def _environment_key_hint(secret: Optional[str]) -> Optional[str]:
    # Environment keys belong to the operator rather than the requesting account,
    # so not even the last four characters may reach the browser.
    return "****" if secret else None


def _qwen_tts_base_url(base_url: str) -> str:
    parsed = urlsplit(base_url)
    path = (parsed.path or '').rstrip('/')
    suffix = '/compatible-mode/v1'
    if path.endswith(suffix):
        path = path[: -len(suffix)] + '/api/v1'
    return urlunsplit((parsed.scheme, parsed.netloc, path, '', ''))


def _response_error(response: httpx.Response) -> str:
    message = ""
    try:
        payload = response.json()
        if isinstance(payload, dict):
            error = payload.get("error")
            if isinstance(error, dict):
                message = str(error.get("message") or error.get("code") or "")
            if not message:
                message = str(payload.get("message") or payload.get("detail") or "")
    except ValueError:
        message = response.text
    normalized = " ".join(message.split())
    return normalized[:240] or f"Provider returned HTTP {response.status_code}"


async def _probe_openai(
    base_url: str,
    api_key: Optional[str],
    model: str,
    timeout: float,
    *,
    text_only: bool = False,
    spec: Optional[ProviderSpec] = None,
    settings: Optional[Settings] = None,
) -> ProbeResult:
    headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
    try:
        async with pinned_client(
            timeout, base_url=base_url, spec=spec, settings=settings
        ) as client:
            names: List[str] = []
            try:
                models_response = await client.get(
                    f"{base_url}/models",
                    headers=headers,
                    timeout=min(timeout, 5.0),
                )
            except httpx.HTTPError:
                models_response = None
            if models_response is not None and models_response.status_code == 200:
                try:
                    payload = models_response.json()
                    items = payload.get("data", []) if isinstance(payload, dict) else []
                    names = [
                        str(item["id"])
                        for item in items
                        if isinstance(item, dict) and item.get("id")
                    ]
                except (ValueError, TypeError):
                    names = []

            request_payload: Dict[str, object] = {
                "model": model,
                "messages": [{"role": "user", "content": "Reply with OK"}],
                "max_tokens": 8,
                "temperature": 0,
            }
            if text_only:
                request_payload["modalities"] = ["text"]
            chat_response = await client.post(
                f"{base_url}/chat/completions",
                headers=headers,
                json=request_payload,
            )
            if chat_response.status_code == 200:
                actual_model = model
                try:
                    payload = chat_response.json()
                    if isinstance(payload, dict):
                        reported_model = payload.get("model")
                        if isinstance(reported_model, str) and reported_model.strip():
                            actual_model = reported_model.strip()
                except ValueError:
                    pass
                detail = f"Chat completion succeeded with {actual_model}."
                if names:
                    detail = f"{detail} {len(names)} models reported."
                return ProbeResult(True, detail, names, actual_model)
            if chat_response.status_code in {401, 403}:
                return ProbeResult(False, "Authentication failed (HTTP 401/403).", [])
            return ProbeResult(False, _response_error(chat_response), [])
    except httpx.TimeoutException:
        return ProbeResult(False, "Connection timed out.", [])
    except httpx.HTTPError:
        return ProbeResult(False, "Provider could not be reached.", [])


async def _probe_anthropic(
    base_url: str,
    api_key: Optional[str],
    model: str,
    timeout: float,
    *,
    spec: Optional[ProviderSpec] = None,
    settings: Optional[Settings] = None,
) -> ProbeResult:
    headers = {
        "anthropic-version": "2023-06-01",
        "Content-Type": "application/json",
    }
    if api_key:
        headers["x-api-key"] = api_key
    try:
        async with pinned_client(
            timeout, base_url=base_url, spec=spec, settings=settings
        ) as client:
            response = await client.post(
                f"{base_url}/messages",
                headers=headers,
                json={
                    "model": model,
                    "max_tokens": 1,
                    "messages": [{"role": "user", "content": "Reply with OK"}],
                },
            )
        if response.status_code == 200:
            return ProbeResult(True, "Connected. Messages API succeeded.", [])
        if response.status_code in {401, 403}:
            return ProbeResult(False, "Authentication failed (HTTP 401/403).", [])
        return ProbeResult(False, _response_error(response), [])
    except httpx.TimeoutException:
        return ProbeResult(False, "Connection timed out.", [])
    except httpx.HTTPError:
        return ProbeResult(False, "Provider could not be reached.", [])


class ProviderConfigService:
    def __init__(self, db: AsyncSession, settings: Settings) -> None:
        self.db = db
        self.settings = settings

    async def list_providers(self, owner: User) -> List[ProviderView]:
        configs = await self._configs_by_provider(owner.id)
        return [
            self._provider_view(spec, configs.get(spec.id))
            for spec in PROVIDER_SPECS.values()
        ]

    async def get_provider(self, owner: User, provider_id: str) -> ProviderView:
        spec = self._spec(provider_id)
        config = await self._get_config(owner.id, provider_id)
        return self._provider_view(spec, config)

    async def update_config(
        self,
        owner: User,
        provider_id: str,
        payload: ProviderConfigUpdate,
    ) -> ProviderView:
        spec = self._spec(provider_id)
        config = await self._get_config(owner.id, provider_id)
        is_new = config is None
        if config is None:
            config = ProviderConfig(owner_id=owner.id, provider_id=provider_id)
            self.db.add(config)

        if payload.clear_api_key:
            config.encrypted_api_key = None
            config.api_key_last4 = None
        elif payload.api_key is not None:
            config.encrypted_api_key = encrypt_secret(payload.api_key, self.settings)
            config.api_key_last4 = _secret_last4(payload.api_key)

        if "base_url" in payload.model_fields_set:
            if payload.base_url:
                config.base_url = await validate_provider_base_url(
                    payload.base_url, spec, self.settings
                )
            else:
                config.base_url = spec.default_base_url
        elif config.base_url is None:
            config.base_url = self._environment_value(spec.env_base_url_setting) or spec.default_base_url

        if "default_model" in payload.model_fields_set:
            config.default_model = payload.default_model or self._default_model(spec)
        elif config.default_model is None:
            config.default_model = self._default_model(spec)

        if payload.clear_tts:
            config.tts_base_url = None
            config.tts_model = None
            config.tts_voice = None
        else:
            if "tts_base_url" in payload.model_fields_set:
                if payload.tts_base_url:
                    config.tts_base_url = await validate_provider_base_url(
                        payload.tts_base_url, spec, self.settings
                    )
                else:
                    config.tts_base_url = None
            if "tts_model" in payload.model_fields_set:
                config.tts_model = payload.tts_model or None
            if "tts_voice" in payload.model_fields_set:
                config.tts_voice = payload.tts_voice or None

        if payload.is_default is True:
            await self.db.execute(
                update(ProviderConfig)
                .where(
                    ProviderConfig.owner_id == owner.id,
                    ProviderConfig.provider_id != provider_id,
                )
                .values(is_default=False)
            )
            config.is_default = True
        elif payload.is_default is False:
            config.is_default = False
        elif is_new:
            config.is_default = False

        try:
            await self.db.commit()
        except IntegrityError as exc:
            await self.db.rollback()
            raise AppError(
                409,
                "PROVIDER_CONFIG_CONFLICT",
                "Provider configuration could not be saved",
            ) from exc
        await self.db.refresh(config)
        return self._provider_view(spec, config)

    async def delete_config(self, owner: User, provider_id: str) -> None:
        self._spec(provider_id)
        config = await self._get_config(owner.id, provider_id)
        if config is None:
            raise AppError(404, "PROVIDER_CONFIG_NOT_FOUND", "Provider config not found")
        await self.db.delete(config)
        await self.db.commit()

    async def test_connection(
        self,
        owner: User,
        provider_id: str,
        override: Optional[ProviderTestRequest] = None,
    ) -> ProviderTestResponse:
        spec = self._spec(provider_id)
        config = await self._get_config(owner.id, provider_id)
        resolved = self._resolve(spec, config)
        if override is not None:
            if override.api_key is not None:
                resolved.api_key = override.api_key
                resolved.api_key_source = "user"
            if "base_url" in override.model_fields_set:
                if override.base_url is not None:
                    resolved.base_url = await validate_provider_base_url(
                        override.base_url, spec, self.settings
                    )
                else:
                    resolved.base_url = spec.default_base_url
            if override.default_model is not None:
                resolved.default_model = override.default_model

        resolved.base_url = await validate_provider_base_url(
            resolved.base_url, spec, self.settings
        )
        self._guard_environment_key(resolved)
        self._ensure_api_key(resolved)

        started_at = time.perf_counter()
        if spec.protocol == "anthropic":
            result = await _probe_anthropic(
                resolved.base_url,
                resolved.api_key,
                resolved.default_model,
                self.settings.provider_test_timeout_seconds,
                spec=spec,
                settings=self.settings,
            )
        else:
            probe_options: Dict[str, bool] = {}
            if spec.id == "qwen" and "omni" in resolved.default_model.lower():
                probe_options["text_only"] = True
            result = await _probe_openai(
                resolved.base_url,
                resolved.api_key,
                resolved.default_model,
                self.settings.provider_test_timeout_seconds,
                spec=spec,
                settings=self.settings,
                **probe_options,
            )
        latency_ms = int((time.perf_counter() - started_at) * 1000)
        return ProviderTestResponse(
            provider_id=provider_id,
            success=result.success,
            message=result.message,
            latency_ms=latency_ms,
            model=result.model or resolved.default_model,
            models=result.models[:50],
        )

    async def resolve_generation_candidates(
        self, owner: User, provider_id: Optional[str] = None
    ) -> List[ResolvedProvider]:
        selected_id = provider_id
        if selected_id is None:
            selected_config = await self.db.scalar(
                select(ProviderConfig)
                .where(
                    ProviderConfig.owner_id == owner.id,
                    ProviderConfig.is_default.is_(True),
                )
                .limit(1)
            )
            selected_id = (
                selected_config.provider_id
                if selected_config is not None
                else DEFAULT_GENERATION_PROVIDER_ID
            )
        primary = await self._resolve_ready(owner, selected_id)
        candidates = [primary]
        if primary.spec.id != DEFAULT_GENERATION_PROVIDER_ID:
            return candidates
        fallback = await self._resolve_fallback(owner)
        if fallback is not None:
            candidates.append(fallback)
        return candidates

    async def resolve_for_generation(
        self, owner: User, provider_id: Optional[str] = None
    ) -> ResolvedProvider:
        candidates = await self.resolve_generation_candidates(owner, provider_id)
        return candidates[0]

    async def _resolve_ready(
        self, owner: User, provider_id: str
    ) -> ResolvedProvider:
        spec = self._spec(provider_id)
        config = await self._get_config(owner.id, provider_id)
        resolved = self._resolve(spec, config)
        resolved.base_url = await validate_provider_base_url(
            resolved.base_url, spec, self.settings
        )
        self._ensure_api_key(resolved)
        return resolved

    async def _resolve_fallback(self, owner: User) -> Optional[ResolvedProvider]:
        configs = await self.db.scalars(
            select(ProviderConfig)
            .where(
                ProviderConfig.owner_id == owner.id,
                ProviderConfig.provider_id != DEFAULT_GENERATION_PROVIDER_ID,
            )
            .order_by(ProviderConfig.updated_at.desc().nullslast(), ProviderConfig.id)
        )
        for config in configs.all():
            spec = get_provider_spec(config.provider_id)
            if spec is None:
                continue
            resolved = self._resolve(spec, config)
            if spec.requires_api_key and not resolved.api_key:
                continue
            try:
                resolved.base_url = await validate_provider_base_url(
                    resolved.base_url, spec, self.settings
                )
            except AppError:
                continue
            return resolved
        return None

    async def resolve_tts_provider(
        self,
        owner: User,
        provider_id: Optional[str] = None,
        model: Optional[str] = None,
        voice: Optional[str] = None,
    ) -> ResolvedProvider:
        selected_id = provider_id or self.settings.tts_provider_id
        if selected_id == EDGE_TTS_SPEC.id:
            selected_voice = voice or EDGE_TTS_SPEC.tts_default_voice
            if selected_voice not in EDGE_TTS_SPEC.tts_voices:
                raise AppError(
                    422,
                    "TTS_VOICE_NOT_SUPPORTED",
                    f"{selected_voice} is not a supported Edge TTS voice",
                )
            return ResolvedProvider(
                spec=EDGE_TTS_SPEC,
                config=None,
                api_key=None,
                api_key_source=None,
                base_url="",
                default_model=EDGE_TTS_SPEC.tts_default_model or "edge-tts",
                tts_base_url=None,
                tts_model=EDGE_TTS_SPEC.tts_default_model,
                tts_voice=selected_voice,
            )
        spec = self._spec(selected_id)
        if not spec.supports_tts:
            raise AppError(
                422,
                "TTS_NOT_SUPPORTED",
                f"{spec.label} does not provide speech synthesis",
            )
        config = await self._get_config(owner.id, selected_id)
        resolved = self._resolve(spec, config)
        resolved.tts_base_url = await validate_provider_base_url(
            resolved.tts_base_url or resolved.base_url, spec, self.settings
        )
        if model:
            resolved.tts_model = model
        if voice:
            resolved.tts_voice = voice
        self._ensure_api_key(resolved)
        return resolved

    async def _configs_by_provider(self, owner_id: UUID) -> Dict[str, ProviderConfig]:
        result = await self.db.execute(
            select(ProviderConfig).where(ProviderConfig.owner_id == owner_id)
        )
        return {config.provider_id: config for config in result.scalars().all()}

    async def _get_config(
        self, owner_id: UUID, provider_id: str
    ) -> Optional[ProviderConfig]:
        return await self.db.scalar(
            select(ProviderConfig).where(
                ProviderConfig.owner_id == owner_id,
                ProviderConfig.provider_id == provider_id,
            )
        )

    def _ensure_api_key(self, resolved: ResolvedProvider) -> None:
        if not resolved.spec.requires_api_key or resolved.api_key:
            return
        if resolved.credential_unreadable:
            raise AppError(
                422,
                "PROVIDER_KEY_UNREADABLE",
                "Stored API key could not be decrypted; re-enter it in provider settings",
            )
        raise AppError(
            422,
            "PROVIDER_API_KEY_REQUIRED",
            "This provider requires an API key",
        )

    def _provider_view(
        self, spec: ProviderSpec, config: Optional[ProviderConfig]
    ) -> ProviderView:
        resolved = self._resolve(spec, config)
        has_stored_key = bool(config is not None and config.encrypted_api_key)
        use_environment_key = (
            resolved.api_key_source == "environment" and resolved.api_key is not None
        )
        if use_environment_key:
            api_key_hint = _environment_key_hint(resolved.api_key)
        elif has_stored_key and config is not None:
            api_key_hint = _hint_from_last4(config.api_key_last4)
        else:
            api_key_hint = _secret_hint(resolved.api_key)
        api_key_source = resolved.api_key_source
        if has_stored_key and not use_environment_key:
            api_key_source = "user"
        return ProviderView(
            id=spec.id,
            label=spec.label,
            description=spec.description,
            protocol=spec.protocol,  # type: ignore[arg-type]
            default_base_url=spec.default_base_url,
            alternate_base_urls=list(spec.alternate_base_urls),
            requires_api_key=spec.requires_api_key,
            supports_model_discovery=spec.supports_model_discovery,
            default_models=list(spec.default_models),
            configured=config is not None,
            api_key_configured=has_stored_key or resolved.api_key is not None,
            api_key_hint=api_key_hint,
            api_key_source=api_key_source,  # type: ignore[arg-type]
            api_key_readable=not resolved.credential_unreadable or use_environment_key,
            base_url=resolved.base_url,
            default_model=resolved.default_model,
            is_default=bool(config and config.is_default),
            updated_at=config.updated_at if config else None,
            supports_tts=spec.supports_tts,
            tts_models=[spec.tts_default_model] if spec.tts_default_model else [],
            tts_voices=list(spec.tts_voices),
            tts_base_url=config.tts_base_url if config else None,
            tts_model=config.tts_model if config else None,
            tts_voice=config.tts_voice if config else None,
            tts_effective_base_url=resolved.tts_base_url if spec.supports_tts else None,
            tts_effective_model=resolved.tts_model,
            tts_effective_voice=resolved.tts_voice,
        )

    def _resolve(
        self, spec: ProviderSpec, config: Optional[ProviderConfig]
    ) -> ResolvedProvider:
        user_key: Optional[str] = None
        credential_unreadable = False
        if config is not None and config.encrypted_api_key:
            try:
                user_key = decrypt_secret(config.encrypted_api_key, self.settings)
            except DecryptionError:
                credential_unreadable = True
                logger.warning(
                    "Stored API key for provider %s could not be decrypted; "
                    "the owner must re-enter it",
                    spec.id,
                )
        env_key = self._environment_api_key(spec)
        api_key = user_key or env_key
        api_key_source = "user" if user_key else ("environment" if env_key else None)

        base_url = (
            (config.base_url if config is not None else None)
            or self._environment_value(spec.env_base_url_setting)
            or spec.default_base_url
        )
        default_model = (
            (config.default_model if config is not None else None)
            or self._environment_value(spec.env_model_setting)
            or spec.default_models[0]
        )
        tts_base_url: Optional[str] = None
        tts_model: Optional[str] = None
        tts_voice: Optional[str] = None
        if spec.supports_tts:
            configured_base = config.base_url if config is not None else None
            base_is_default = (configured_base or spec.default_base_url).rstrip(
                "/"
            ) == spec.default_base_url.rstrip("/")
            tts_base_url = (
                (config.tts_base_url if config is not None else None)
                or (
                    spec.tts_default_base_url
                    if spec.tts_default_base_url and base_is_default
                    else (
                        _qwen_tts_base_url(base_url)
                        if spec.id == 'qwen'
                        else base_url
                    )
                )
            )
            tts_model = (
                (config.tts_model if config is not None else None)
                or spec.tts_default_model
            )
            tts_voice = (
                (config.tts_voice if config is not None else None)
                or spec.tts_default_voice
            )
        resolved = ResolvedProvider(
            spec=spec,
            config=config,
            api_key=api_key,
            api_key_source=api_key_source,
            base_url=base_url,
            default_model=default_model,
            tts_base_url=tts_base_url,
            tts_model=tts_model,
            tts_voice=tts_voice,
            credential_unreadable=credential_unreadable,
        )
        self._guard_environment_key(resolved)
        return resolved

    def _guard_environment_key(self, resolved: ResolvedProvider) -> None:
        """运营方的环境密钥只发往受信任主机，不能跟着用户自填的 base_url 走。"""
        if resolved.api_key_source != "environment":
            return
        env_base = self._environment_value(resolved.spec.env_base_url_setting)
        for url in (resolved.base_url, resolved.tts_base_url):
            if not url:
                continue
            # 受信主机也不能把环境密钥降级到明文 HTTP（云厂商默认地址都是 HTTPS）。
            if is_trusted_provider_url(url, resolved.spec) and _has_default_scheme(
                url, resolved.spec
            ):
                continue
            if env_base and url.rstrip("/") == env_base.rstrip("/"):
                continue
            resolved.api_key = None
            resolved.api_key_source = None
            return

    def _environment_value(self, setting_name: Optional[str]) -> Optional[str]:
        if not setting_name:
            return None
        value = getattr(self.settings, setting_name, None)
        return value.strip() if isinstance(value, str) and value.strip() else None

    def _environment_api_key(self, spec: ProviderSpec) -> Optional[str]:
        value = self._environment_value(spec.env_key_setting)
        if value:
            return value
        for alias in spec.env_key_aliases:
            value = self._environment_value(alias)
            if value:
                return value
        return None

    def _default_model(self, spec: ProviderSpec) -> str:
        return (
            self._environment_value(spec.env_model_setting) or spec.default_models[0]
        )

    def _spec(self, provider_id: str) -> ProviderSpec:
        spec = get_provider_spec(provider_id)
        if spec is None:
            raise AppError(404, "PROVIDER_NOT_FOUND", "Provider not found")
        return spec
