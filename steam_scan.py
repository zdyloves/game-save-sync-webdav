"""
Steam 云存档扫描模块 — 自动发现 Steam 游戏的存档目录
通过注册表定位 Steam，解析 appmanifest 获取游戏名，扫描 userdata 获取存档路径
"""

import os
import re
import winreg
from pathlib import Path
from datetime import datetime


def find_steam_path():
    """从注册表查找 Steam 安装路径"""
    locations = [
        (winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\Valve\Steam"),
        (winreg.HKEY_LOCAL_MACHINE, r"Software\WOW6432Node\Valve\Steam"),
    ]
    for root, subkey in locations:
        try:
            with winreg.OpenKey(root, subkey) as key:
                path, _ = winreg.QueryValueEx(key, "SteamPath")
                if path and os.path.isdir(path):
                    return path
        except (OSError, FileNotFoundError):
            continue
    return None


def find_steam_user_ids(steam_path):
    """扫描 userdata 目录获取所有 Steam 用户 ID"""
    userdata = Path(steam_path) / "userdata"
    if not userdata.is_dir():
        return []
    ids = []
    for entry in userdata.iterdir():
        if entry.is_dir() and entry.name.isdigit():
            ids.append(entry.name)
    return ids


def parse_acf(filepath):
    """解析 appmanifest_xxx.acf 文件，提取游戏名"""
    if not os.path.isfile(filepath):
        return None
    try:
        with open(filepath, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
    except OSError:
        return None

    match = re.search(r'"name"\s+"([^"]+)"', content)
    if match:
        name = match.group(1)
        name = re.sub(r'[™®©]', '', name)
        return name.strip()
    return None


def _list_steam_libraries(steam_path):
    """从 libraryfolders.vdf 解析所有 Steam 库文件夹"""
    libs = [steam_path]
    vdf = Path(steam_path) / "steamapps" / "libraryfolders.vdf"
    if not vdf.is_file():
        return libs
    try:
        with open(vdf, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
    except OSError:
        return libs
    for m in re.finditer(r'"path"\s+"([^"]+)"', content):
        p = m.group(1).replace("\\\\", "\\")
        if os.path.isdir(p):
            libs.append(p)
    return libs


def scan_steam_saves(steam_path=None):
    """
    扫描 Steam 存档目录。
    返回列表: [{"name": 游戏名, "appid": 12345, "path": 存档绝对路径, "files": 文件数, "size_kb": 大小}, ...]
    """
    if not steam_path:
        steam_path = find_steam_path()
    if not steam_path:
        return None, "未找到 Steam 安装路径"

    user_ids = find_steam_user_ids(steam_path)
    if not user_ids:
        return None, f"未找到 Steam 用户数据 (userdata 为空)"

    libraries = _list_steam_libraries(steam_path)
    app_names = {}
    for lib in libraries:
        manifests = Path(lib) / "steamapps"
        if not manifests.is_dir():
            continue
        for f in manifests.glob("appmanifest_*.acf"):
            m = re.search(r'appmanifest_(\d+)\.acf', f.name)
            if m:
                aid = m.group(1)
                if aid not in app_names:
                    name = parse_acf(str(f))
                    if name:
                        app_names[aid] = name

    results = []
    seen = set()

    for uid in user_ids:
        remote_base = Path(steam_path) / "userdata" / uid
        for entry in remote_base.iterdir():
            if not entry.is_dir() or not entry.name.isdigit():
                continue
            appid = entry.name
            remote_dir = entry / "remote"
            if not remote_dir.is_dir():
                continue

            key = (uid, appid)
            if key in seen:
                continue
            seen.add(key)

            files = list(remote_dir.glob("*"))
            file_count = sum(1 for f in files if f.is_file())
            if file_count == 0:
                continue

            total_size = sum(
                f.stat().st_size for f in files if f.is_file()
            )
            name = app_names.get(appid, f"AppID_{appid}")

            results.append({
                "name": name,
                "appid": appid,
                "path": str(remote_dir),
                "files": file_count,
                "size_kb": round(total_size / 1024, 1),
                "steam_user_id": uid,
            })

    results.sort(key=lambda x: x["name"].lower())
    return results, None


def resolve_steam_save_path(appid):
    """
    在当前电脑上查找指定 Steam AppID 的存档路径。
    返回绝对路径字符串，找不到返回 None。
    """
    steam_path = find_steam_path()
    if not steam_path:
        return None
    user_ids = find_steam_user_ids(steam_path)
    if not user_ids:
        return None
    for uid in user_ids:
        path = os.path.join(steam_path, "userdata", uid, str(appid), "remote")
        if os.path.isdir(path):
            return path
    return None
