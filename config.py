"""
配置管理模块 - 负责配置文件的读写和管理
配置文件与程序位于同一目录，便于多台电脑间共享
"""

import json
import os
import sys
from pathlib import Path


DEFAULT_CONFIG = {
    "webdav": {
        "url": "",
        "username": "",
        "password": "",
        "remote_path": "/game_saves",
        "verify_ssl": True
    },
    "games": [],
    "theme": "system",
    "window": {
        "width": 1100,
        "height": 700
    }
}


def get_config_path():
    """获取配置文件路径（与可执行文件/脚本同目录）"""
    if getattr(sys, 'frozen', False):
        base_dir = Path(sys.executable).parent
    else:
        base_dir = Path(__file__).resolve().parent
    return base_dir / "config.json"


class ConfigManager:
    def __init__(self, config_path=None):
        self.config_path = Path(config_path) if config_path else get_config_path()
        self.data = self._load()

    def _load(self):
        """加载配置文件，如果不存在或损坏则使用默认值"""
        if self.config_path.exists():
            try:
                with open(self.config_path, 'r', encoding='utf-8') as f:
                    data = json.load(f)
                merged = DEFAULT_CONFIG.copy()
                self._deep_merge(merged, data)
                return merged
            except (json.JSONDecodeError, IOError):
                pass
        return DEFAULT_CONFIG.copy()

    def _deep_merge(self, base, override):
        """深度合并两个字典"""
        for key, value in override.items():
            if key in base and isinstance(base[key], dict) and isinstance(value, dict):
                self._deep_merge(base[key], value)
            else:
                base[key] = value

    def save(self):
        """保存配置到文件"""
        try:
            with open(self.config_path, 'w', encoding='utf-8') as f:
                json.dump(self.data, f, indent=2, ensure_ascii=False)
            return True
        except IOError:
            return False

    def get_webdav(self):
        return self.data.get("webdav", {}).copy()

    def set_webdav(self, **kwargs):
        self.data["webdav"].update(kwargs)
        self.save()

    def get_games(self):
        return list(self.data.get("games", []))

    def add_game(self, name, local_path, game_type="manual", steam_appid=None):
        entry = {
            "name": name,
            "local_path": local_path,
            "game_type": game_type,
            "last_sync_upload": None,
            "last_sync_download": None
        }
        if steam_appid:
            entry["steam_appid"] = steam_appid
        self.data["games"].append(entry)
        self.save()

    def remove_game(self, index):
        if 0 <= index < len(self.data["games"]):
            self.data["games"].pop(index)
            self.save()
            return True
        return False

    def update_game(self, index, **kwargs):
        if 0 <= index < len(self.data["games"]):
            self.data["games"][index].update(kwargs)
            self.save()
            return True
        return False

    def resolve_game_path(self, game_entry):
        """解析游戏的实际本地路径（Steam游戏动态计算）"""
        if game_entry.get("game_type") == "steam" and game_entry.get("steam_appid"):
            from steam_scan import resolve_steam_save_path
            resolved = resolve_steam_save_path(game_entry["steam_appid"])
            if resolved:
                return resolved
        return game_entry.get("local_path", "")

    def get_theme(self):
        return self.data.get("theme", "system")

    def set_theme(self, theme):
        self.data["theme"] = theme
        self.save()

    def get_window_size(self):
        w = self.data.get("window", {})
        return w.get("width", 1100), w.get("height", 700)

    def set_window_size(self, width, height):
        if "window" not in self.data:
            self.data["window"] = {}
        self.data["window"]["width"] = width
        self.data["window"]["height"] = height
