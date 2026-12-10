from functools import lru_cache
from pathlib import Path
from typing import List, Optional, Set
from urllib.parse import urlsplit

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DEFAULT_JWT_SECRET = "development-only-secret-change-before-production-5f2a9c"

IMAGE_PROVIDER_IDS = {"qwen", "pollinations", "huggingface", "cloudflare"}
# Largest source image (width * height) the image pipeline decodes. Generated
# illustrations are ~1-4 MP, so 25 MP leaves headroom while keeping a crafted
# image from allocating hundreds of megabytes per decode.
DEFAULT_IMAGE_MAX_PIXELS = 25_000_000


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    app_name: str = "TeachAI Agent API"
    app_version: str = "0.1.0"
    app_env: str = "development"
    api_v1_prefix: str = "/api/v1"
    # None follows APP_ENV: Swagger UI / OpenAPI schema stay off in production.
    api_docs_enabled: Optional[bool] = None

    database_url: str = (
        "postgresql+asyncpg://postgres:postgres@127.0.0.1:5432/teachai_agent"
    )
    jwt_secret: str = DEFAULT_JWT_SECRET
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = "teachai-agent-api"
    access_token_minutes: int = 15
    refresh_token_days: int = 30

    cors_origins: str = "http://localhost:3000,http://127.0.0.1:3000"
    log_level: str = "INFO"
    metrics_snapshot_seconds: int = 300
    trust_proxy_headers: bool = False
    cookie_secure: bool = False
    cookie_domain: Optional[str] = None
    refresh_cookie_name: str = "teachai_refresh"
    csrf_cookie_name: str = "teachai_csrf"

    asset_storage_root: Path = Path(r"E:\Backups\Data\TeachAIAgent")
    asset_max_bytes: int = 50 * 1024 * 1024
    asset_max_extracted_chars: int = 2_000_000
    asset_parse_timeout_seconds: float = 60.0
    ocr_enabled: bool = True
    ocr_base_url: str = "http://127.0.0.1:8001"
    ocr_timeout_seconds: float = 120.0

    llama_base_url: str = "http://127.0.0.1:65535/v1"
    llama_api_key: str = ""
    llama_model: str = "Qwen3.6-35B-A3B"

    provider_key_encryption_secret: Optional[str] = None
    provider_allow_insecure_http: str = ""
    provider_test_timeout_seconds: float = 20.0
    outline_material_char_limit: int = 16_000
    outline_generation_timeout_seconds: float = 600.0
    classroom_material_char_limit: int = 12_000
    classroom_generation_timeout_seconds: float = 600.0
    chat_max_message_chars: int = 2000
    chat_history_messages: int = 12
    chat_material_char_limit: int = 6000
    chat_generation_timeout_seconds: float = 180.0
    chat_max_tokens: int = 1500
    chat_daily_message_limit: int = 200
    tts_provider_id: str = "qwen"
    tts_generation_timeout_seconds: float = 120.0
    tts_max_text_chars: int = 6000
    tts_max_audio_bytes: int = 20 * 1024 * 1024
    image_provider_id: str = "qwen"
    image_model: str = "qwen-image-3.0"
    image_generation_timeout_seconds: float = 180.0
    image_max_download_bytes: int = 25 * 1024 * 1024
    image_max_pixels: int = DEFAULT_IMAGE_MAX_PIXELS
    image_max_width: int = 1600
    image_max_height: int = 900
    image_webp_quality: int = 82
    image_max_per_classroom: int = 6
    image_concurrency: int = 2
    image_target_width: int = 1024
    image_target_height: int = 576
    image_pollinations_base_url: str = "https://image.pollinations.ai/prompt"
    image_pollinations_model: str = "flux"
    image_pollinations_token: str = ""
    # 免费额度下每个 IP 大约每 45 秒允许生成一张图片。
    image_pollinations_min_interval_seconds: float = 45.0
    image_fallback_chain: str = "pollinations"
    image_hf_endpoint: str = "https://api-inference.huggingface.co/models"
    image_hf_model: str = "black-forest-labs/FLUX.1-schnell"
    image_hf_token: str = ""
    image_cloudflare_account_id: str = ""
    image_cloudflare_api_token: str = ""
    image_cloudflare_model: str = "@cf/black-forest-labs/flux-1-schnell"
    image_quality_enabled: bool = True
    image_quality_min_score: int = 60
    image_quality_retry: int = 1
    image_quality_vlm_enabled: bool = False
    image_quality_vlm_provider_id: str = "qwen"
    image_quality_vlm_model: str = "qwen3-vl-plus"
    image_quality_vlm_timeout_seconds: float = 45.0
    # 进程内生成任务工作池，以 generation_jobs 表作为任务来源。
    generation_queue_enabled: bool = True
    generation_worker_concurrency: int = 1
    generation_queue_poll_seconds: float = 1.0
    generation_job_stale_seconds: int = 1800
    generation_job_startup_grace_seconds: int = 0
    generation_job_max_attempts: int = 2
    export_max_bytes: int = 40 * 1024 * 1024
    openai_api_key: str = ""
    anthropic_api_key: str = ""
    deepseek_api_key: str = ""
    qwen_api_key: str = ""
    dashscope_api_key: str = ""
    glm_api_key: str = ""
    kimi_api_key: str = ""

    # 注册邮箱验证。非开发环境下使用 "agentsend" 通道。
    email_delivery: str = "log"
    agentsend_api_key: str = ""
    agentsend_inbox_name: str = "teachai-support"
    agentsend_inbox_id: str = ""
    agentsend_base_url: str = "https://api.agentsend.io"
    agentsend_timeout_seconds: float = 20.0
    # 注册短信验证。非开发环境下使用 "spug" 通道。
    sms_delivery: str = "log"
    spug_url: str = ""
    spug_timeout_seconds: float = 10.0
    verification_code_ttl_seconds: int = 600
    verification_resend_seconds: int = 60
    verification_max_attempts: int = 5
    sms_ip_limit_per_minute: int = 3
    sms_ip_limit_per_hour: int = 10
    sms_target_limit_per_hour: int = 5
    # 邮箱发码的 IP 额度比短信宽松：学校或公司 NAT 下常有多人同时注册；
    # 同一收件地址的小时上限与短信一致，避免把验证码接口当成邮件轰炸工具。
    email_ip_limit_per_minute: int = 10
    email_ip_limit_per_hour: int = 60
    email_target_limit_per_hour: int = 5

    @property
    def docs_enabled(self) -> bool:
        """Serve Swagger UI and the OpenAPI schema?

        Off in production unless ``API_DOCS_ENABLED`` opts in explicitly (pair that
        with an Nginx allow list); on everywhere else unless it opts out.
        """
        if self.api_docs_enabled is not None:
            return self.api_docs_enabled
        return self.app_env != "production"

    @model_validator(mode="after")
    def validate_security_config(self) -> "Settings":
        if self.app_env == "production" and self.jwt_secret == DEFAULT_JWT_SECRET:
            raise ValueError("JWT_SECRET must be changed in production")
        if len(self.jwt_secret) < 32:
            raise ValueError("JWT_SECRET must contain at least 32 characters")
        if self.email_delivery not in {"memory", "log", "agentsend"}:
            raise ValueError("EMAIL_DELIVERY must be memory, log or agentsend")
        if self.app_env == "production" and self.email_delivery != "agentsend":
            raise ValueError("EMAIL_DELIVERY must be agentsend in production")
        if self.email_delivery == "agentsend" and not self.agentsend_api_key:
            raise ValueError("AGENTSEND_API_KEY is required for agentsend delivery")
        if not self.agentsend_base_url.startswith(("http://", "https://")):
            raise ValueError("AGENTSEND_BASE_URL must be an HTTP(S) URL")
        if (
            self.app_env == "production"
            and not self.agentsend_base_url.startswith("https://")
        ):
            raise ValueError("AGENTSEND_BASE_URL must use HTTPS in production")
        if not 1 <= self.agentsend_timeout_seconds <= 120:
            raise ValueError("AGENTSEND_TIMEOUT_SECONDS must be between 1 and 120")
        if self.sms_delivery not in {"memory", "log", "spug"}:
            raise ValueError("SMS_DELIVERY must be memory, log or spug")
        if self.app_env == "production" and self.sms_delivery != "spug":
            raise ValueError("SMS_DELIVERY must be spug in production")
        if self.sms_delivery == "spug":
            if not self.spug_url.startswith(("http://", "https://")):
                raise ValueError("SPUG_URL must be an HTTP(S) URL")
            if (
                self.app_env == "production"
                and not self.spug_url.startswith("https://")
            ):
                raise ValueError("SPUG_URL must use HTTPS in production")
        if not 1 <= self.spug_timeout_seconds <= 120:
            raise ValueError("SPUG_TIMEOUT_SECONDS must be between 1 and 120")
        if not 60 <= self.verification_code_ttl_seconds <= 3600:
            raise ValueError("VERIFICATION_CODE_TTL_SECONDS must be between 60 and 3600")
        if not 10 <= self.verification_resend_seconds <= 600:
            raise ValueError("VERIFICATION_RESEND_SECONDS must be between 10 and 600")
        if not 3 <= self.verification_max_attempts <= 10:
            raise ValueError("VERIFICATION_MAX_ATTEMPTS must be between 3 and 10")
        if not 1 <= self.sms_ip_limit_per_minute <= 60:
            raise ValueError("SMS_IP_LIMIT_PER_MINUTE must be between 1 and 60")
        if not 1 <= self.sms_ip_limit_per_hour <= 500:
            raise ValueError("SMS_IP_LIMIT_PER_HOUR must be between 1 and 500")
        if not 1 <= self.sms_target_limit_per_hour <= 100:
            raise ValueError("SMS_TARGET_LIMIT_PER_HOUR must be between 1 and 100")
        if not 1 <= self.email_ip_limit_per_minute <= 60:
            raise ValueError("EMAIL_IP_LIMIT_PER_MINUTE must be between 1 and 60")
        if not 1 <= self.email_ip_limit_per_hour <= 500:
            raise ValueError("EMAIL_IP_LIMIT_PER_HOUR must be between 1 and 500")
        if not 1 <= self.email_target_limit_per_hour <= 100:
            raise ValueError("EMAIL_TARGET_LIMIT_PER_HOUR must be between 1 and 100")
        if not 0 <= self.metrics_snapshot_seconds <= 86400:
            raise ValueError("METRICS_SNAPSHOT_SECONDS must be between 0 and 86400")
        if self.access_token_minutes < 1 or self.access_token_minutes > 1440:
            raise ValueError("ACCESS_TOKEN_MINUTES must be between 1 and 1440")
        if self.refresh_token_days < 1 or self.refresh_token_days > 365:
            raise ValueError("REFRESH_TOKEN_DAYS must be between 1 and 365")
        if not self.asset_storage_root.is_absolute():
            raise ValueError("ASSET_STORAGE_ROOT must be an absolute path")
        if self.asset_max_bytes < 1 or self.asset_max_bytes > 1024 * 1024 * 1024:
            raise ValueError("ASSET_MAX_BYTES must be between 1 and 1073741824")
        if (
            self.asset_max_extracted_chars < 1000
            or self.asset_max_extracted_chars > 20_000_000
        ):
            raise ValueError(
                "ASSET_MAX_EXTRACTED_CHARS must be between 1000 and 20000000"
            )
        if self.asset_parse_timeout_seconds < 1 or self.asset_parse_timeout_seconds > 600:
            raise ValueError("ASSET_PARSE_TIMEOUT_SECONDS must be between 1 and 600")
        if self.ocr_enabled:
            parsed_ocr_url = urlsplit(self.ocr_base_url.strip())
            if parsed_ocr_url.scheme not in {"http", "https"} or not parsed_ocr_url.netloc:
                raise ValueError("OCR_BASE_URL must be an absolute HTTP(S) URL")
        if self.ocr_timeout_seconds < 1 or self.ocr_timeout_seconds > 600:
            raise ValueError("OCR_TIMEOUT_SECONDS must be between 1 and 600")
        if self.provider_test_timeout_seconds < 1 or self.provider_test_timeout_seconds > 120:
            raise ValueError("PROVIDER_TEST_TIMEOUT_SECONDS must be between 1 and 120")
        if (
            self.outline_material_char_limit < 1000
            or self.outline_material_char_limit > 200_000
        ):
            raise ValueError(
                "OUTLINE_MATERIAL_CHAR_LIMIT must be between 1000 and 200000"
            )
        if (
            self.outline_generation_timeout_seconds < 60
            or self.outline_generation_timeout_seconds > 1800
        ):
            raise ValueError(
                "OUTLINE_GENERATION_TIMEOUT_SECONDS must be between 60 and 1800"
            )
        if (
            self.classroom_material_char_limit < 1000
            or self.classroom_material_char_limit > 200_000
        ):
            raise ValueError(
                "CLASSROOM_MATERIAL_CHAR_LIMIT must be between 1000 and 200000"
            )
        if (
            self.classroom_generation_timeout_seconds < 60
            or self.classroom_generation_timeout_seconds > 1800
        ):
            raise ValueError(
                "CLASSROOM_GENERATION_TIMEOUT_SECONDS must be between 60 and 1800"
            )
        if not 200 <= self.chat_max_message_chars <= 8000:
            raise ValueError("CHAT_MAX_MESSAGE_CHARS must be between 200 and 8000")
        if not 2 <= self.chat_history_messages <= 40:
            raise ValueError("CHAT_HISTORY_MESSAGES must be between 2 and 40")
        if not 1000 <= self.chat_material_char_limit <= 40_000:
            raise ValueError("CHAT_MATERIAL_CHAR_LIMIT must be between 1000 and 40000")
        if not 10 <= self.chat_generation_timeout_seconds <= 600:
            raise ValueError("CHAT_GENERATION_TIMEOUT_SECONDS must be between 10 and 600")
        if not 256 <= self.chat_max_tokens <= 8192:
            raise ValueError("CHAT_MAX_TOKENS must be between 256 and 8192")
        if not 1 <= self.chat_daily_message_limit <= 10_000:
            raise ValueError("CHAT_DAILY_MESSAGE_LIMIT must be between 1 and 10000")
        if not self.tts_provider_id.strip():
            raise ValueError("TTS_PROVIDER_ID must not be empty")
        if (
            self.tts_generation_timeout_seconds < 10
            or self.tts_generation_timeout_seconds > 600
        ):
            raise ValueError(
                "TTS_GENERATION_TIMEOUT_SECONDS must be between 10 and 600"
            )
        if self.tts_max_text_chars < 100 or self.tts_max_text_chars > 20_000:
            raise ValueError("TTS_MAX_TEXT_CHARS must be between 100 and 20000")
        if (
            self.tts_max_audio_bytes < 1024 * 1024
            or self.tts_max_audio_bytes > 200 * 1024 * 1024
        ):
            raise ValueError(
                "TTS_MAX_AUDIO_BYTES must be between 1048576 and 209715200"
            )
        if self.export_max_bytes < 1024 * 1024 or self.export_max_bytes > 512 * 1024 * 1024:
            raise ValueError(
                "EXPORT_MAX_BYTES must be between 1048576 and 536870912"
            )
        if self.image_provider_id not in IMAGE_PROVIDER_IDS:
            raise ValueError(
                "IMAGE_PROVIDER_ID must be qwen, pollinations, huggingface or cloudflare"
            )
        for candidate in self.image_fallback_chain.split(","):
            normalized = candidate.strip().lower()
            if normalized and normalized not in IMAGE_PROVIDER_IDS:
                raise ValueError(
                    "IMAGE_FALLBACK_CHAIN must contain qwen, pollinations, "
                    "huggingface or cloudflare entries"
                )
        if not 0 <= self.image_pollinations_min_interval_seconds <= 300:
            raise ValueError(
                "IMAGE_POLLINATIONS_MIN_INTERVAL_SECONDS must be between 0 and 300"
            )
        if not 1 <= self.image_concurrency <= 6:
            raise ValueError("IMAGE_CONCURRENCY must be between 1 and 6")
        if self.image_max_pixels < 1_000_000:
            raise ValueError("IMAGE_MAX_PIXELS must be at least 1000000")
        if not 0 <= self.image_quality_min_score <= 100:
            raise ValueError("IMAGE_QUALITY_MIN_SCORE must be between 0 and 100")
        if not 0 <= self.image_quality_retry <= 3:
            raise ValueError("IMAGE_QUALITY_RETRY must be between 0 and 3")
        if not 5 <= self.image_quality_vlm_timeout_seconds <= 180:
            raise ValueError(
                "IMAGE_QUALITY_VLM_TIMEOUT_SECONDS must be between 5 and 180"
            )
        if self.image_quality_vlm_enabled:
            if self.image_quality_vlm_provider_id.strip().lower() != "qwen":
                raise ValueError("IMAGE_QUALITY_VLM_PROVIDER_ID must be qwen")
            if not self.image_quality_vlm_model.strip():
                raise ValueError("IMAGE_QUALITY_VLM_MODEL must not be empty")
        if not 1 <= self.generation_worker_concurrency <= 8:
            raise ValueError("GENERATION_WORKER_CONCURRENCY must be between 1 and 8")
        if not 0.1 <= self.generation_queue_poll_seconds <= 30:
            raise ValueError("GENERATION_QUEUE_POLL_SECONDS must be between 0.1 and 30")
        if not 60 <= self.generation_job_stale_seconds <= 86400:
            raise ValueError("GENERATION_JOB_STALE_SECONDS must be between 60 and 86400")
        if not 0 <= self.generation_job_startup_grace_seconds <= 86400:
            raise ValueError(
                "GENERATION_JOB_STARTUP_GRACE_SECONDS must be between 0 and 86400"
            )
        if not 1 <= self.generation_job_max_attempts <= 5:
            raise ValueError("GENERATION_JOB_MAX_ATTEMPTS must be between 1 and 5")
        return self

    @property
    def provider_allow_insecure_http_set(self) -> Set[str]:
        return {
            entry.strip().lower()
            for entry in self.provider_allow_insecure_http.split(",")
            if entry.strip()
        }

    @property
    def cors_origin_list(self) -> List[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()


settings = get_settings()
