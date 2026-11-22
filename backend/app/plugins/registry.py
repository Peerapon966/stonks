from typing import Any, Dict, List, Optional

from app.plugins.base import NotificationPlugin
from app.plugins.line_plugin import line_plugin

PLUGINS: Dict[str, NotificationPlugin] = {
    line_plugin.plugin_id: line_plugin,
}


def get_all_plugins() -> List[NotificationPlugin]:
    return list(PLUGINS.values())


def get_plugin(plugin_id: str) -> Optional[NotificationPlugin]:
    return PLUGINS.get(plugin_id)


def get_all_plugin_manifests() -> List[Dict[str, Any]]:
    return [p.get_plugin_manifest() for p in PLUGINS.values()]
