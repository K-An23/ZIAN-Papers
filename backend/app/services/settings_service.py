"""管理运行时 API 配置档案及论文总结提示词。"""
import asyncio
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from app.config import (
    LLMConfig,
    get_runtime_paper_summary_prompt,
    remove_runtime_paper_summary_prompt,
    settings,
    update_runtime_settings,
)
from app.models.settings import (
    APIProfileCreate,
    APIProfilePayload,
    APIProfileTestRequest,
    APIProfileUpdate,
    APIProfileView,
    DailyBriefingModelSettings,
    DailyBriefingModelUpdate,
    UserPreferences,
    UserPreferencesUpdate,
)
from app.services.llm_providers.factory import create_llm_client, get_available_providers


class SettingsService:
    """系统配置业务服务。"""

    _PROMPT_PATH = settings.base_dir / "prompts" / "paper_summary_prompt.txt"

    @staticmethod
    def _mask_api_key(api_key: Optional[str]) -> Optional[str]:
        if not api_key:
            return None
        if len(api_key) <= 8:
            return "*" * len(api_key)
        return f"{api_key[:3]}{'*' * (len(api_key) - 7)}{api_key[-4:]}"

    @staticmethod
    def _serialize_profile(profile: Dict[str, Any]) -> APIProfileView:
        return APIProfileView(
            id=profile["id"],
            name=profile["name"],
            provider=profile["provider"],
            base_url=profile.get("base_url"),
            api_key_masked=SettingsService._mask_api_key(profile.get("api_key")),
            has_api_key=bool(profile.get("api_key")),
            models=profile.get("models", []),
            custom_headers=profile.get("custom_headers"),
            custom_request_template=profile.get("custom_request_template"),
            custom_response_path=profile.get("custom_response_path"),
            custom_endpoint=profile.get("custom_endpoint"),
        )

    @staticmethod
    def _profile_store() -> List[Dict[str, Any]]:
        """取得运行时档案列表；旧单 LLM 配置会作为默认档案迁移。"""
        from app import config

        with config._RUNTIME_SETTINGS_LOCK:
            profiles = config._runtime_settings.get("api_profiles")
            if isinstance(profiles, list):
                return [item.copy() for item in profiles if isinstance(item, dict)]

        default_config = settings.llm
        legacy_profile = {
            "id": "default",
            "name": "默认 API 配置",
            "provider": default_config.provider,
            "base_url": default_config.base_url,
            "api_key": default_config.api_key,
            "models": [default_config.model_name] if default_config.model_name else [],
            "custom_headers": default_config.custom_headers,
            "custom_request_template": default_config.custom_request_template,
            "custom_response_path": default_config.custom_response_path,
            "custom_endpoint": default_config.custom_endpoint,
        }
        update_runtime_settings({"api_profiles": [legacy_profile]})
        return [legacy_profile]

    @staticmethod
    def _save_profiles(profiles: List[Dict[str, Any]]) -> None:
        update_runtime_settings({"api_profiles": profiles})

    def list_providers(self) -> List[Dict[str, str]]:
        """返回自动发现的 Provider，供系统配置页面选择。"""
        return get_available_providers()

    def list_api_profiles(self) -> List[APIProfileView]:
        return [self._serialize_profile(profile) for profile in self._profile_store()]

    def get_api_profile(self, profile_id: str) -> Dict[str, Any]:
        for profile in self._profile_store():
            if profile.get("id") == profile_id:
                return profile
        raise ValueError("API 配置档案不存在")

    def create_api_profile(self, request: APIProfileCreate) -> APIProfileView:
        self._validate_provider(request.provider)
        profiles = self._profile_store()
        profile = {"id": uuid.uuid4().hex, **request.model_dump()}
        profiles.append(profile)
        self._save_profiles(profiles)
        return self._serialize_profile(profile)

    def update_api_profile(
        self, profile_id: str, request: APIProfileUpdate
    ) -> APIProfileView:
        self._validate_provider(request.provider)
        profiles = self._profile_store()
        for index, profile in enumerate(profiles):
            if profile.get("id") != profile_id:
                continue
            values = request.model_dump()
            if not values.get("api_key"):
                values["api_key"] = profile.get("api_key")
            updated = {"id": profile_id, **values}
            profiles[index] = updated
            self._save_profiles(profiles)
            return self._serialize_profile(updated)
        raise ValueError("API 配置档案不存在")

    def delete_api_profile(self, profile_id: str) -> None:
        if profile_id == "default":
            raise ValueError("默认 API 配置不能删除，请先新增另一条配置后再调整")
        profiles = self._profile_store()
        filtered = [item for item in profiles if item.get("id") != profile_id]
        if len(filtered) == len(profiles):
            raise ValueError("API 配置档案不存在")
        self._save_profiles(filtered)

    async def test_api_profile(self, request: APIProfileTestRequest) -> Dict[str, str]:
        """测试当前表单的连接；编辑已有档案且密钥留空时复用其已保存密钥。"""
        self._validate_provider(request.provider)
        values = request.model_dump(exclude={"profile_id"})
        if not values.get("api_key") and request.profile_id:
            saved_profile = self.get_api_profile(request.profile_id)
            values["api_key"] = saved_profile.get("api_key")
        config = LLMConfig.model_validate({
            **values,
            "model_name": values["models"][0] if values["models"] else None,
        })
        client = create_llm_client(config.provider, config=config)
        response = await asyncio.to_thread(
            client.chat,
            [{"role": "user", "content": "Reply with exactly: OK"}],
            temperature=0.0,
            max_tokens=32,
        )
        return {"message": response[:200]}

    def build_llm_config(
        self, profile_id: Optional[str], model_name: Optional[str]
    ) -> LLMConfig:
        """从选定档案构造仅用于本次总结的客户端配置。"""
        profile = self.get_api_profile(profile_id or "default")
        selected_model = model_name or (
            profile.get("models", [None])[0] if profile.get("models") else None
        )
        return LLMConfig.model_validate({
            "provider": profile["provider"],
            "api_key": profile.get("api_key"),
            "base_url": profile.get("base_url"),
            "model_name": selected_model,
            "custom_headers": profile.get("custom_headers"),
            "custom_request_template": profile.get("custom_request_template"),
            "custom_response_path": profile.get("custom_response_path"),
            "custom_endpoint": profile.get("custom_endpoint"),
        })

    def get_daily_briefing_model(self) -> DailyBriefingModelSettings:
        """读取 AI 每日情报总结所使用的模型配置；未配置时返回默认值。"""
        from app import config

        with config._RUNTIME_SETTINGS_LOCK:
            saved = config._runtime_settings.get("daily_briefing_model")
        if isinstance(saved, dict):
            return DailyBriefingModelSettings.model_validate(saved)
        return DailyBriefingModelSettings()

    def save_daily_briefing_model(
        self, request: DailyBriefingModelUpdate
    ) -> DailyBriefingModelSettings:
        """保存 AI 每日情报总结的模型配置；校验所选档案确实存在。"""
        if request.api_profile_id:
            self.get_api_profile(request.api_profile_id)
        settings_model = DailyBriefingModelSettings.model_validate(request.model_dump())
        update_runtime_settings({"daily_briefing_model": settings_model.model_dump()})
        return settings_model

    def build_daily_briefing_llm_config(self) -> LLMConfig:
        """构造 AI 每日情报总结专用的 LLM 客户端配置。"""
        briefing_model = self.get_daily_briefing_model()
        return self.build_llm_config(
            briefing_model.api_profile_id, briefing_model.model_name
        )

    def get_paper_summary_prompt(self) -> Dict[str, Any]:
        runtime_prompt = get_runtime_paper_summary_prompt()
        default_prompt = self._read_default_prompt()
        return {"content": runtime_prompt or default_prompt, "is_custom": bool(runtime_prompt)}

    def save_paper_summary_prompt(self, content: str) -> Dict[str, Any]:
        update_runtime_settings({"paper_summary_prompt": content.strip()})
        return self.get_paper_summary_prompt()

    def reset_paper_summary_prompt(self) -> Dict[str, Any]:
        remove_runtime_paper_summary_prompt()
        return self.get_paper_summary_prompt()

    def get_user_preferences(self) -> UserPreferences:
        """读取用户通知设置；未保存过时返回默认值。"""
        from app import config

        with config._RUNTIME_SETTINGS_LOCK:
            saved = config._runtime_settings.get("user_preferences")
        if isinstance(saved, dict):
            return UserPreferences.model_validate(saved)
        return UserPreferences()

    def save_user_preferences(self, request: UserPreferencesUpdate) -> UserPreferences:
        """保存用户通知设置到服务端运行时配置，跨设备/跨会话均可读取。"""
        preferences = UserPreferences.model_validate(request.model_dump())
        update_runtime_settings({"user_preferences": preferences.model_dump()})
        return preferences

    def _validate_provider(self, provider: str) -> None:
        available = {item["id"] for item in self.list_providers()}
        if provider not in available:
            raise ValueError(f"未知 Provider: {provider}")

    def _read_default_prompt(self) -> str:
        if not self._PROMPT_PATH.exists():
            raise FileNotFoundError(f"默认提示词模板不存在: {self._PROMPT_PATH}")
        return Path(self._PROMPT_PATH).read_text(encoding="utf-8")


_settings_service = SettingsService()


def get_settings_service() -> SettingsService:
    """获取系统配置服务单例。"""
    return _settings_service
