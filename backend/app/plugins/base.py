from abc import ABC, abstractmethod
from typing import Any, Dict, List, Optional


class NotificationPlugin(ABC):
    """Base interface for Stonks notification & two-way chat plugins (LINE, Telegram, Discord, Slack, etc.)."""

    plugin_id: str
    display_name: str
    description: str

    @abstractmethod
    def is_configured_and_enabled(self) -> bool:
        """Return True if this plugin is enabled and has required credentials configured."""

    @abstractmethod
    def get_plugin_manifest(self) -> Dict[str, Any]:
        """Return metadata and configuration field schema so the UI can render any plugin generically."""

    def validate_user_config(
        self, merged_settings: Dict[str, Any], incoming_payload: Dict[str, Any]
    ) -> Dict[str, str]:
        """Validate user-configurable settings owned by this plugin. Returns {field_key: error_message}."""
        return {}

    @abstractmethod
    async def send_daily_digest(self, session_data: Dict[str, Any]) -> Dict[str, Any]:
        """Push the daily portfolio & news briefing to the channel."""

    @abstractmethod
    async def send_event_alert(self, title: str, details: str) -> Dict[str, Any]:
        """Push a security or system event notification to the channel."""

    @abstractmethod
    async def send_test_message(self) -> Dict[str, Any]:
        """Send a test notification to verify credentials."""

    @abstractmethod
    def verify_and_parse_webhook(
        self, body_bytes: bytes, signature: str
    ) -> List[Dict[str, Any]]:
        """Verify webhook signature and return a list of standardized incoming events."""

    @abstractmethod
    async def send_chat_reply(
        self, reply_token: Optional[str], user_id: str, text: str
    ) -> bool:
        """Send the AI advisor's chat reply back to the user on this channel."""
