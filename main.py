"""
游戏云存档管理器 - 主程序
基于 customtkinter 的现代化GUI
通过WebDAV协议实现游戏存档的云端同步
"""

import os
import sys
import threading
import traceback
import webbrowser
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox

import customtkinter as ctk

from config import ConfigManager
from webdav import WebDAVClient, WebDAVError
from sync import SyncManager, SyncResult
from steam_scan import find_steam_path, scan_steam_saves

ctk.set_appearance_mode("system")
ctk.set_default_color_theme("blue")

try:
    ctk.set_widget_scaling(1.0)
    ctk.set_window_scaling(1.0)
except Exception:
    pass

WINDOW_TITLE = "游戏云存档管理器 v2.0"
MIN_WIDTH, MIN_HEIGHT = 950, 600

STATUS_COLORS = {
    SyncResult.LOCAL_NEWER: "#E67E22",
    SyncResult.REMOTE_NEWER: "#3498DB",
    SyncResult.SAME: "#27AE60",
    SyncResult.LOCAL_ONLY: "#E74C3C",
    SyncResult.REMOTE_ONLY: "#9B59B6"
}

STATUS_ICONS = {
    SyncResult.LOCAL_NEWER: "↑",
    SyncResult.REMOTE_NEWER: "↓",
    SyncResult.SAME: "✔",
    SyncResult.LOCAL_ONLY: "▶",
    SyncResult.REMOTE_ONLY: "◀"
}


def safe_path_name(name):
    """替换游戏名中的非法路径字符"""
    for ch in "/\\?#%":
        name = name.replace(ch, "_")
    return name.strip()


class PlaceholderEntry(ctk.CTkEntry):
    """带占位文本的输入框"""
    def __init__(self, master, placeholder="", show=None, **kwargs):
        super().__init__(master, **kwargs)
        self._placeholder = placeholder
        self._show = show
        self._is_placeholder = False
        if placeholder:
            self.insert(0, placeholder)
            self._is_placeholder = True
            self.configure(text_color="gray60")
        self.bind("<FocusIn>", self._on_focus_in, add="+")
        self.bind("<FocusOut>", self._on_focus_out, add="+")

    def set_text(self, value):
        """安全设置文本（绕过占位状态）"""
        self._is_placeholder = False
        self.delete(0, "end")
        if self._show:
            self.configure(show=self._show)
        if value:
            self.insert(0, value)
        try:
            self.configure(text_color=("gray10", "#DCE4EE"))
        except Exception:
            pass

    def _on_focus_in(self, event):
        if self._is_placeholder:
            self.delete(0, "end")
            self._is_placeholder = False
            try:
                self.configure(text_color=("gray10", "#DCE4EE"))
            except Exception:
                pass
            if self._show:
                self.configure(show=self._show)
                self.configure(show=self._show)

    def _on_focus_out(self, event):
        if not self.get().strip() and self._placeholder:
            if self._show:
                self.configure(show="")
            self.insert(0, self._placeholder)
            self._is_placeholder = True
            self.configure(text_color="gray60")

    def get_value(self):
        if self._is_placeholder:
            return ""
        return self.get().strip()


class GameCloudSaveApp(ctk.CTk):
    """主应用程序"""

    def __init__(self):
        super().__init__()

        self.config = ConfigManager()
        self.client = WebDAVClient()
        self.sync_mgr = SyncManager(self.client)
        self._current_compare = None
        self._sync_running = False

        self._init_window()
        self._build_ui()
        self._load_config()

    def _init_window(self):
        w, h = self.config.get_window_size()
        self.title(WINDOW_TITLE)
        self.geometry(f"{w}x{h}")
        self.minsize(MIN_WIDTH, MIN_HEIGHT)
        self.protocol("WM_DELETE_WINDOW", self._on_close)

        self.grid_columnconfigure(0, weight=1)
        self.grid_rowconfigure(0, weight=0)
        self.grid_rowconfigure(1, weight=1)
        self.grid_rowconfigure(2, weight=0)

    def _build_ui(self):
        self._build_top_bar()
        self._build_content()
        self._build_status_bar()
        self._apply_theme()

    # ─── 顶部 WebDAV 设置栏 ──────────────────────────────────
    def _build_top_bar(self):
        self.top_frame = ctk.CTkFrame(self, corner_radius=8)
        self.top_frame.grid(row=0, column=0, sticky="ew", padx=10, pady=(10, 0))
        self.top_frame.grid_columnconfigure(0, weight=1)

        header = ctk.CTkFrame(self.top_frame, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=10, pady=(8, 0))
        ctk.CTkLabel(
            header, text="☁ WebDAV 云存档设置",
            font=ctk.CTkFont(size=14, weight="bold")
        ).pack(side="left")
        self.btn_toggle_settings = ctk.CTkButton(
            header, text="▲ 收起", width=70, height=26,
            command=self._toggle_settings
        )
        self.btn_toggle_settings.pack(side="right")

        self.settings_panel = ctk.CTkFrame(self.top_frame, fg_color="transparent")
        self.settings_panel.grid(row=1, column=0, sticky="ew", padx=10, pady=(2, 8))
        self.settings_panel.grid_columnconfigure((0, 1, 2, 3), weight=1)

        labels = ["服务器地址", "用户名", "密码", "远程存档路径"]
        self.wd_entries = {}
        for i, label in enumerate(labels):
            col_frame = ctk.CTkFrame(self.settings_panel, fg_color="transparent")
            col_frame.grid(row=0, column=i, sticky="ew", padx=3)
            ctk.CTkLabel(col_frame, text=label, font=ctk.CTkFont(size=11)).pack(anchor="w")
            show = "*" if label == "密码" else None
            placeholder = {
                "服务器地址": "https://dav.example.com/",
                "用户名": "your_username",
                "密码": "",
                "远程存档路径": "/game_saves"
            }[label]
            entry = PlaceholderEntry(col_frame, placeholder=placeholder, show=show, height=32)
            entry.pack(fill="x", pady=(2, 0))
            self.wd_entries[label] = entry

        btn_row = ctk.CTkFrame(self.settings_panel, fg_color="transparent")
        btn_row.grid(row=1, column=0, columnspan=4, sticky="ew", pady=(8, 0))
        self.btn_test = ctk.CTkButton(
            btn_row, text="✔ 测试连接", width=110, height=30,
            command=self._test_connection
        )
        self.btn_test.pack(side="left", padx=(0, 8))
        self.btn_save_wd = ctk.CTkButton(
            btn_row, text="💾 保存设置", width=110, height=30,
            command=self._save_webdav
        )
        self.btn_save_wd.pack(side="left")
        self.lbl_conn_status = ctk.CTkLabel(
            btn_row, text="", font=ctk.CTkFont(size=11),
            text_color="gray60"
        )
        self.lbl_conn_status.pack(side="left", padx=15)

    def _toggle_settings(self):
        if self.settings_panel.winfo_viewable():
            self.settings_panel.grid_remove()
            self.btn_toggle_settings.configure(text="▼ 展开")
        else:
            self.settings_panel.grid()
            self.btn_toggle_settings.configure(text="▲ 收起")

    # ─── 主内容区 ────────────────────────────────────────────
    def _build_content(self):
        self.content_frame = ctk.CTkFrame(self, fg_color="transparent")
        self.content_frame.grid(row=1, column=0, sticky="nsew", padx=10, pady=10)
        self.content_frame.grid_columnconfigure(0, weight=0)
        self.content_frame.grid_columnconfigure(1, weight=1)
        self.content_frame.grid_rowconfigure(0, weight=1)

        self._build_game_panel()
        self._build_detail_panel()

    # ─── 左侧游戏列表面板 ────────────────────────────────────
    def _build_game_panel(self):
        self.game_panel = ctk.CTkFrame(self.content_frame, corner_radius=8, width=240)
        self.game_panel.grid(row=0, column=0, sticky="ns", padx=(0, 5))
        self.game_panel.grid_propagate(False)

        header = ctk.CTkFrame(self.game_panel, fg_color="transparent")
        header.pack(fill="x", padx=10, pady=(10, 5))
        self.cb_game_select_all = ctk.CTkCheckBox(
            header, text="🎮 游戏列表",
            font=ctk.CTkFont(size=14, weight="bold"),
            command=self._toggle_select_all_games
        )
        self.cb_game_select_all.pack(side="left")
        self.lbl_game_count = ctk.CTkLabel(
            header, text="共 0 个",
            font=ctk.CTkFont(size=11)
        )
        self.lbl_game_count.pack(side="right")

        self.game_list_frame = ctk.CTkScrollableFrame(
            self.game_panel, corner_radius=6, fg_color="transparent"
        )
        self.game_list_frame.pack(fill="both", expand=True, padx=6, pady=(0, 6))

        btn_row = ctk.CTkFrame(self.game_panel, fg_color="transparent")
        btn_row.pack(fill="x", padx=10, pady=(0, 10))
        self.btn_add_game = ctk.CTkButton(
            btn_row, text="+ 添加游戏", height=30,
            command=self._add_game
        )
        self.btn_add_game.pack(side="left", fill="x", expand=True, padx=(0, 3))
        self.btn_steam_scan = ctk.CTkButton(
            btn_row, text="🔍 扫描Steam", height=30,
            fg_color="#1A6B3C", hover_color="#14522D",
            command=self._steam_scan_dialog
        )
        self.btn_steam_scan.pack(side="left", padx=(0, 3))
        self.btn_del_game = ctk.CTkButton(
            btn_row, text="- 删除", height=30,
            fg_color="#C0392B", hover_color="#E74C3C",
            command=self._remove_game
        )
        self.btn_del_game.pack(side="right", padx=(3, 0))
        self.btn_edit_game = ctk.CTkButton(
            btn_row, text="✎", width=40, height=30,
            command=self._edit_game
        )
        self.btn_edit_game.pack(side="right", padx=3)

        self._selected_game_idx = -1
        self._game_widgets = []
        self._game_checks = []

    # ─── 右侧详情面板 ────────────────────────────────────────
    def _build_detail_panel(self):
        self.detail_panel = ctk.CTkFrame(self.content_frame, corner_radius=8)
        self.detail_panel.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        self.detail_panel.grid_columnconfigure(0, weight=1)
        self.detail_panel.grid_rowconfigure(0, weight=0)
        self.detail_panel.grid_rowconfigure(1, weight=1)
        self.detail_panel.grid_rowconfigure(2, weight=0)

        # 游戏信息行
        self.game_info_frame = ctk.CTkFrame(self.detail_panel, fg_color="transparent")
        self.game_info_frame.grid(row=0, column=0, sticky="ew", padx=14, pady=(12, 4))
        self.lbl_game_name = ctk.CTkLabel(
            self.game_info_frame, text="请先选择游戏",
            font=ctk.CTkFont(size=16, weight="bold")
        )
        self.lbl_game_name.pack(side="left")
        self.lbl_game_path = ctk.CTkLabel(
            self.game_info_frame, text="",
            font=ctk.CTkFont(size=11), text_color="gray60"
        )
        self.lbl_game_path.pack(side="left", padx=15)

        self.btn_refresh = ctk.CTkButton(
            self.game_info_frame, text="↻ 刷新比对", width=100, height=28,
            command=self._compare_current
        )
        self.btn_refresh.pack(side="right")

        # 比对结果区域
        result_header = ctk.CTkFrame(self.detail_panel, fg_color="transparent")
        result_header.grid(row=0, column=0, sticky="ew", padx=14, pady=(38, 0))
        ctk.CTkLabel(
            result_header, text="文件比对结果",
            font=ctk.CTkFont(size=13, weight="bold")
        ).pack(side="left")
        self.lbl_compare_summary = ctk.CTkLabel(
            result_header, text="", font=ctk.CTkFont(size=11)
        )
        self.lbl_compare_summary.pack(side="left", padx=12)

        # 表头
        col_frame = ctk.CTkFrame(self.detail_panel, fg_color=("gray90", "gray20"),
                                 corner_radius=6)
        col_frame.grid(row=0, column=0, sticky="ew", padx=14, pady=(60, 0))
        col_frame.grid_columnconfigure(0, weight=0, minsize=30)
        col_frame.grid_columnconfigure(1, weight=3)
        col_frame.grid_columnconfigure(2, weight=2)
        col_frame.grid_columnconfigure(3, weight=2)
        col_frame.grid_columnconfigure(4, weight=2)

        self.cb_select_all = ctk.CTkCheckBox(
            col_frame, text="", width=20, command=self._toggle_select_all
        )
        self.cb_select_all.grid(row=0, column=0, sticky="w", padx=6, pady=4)

        for i, (text, col) in enumerate([("文件名", 1), ("状态", 2),
                                          ("本地时间", 3), ("云端时间", 4)]):
            ctk.CTkLabel(
                col_frame, text=text,
                font=ctk.CTkFont(size=10, weight="bold"),
                text_color="gray60"
            ).grid(row=0, column=col, sticky="w", padx=8, pady=4)

        self.result_scroll = ctk.CTkScrollableFrame(
            self.detail_panel, corner_radius=6
        )
        self.result_scroll.grid(row=1, column=0, sticky="nsew", padx=14, pady=(2, 6))
        self.result_scroll.grid_columnconfigure(0, weight=1)

        self._result_rows = []
        self._result_checks = []

        # 占位提示
        self.lbl_placeholder = ctk.CTkLabel(
            self.result_scroll,
            text="\n\n👆 请先选择左侧游戏，然后点击\"刷新比对\"\n\n",
            font=ctk.CTkFont(size=13), text_color="gray50"
        )
        self.lbl_placeholder.pack(pady=30)

        # 操作按钮栏
        self.action_frame = ctk.CTkFrame(self.detail_panel, fg_color="transparent")
        self.action_frame.grid(row=2, column=0, sticky="ew", padx=14, pady=(4, 12))
        self.action_frame.grid_columnconfigure((0, 1, 2, 3), weight=1)

        self.btn_upload = ctk.CTkButton(
            self.action_frame, text="☁ 同步到云端 (上传)", height=36,
            fg_color="#E67E22", hover_color="#D35400",
            command=lambda: self._start_sync("upload")
        )
        self.btn_upload.grid(row=0, column=0, padx=3, sticky="ew")

        self.btn_download = ctk.CTkButton(
            self.action_frame, text="💾 同步到本地 (下载)", height=36,
            fg_color="#2980B9", hover_color="#2471A3",
            command=lambda: self._start_sync("download")
        )
        self.btn_download.grid(row=0, column=1, padx=3, sticky="ew")

        self.btn_smart = ctk.CTkButton(
            self.action_frame, text="⚡ 智能同步", height=36,
            fg_color="#27AE60", hover_color="#1E8449",
            command=lambda: self._start_sync("smart")
        )
        self.btn_smart.grid(row=0, column=2, padx=3, sticky="ew")

        self.btn_batch = ctk.CTkButton(
            self.action_frame, text="📦 批量同步全部游戏", height=36,
            command=self._batch_sync
        )
        self.btn_batch.grid(row=0, column=3, padx=3, sticky="ew")

        self._update_action_buttons(False)

    # ─── 状态栏 ──────────────────────────────────────────────
    def _build_status_bar(self):
        self.status_frame = ctk.CTkFrame(self, corner_radius=6, height=32)
        self.status_frame.grid(row=2, column=0, sticky="ew", padx=10, pady=(0, 8))
        self.status_frame.grid_columnconfigure(0, weight=1)

        self.lbl_status = ctk.CTkLabel(
            self.status_frame, text="就绪",
            font=ctk.CTkFont(size=11), anchor="w"
        )
        self.lbl_status.grid(row=0, column=0, sticky="w", padx=10, pady=3)

        self.progress_bar = ctk.CTkProgressBar(self.status_frame, width=200)
        self.progress_bar.set(0)

        self.lbl_progress = ctk.CTkLabel(
            self.status_frame, text="",
            font=ctk.CTkFont(size=10)
        )

        theme_options = ["跟随系统", "浅色", "深色"]
        self.theme_menu = ctk.CTkOptionMenu(
            self.status_frame, values=theme_options, width=100, height=24,
            command=self._on_theme_change
        )
        self.theme_menu.grid(row=0, column=1, padx=6, pady=3)

    # ─── 数据加载 ────────────────────────────────────────────
    def _load_config(self):
        wd = self.config.get_webdav()
        for label, key in [("服务器地址", "url"), ("用户名", "username"),
                           ("密码", "password"), ("远程存档路径", "remote_path")]:
            val = wd.get(key, "")
            if val:
                self.wd_entries[label].set_text(val)

        self.client.reconfigure(
            url=wd.get("url", ""),
            username=wd.get("username", ""),
            password=wd.get("password", ""),
            verify_ssl=wd.get("verify_ssl", True)
        )

        theme_map = {"跟随系统": "system", "浅色": "light", "深色": "dark"}
        current_theme = self.config.get_theme()
        for k, v in theme_map.items():
            if v == current_theme:
                self.theme_menu.set(k)
                break

        self._refresh_game_list()

    # ─── 游戏列表管理 ────────────────────────────────────────
    def _refresh_game_list(self):
        for w in self._game_widgets:
            w.destroy()
        self._game_widgets.clear()
        self._game_checks.clear()
        self._selected_game_idx = -1
        self.cb_game_select_all.deselect()

        games = self.config.get_games()
        for idx, game in enumerate(games):
            self._add_game_item(idx, game)

        self.lbl_game_count.configure(text=f"共 {len(games)} 个")

        self._show_game_detail(-1)

    def _add_game_item(self, idx, game):
        frame = ctk.CTkFrame(self.game_list_frame, corner_radius=6,
                             fg_color=("gray85", "gray25"))
        frame.pack(fill="x", pady=2, padx=2)
        frame.grid_columnconfigure(0, weight=0, minsize=24)
        frame.grid_columnconfigure(1, weight=1)

        cb = ctk.CTkCheckBox(frame, text="", width=20)
        cb.select()
        cb.grid(row=0, column=0, rowspan=2, sticky="ns", padx=(6, 0), pady=4)

        is_steam = game.get("game_type") == "steam"
        name_prefix = "☁ " if is_steam else ""
        name_lbl = ctk.CTkLabel(
            frame, text=name_prefix + game.get("name", "未命名"),
            font=ctk.CTkFont(size=12, weight="bold"),
            anchor="w"
        )
        name_lbl.grid(row=0, column=1, sticky="w", padx=8, pady=(6, 0))

        resolved = self.config.resolve_game_path(game)
        path_text = resolved or game.get("local_path", "")
        if len(path_text) > 28:
            path_text = "..." + path_text[-25:]

        if is_steam and not resolved:
            path_text = "⚠ 未找到Steam路径 - " + (path_text or "?")

        path_lbl = ctk.CTkLabel(
            frame, text=path_text or "未设置路径",
            font=ctk.CTkFont(size=10), text_color="gray60", anchor="w"
        )
        path_lbl.grid(row=1, column=1, sticky="w", padx=8, pady=(0, 6))

        for child in (frame, name_lbl, path_lbl):
            child.bind("<Button-1>", lambda e, i=idx: self._select_game(i))
            child.bind("<Double-Button-1>", lambda e, i=idx: self._edit_game(i))

        self._game_widgets.append(frame)
        self._game_checks.append(cb)

    def _select_game(self, idx):
        self._selected_game_idx = idx
        for i, w in enumerate(self._game_widgets):
            w.configure(fg_color=("#3B8ED0", "#1F6AA5") if i == idx
                        else ("gray85", "gray25"))
        self._show_game_detail(idx)
        self._compare_current()

    def _get_effective_path(self, game):
        """获取游戏的实际本地路径（Steam游戏动态解析）"""
        return self.config.resolve_game_path(game)

    def _show_game_detail(self, idx):
        games = self.config.get_games()
        if 0 <= idx < len(games):
            g = games[idx]
            effective = self._get_effective_path(g)
            self.lbl_game_name.configure(text=g.get("name", ""))
            self.lbl_game_path.configure(
                text=f"  📁 {effective}"
            )
        else:
            self.lbl_game_name.configure(text="请先选择游戏")
            self.lbl_game_path.configure(text="")
            self._clear_results()
            self._update_action_buttons(False)

    # ─── 游戏增删改 ──────────────────────────────────────────
    def _add_game(self):
        dialog = ctk.CTkToplevel(self)
        dialog.title("添加游戏")
        dialog.geometry("440x200")
        dialog.resizable(False, False)
        dialog.transient(self)
        dialog.grab_set()

        ctk.CTkLabel(dialog, text="游戏名称", font=ctk.CTkFont(size=12)).pack(
            anchor="w", padx=20, pady=(15, 2))
        name_entry = ctk.CTkEntry(dialog, height=32)
        name_entry.pack(fill="x", padx=20)

        ctk.CTkLabel(dialog, text="存档目录", font=ctk.CTkFont(size=12)).pack(
            anchor="w", padx=20, pady=(10, 2))

        path_frame = ctk.CTkFrame(dialog, fg_color="transparent")
        path_frame.pack(fill="x", padx=20)
        path_entry = ctk.CTkEntry(path_frame, height=32)
        path_entry.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(path_frame, text="浏览", width=60, height=32,
                      command=lambda: self._browse_folder(path_entry)
                      ).pack(side="right", padx=(5, 0))

        def confirm():
            name = name_entry.get().strip()
            path = path_entry.get().strip()
            if not name:
                messagebox.showwarning("提示", "请输入游戏名称", parent=dialog)
                return
            if not path:
                messagebox.showwarning("提示", "请选择存档目录", parent=dialog)
                return
            if not os.path.isdir(path):
                messagebox.showwarning("提示", "所选目录不存在", parent=dialog)
                return
            self.config.add_game(name, path)
            self._refresh_game_list()
            dialog.destroy()

        ctk.CTkButton(dialog, text="确认添加", command=confirm).pack(pady=(15, 0))

    def _remove_game(self):
        if self._selected_game_idx < 0:
            messagebox.showinfo("提示", "请先选择要删除的游戏")
            return
        games = self.config.get_games()
        name = games[self._selected_game_idx].get("name", "")
        if messagebox.askyesno("确认", f"确定要删除游戏 \"{name}\" 吗？"):
            self.config.remove_game(self._selected_game_idx)
            self._refresh_game_list()

    def _edit_game(self, idx=None):
        if idx is None:
            idx = self._selected_game_idx
        if idx < 0:
            return
        games = self.config.get_games()
        if idx >= len(games):
            return
        game = games[idx]

        dialog = ctk.CTkToplevel(self)
        dialog.title("编辑游戏")
        dialog.geometry("440x200")
        dialog.resizable(False, False)
        dialog.transient(self)
        dialog.grab_set()

        ctk.CTkLabel(dialog, text="游戏名称", font=ctk.CTkFont(size=12)).pack(
            anchor="w", padx=20, pady=(15, 2))
        name_entry = ctk.CTkEntry(dialog, height=32)
        name_entry.insert(0, game.get("name", ""))
        name_entry.pack(fill="x", padx=20)

        ctk.CTkLabel(dialog, text="存档目录", font=ctk.CTkFont(size=12)).pack(
            anchor="w", padx=20, pady=(10, 2))
        path_frame = ctk.CTkFrame(dialog, fg_color="transparent")
        path_frame.pack(fill="x", padx=20)
        path_entry = ctk.CTkEntry(path_frame, height=32)
        path_entry.insert(0, game.get("local_path", ""))
        path_entry.pack(side="left", fill="x", expand=True)
        ctk.CTkButton(path_frame, text="浏览", width=60, height=32,
                      command=lambda: self._browse_folder(path_entry)
                      ).pack(side="right", padx=(5, 0))

        def confirm():
            name = name_entry.get().strip()
            path = path_entry.get().strip()
            if not name:
                messagebox.showwarning("提示", "请输入游戏名称", parent=dialog)
                return
            self.config.update_game(idx, name=name, local_path=path)
            self._refresh_game_list()
            self._select_game(idx)
            dialog.destroy()

        ctk.CTkButton(dialog, text="确认修改", command=confirm).pack(pady=(15, 0))

    def _browse_folder(self, entry):
        folder = filedialog.askdirectory(title="选择游戏存档目录")
        if folder:
            entry.delete(0, "end")
            entry.insert(0, folder)

    # ─── Steam 扫描导入 ──────────────────────────────────────
    def _steam_scan_dialog(self):
        steam_path = find_steam_path()
        if not steam_path:
            messagebox.showinfo("提示", "未找到 Steam 安装，请确认 Steam 已安装")
            return

        self.set_status("正在扫描 Steam 存档...")
        scan_btn_state = self.btn_steam_scan.cget("state")
        self.btn_steam_scan.configure(state="disabled")

        def do_scan():
            results, err = scan_steam_saves(steam_path)
            self.after(0, lambda: self._on_steam_scan_done(results, err, scan_btn_state))

        threading.Thread(target=do_scan, daemon=True).start()

    def _on_steam_scan_done(self, results, err, btn_state):
        self.btn_steam_scan.configure(state=btn_state)
        if err:
            self.set_status(f"扫描失败: {err}")
            messagebox.showerror("扫描失败", err)
            return

        if not results:
            self.set_status("未找到 Steam 存档文件")
            messagebox.showinfo("提示", "未找到任何 Steam 游戏的存档文件")
            return

        existing_games = self.config.get_games()
        existing_appids = {g["steam_appid"] for g in existing_games
                           if g.get("game_type") == "steam" and g.get("steam_appid")}

        dialog = ctk.CTkToplevel(self)
        dialog.title(f"Steam 存档扫描结果 ({len(results)} 个游戏)")
        dialog.geometry("700x500")
        dialog.transient(self)
        dialog.grab_set()
        dialog.grid_columnconfigure(0, weight=1)
        dialog.grid_rowconfigure(1, weight=1)

        ctk.CTkLabel(dialog, text=f"找到 {len(results)} 个游戏的存档目录  |  Steam 路径: {find_steam_path()}",
                     font=ctk.CTkFont(size=12)).pack(padx=14, pady=(12, 4))

        scroll = ctk.CTkScrollableFrame(dialog)
        scroll.pack(fill="both", expand=True, padx=10, pady=4)
        scroll.grid_columnconfigure(0, weight=1)

        checks = []

        for r in results:
            already_added = r["appid"] in existing_appids
            row = ctk.CTkFrame(scroll, corner_radius=4, fg_color="transparent", height=28)
            row.pack(fill="x", pady=1)

            cb = ctk.CTkCheckBox(row, text="", width=20)
            cb.pack(side="left", padx=6)
            if not already_added:
                cb.select()

            info = f"{r['name']}  [AppID: {r['appid']}]  —  {r['files']} 个文件, {r['size_kb']} KB"
            if already_added:
                info += "  ✔ 已添加"

            ctk.CTkLabel(row, text=info, font=ctk.CTkFont(size=11),
                         anchor="w", text_color="gray60" if already_added else None
                         ).pack(side="left", padx=6)

            checks.append((cb, r, already_added))

        btn_frame = ctk.CTkFrame(dialog, fg_color="transparent")
        btn_frame.pack(fill="x", padx=14, pady=(4, 12))

        def select_all():
            any_unchecked = any(not cb.get() for cb, _, a in checks if not a)
            for cb, _, added in checks:
                if not added:
                    if any_unchecked:
                        cb.select()
                    else:
                        cb.deselect()

        ctk.CTkButton(btn_frame, text="全选/取消", width=100,
                      command=select_all).pack(side="left", padx=(0, 8))

        def do_import():
            count = 0
            for cb, r, added in checks:
                if added:
                    continue
                if cb.get():
                    self.config.add_game(
                        r["name"],
                        r["path"],
                        game_type="steam",
                        steam_appid=r["appid"]
                    )
                    count += 1
            dialog.destroy()
            self._refresh_game_list()
            self.set_status(f"已导入 {count} 个 Steam 游戏存档")

        ctk.CTkButton(btn_frame, text="导入选中游戏", height=30,
                      fg_color="#1A6B3C", hover_color="#14522D",
                      command=do_import).pack(side="right")

        self.set_status(f"扫描完成，找到 {len(results)} 个游戏")

    # ─── WebDAV 操作 ─────────────────────────────────────────
    def _save_webdav(self):
        url = self.wd_entries["服务器地址"].get_value()
        username = self.wd_entries["用户名"].get_value()
        password = self.wd_entries["密码"].get_value()
        remote_path = self.wd_entries["远程存档路径"].get_value()
        if not url:
            messagebox.showwarning("提示", "请填写服务器地址")
            return
        self.config.set_webdav(
            url=url, username=username, password=password,
            remote_path=remote_path
        )
        self.client.reconfigure(url=url, username=username, password=password)
        self.set_status("WebDAV 设置已保存")
        messagebox.showinfo("提示", "设置已保存")

    def _test_connection(self):
        url = self.wd_entries["服务器地址"].get_value()
        username = self.wd_entries["用户名"].get_value()
        password = self.wd_entries["密码"].get_value()
        if not url:
            messagebox.showwarning("提示", "请先填写服务器地址")
            return
        self.lbl_conn_status.configure(text="正在连接...", text_color="gray60")
        self.btn_test.configure(state="disabled")

        def do_test():
            client = WebDAVClient(url=url, username=username, password=password)
            ok, msg = client.test_connection()
            self.after(0, lambda: self._on_test_done(ok, msg))

        threading.Thread(target=do_test, daemon=True).start()

    def _on_test_done(self, ok, msg):
        self.btn_test.configure(state="normal")
        color = "#27AE60" if ok else "#E74C3C"
        self.lbl_conn_status.configure(text=msg, text_color=color)

    # ─── 比对逻辑 ────────────────────────────────────────────
    def _compare_current(self):
        if self._selected_game_idx < 0:
            return
        wd = self.config.get_webdav()
        if not wd.get("url"):
            self.set_status("请先在顶部设置WebDAV服务器信息")
            return

        self.client.reconfigure(
            url=wd.get("url", ""),
            username=wd.get("username", ""),
            password=wd.get("password", ""),
            verify_ssl=wd.get("verify_ssl", True)
        )

        games = self.config.get_games()
        game = games[self._selected_game_idx]
        local_path = self._get_effective_path(game)
        remote_base = wd.get("remote_path", "/game_saves").rstrip("/")
        remote_path = f"{remote_base}/{safe_path_name(game.get('name', 'unknown'))}"

        if not local_path or not os.path.isdir(local_path):
            self.set_status("存档目录不存在，请检查路径")
            self._clear_results()
            return

        self.set_status("正在比对文件...")
        self.btn_refresh.configure(state="disabled", text="比对中...")

        def do_compare():
            try:
                results, stats = self.sync_mgr.compare(local_path, remote_path)
                self.after(0, lambda: self._on_compare_done(results, stats))
            except WebDAVError as e:
                self.after(0, lambda: self._on_compare_error(str(e)))
            except Exception as e:
                self.after(0, lambda: self._on_compare_error(
                    f"比对失败: {str(e)}"))

        threading.Thread(target=do_compare, daemon=True).start()

    def _on_compare_done(self, results, stats):
        self.btn_refresh.configure(state="normal", text="↻ 刷新比对")
        self._render_results(results, stats)
        self._current_compare = results
        self._update_action_buttons(True)
        total = stats["total"]
        need_up = stats["need_upload"]
        need_dl = stats["need_download"]
        same = stats["same"]
        self.set_status(
            f"比对完成 - 共 {total} 个文件 | 需上传 {need_up} | "
            f"需下载 {need_dl} | 一致 {same}"
        )

    def _on_compare_error(self, msg):
        self.btn_refresh.configure(state="normal", text="↻ 刷新比对")
        self._clear_results()
        self._update_action_buttons(False)
        self.set_status(msg)

    # ─── 结果渲染 ────────────────────────────────────────────
    def _clear_results(self):
        self._current_compare = None
        for row in self._result_rows:
            row.destroy()
        self._result_rows.clear()
        self._result_checks.clear()
        self.lbl_compare_summary.configure(text="")
        self.lbl_placeholder.pack(pady=30)
        self.cb_select_all.deselect()

    def _render_results(self, results, stats):
        self._clear_results()
        self.lbl_placeholder.pack_forget()

        upload_count = stats["need_upload"]
        download_count = stats["need_download"]
        same_count = stats["same"]

        parts = []
        if upload_count:
            parts.append(f"{upload_count} 个待上传")
        if download_count:
            parts.append(f"{download_count} 个待下载")
        if same_count:
            parts.append(f"{same_count} 个一致")
        self.lbl_compare_summary.configure(
            text=" | ".join(parts) if parts else "所有文件已同步"
        )

        for r in results:
            row = ctk.CTkFrame(self.result_scroll, corner_radius=4,
                               fg_color="transparent", height=32)
            row.pack(fill="x", pady=1)
            row.grid_columnconfigure(0, weight=0, minsize=30)
            row.grid_columnconfigure(1, weight=3)
            row.grid_columnconfigure(2, weight=2)
            row.grid_columnconfigure(3, weight=2)
            row.grid_columnconfigure(4, weight=2)

            need_sync = r.suggested_action in (SyncResult.ACTION_UPLOAD, SyncResult.ACTION_DOWNLOAD)
            r.checked = need_sync

            cb = ctk.CTkCheckBox(row, text="", width=20)
            if r.checked:
                cb.select()
            cb.configure(command=lambda c=cb, s=r: setattr(s, 'checked', bool(c.get())))
            cb.grid(row=0, column=0, sticky="w", padx=6)

            color = STATUS_COLORS.get(r.status, "gray50")
            icon = "\U0001F4C1" if r.is_dir else STATUS_ICONS.get(r.status, "?")
            status_text = "目录" if r.is_dir else r.status_label

            ctk.CTkLabel(
                row, text=r.filename + ("/" if r.is_dir else ""),
                font=ctk.CTkFont(size=11), anchor="w"
            ).grid(row=0, column=1, sticky="w", padx=8)

            ctk.CTkLabel(
                row, text=f"{icon} {status_text}",
                font=ctk.CTkFont(size=11), text_color=color
            ).grid(row=0, column=2, sticky="w", padx=8)

            local_time = self._fmt_time(r.local_mtime) if r.local_mtime else "-"
            remote_time = self._fmt_time(r.remote_mtime) if r.remote_mtime else "-"

            ctk.CTkLabel(
                row, text=local_time,
                font=ctk.CTkFont(size=10), text_color="gray60"
            ).grid(row=0, column=3, sticky="w", padx=8)

            ctk.CTkLabel(
                row, text=remote_time,
                font=ctk.CTkFont(size=10), text_color="gray60"
            ).grid(row=0, column=4, sticky="w", padx=8)

            self._result_rows.append(row)
            self._result_checks.append((cb, r))

    @staticmethod
    def _fmt_time(dt):
        if dt is None:
            return "-"
        local = dt.astimezone()
        return local.strftime("%m-%d %H:%M")

    def _update_action_buttons(self, enabled):
        state = "normal" if enabled else "disabled"
        self.btn_upload.configure(state=state)
        self.btn_download.configure(state=state)
        self.btn_smart.configure(state=state)
        self.btn_batch.configure(state=state)

    def _toggle_select_all(self):
        if not self._result_checks:
            return
        check_all = bool(self.cb_select_all.get())
        for cb, r in self._result_checks:
            r.checked = check_all
            if check_all:
                cb.select()
            else:
                cb.deselect()

    def _start_sync(self, mode):
        if self._sync_running:
            return
        if self._selected_game_idx < 0:
            messagebox.showinfo("提示", "请先选择游戏")
            return

        wd = self.config.get_webdav()
        if not wd.get("url"):
            messagebox.showinfo("提示", "请先在顶部设置WebDAV服务器信息")
            return

        labels = {"upload": "上传到云端", "download": "下载到本地", "smart": "智能同步"}
        label = labels.get(mode, mode)

        checked_count = sum(1 for r in (self._current_compare or []) if r.checked)
        total_count = len(self._current_compare or [])

        if checked_count == 0 and total_count > 0:
            messagebox.showinfo("提示", "没有勾选任何文件，请先在比对结果中勾选文件")
            return

        msg = f"确定要执行「{label}」吗？\n"
        msg += f"已勾选 {checked_count}/{total_count} 个文件\n\n"
        if mode == "download":
            msg += "云端较新的文件将下载到本地，覆盖同名文件。"
        elif mode == "smart":
            msg += "本地较新的上传到云端，云端较新的下载到本地。"
        else:
            msg += "本地文件将上传到云端。"

        if not messagebox.askyesno("确认同步", msg):
            return

        self._run_sync(mode)

    def _run_sync(self, mode):
        self._sync_running = True
        self._set_buttons_state("disabled")
        self.progress_bar.set(0)
        self.progress_bar.grid(row=0, column=0, padx=(10, 0), pady=3)
        self.lbl_progress.grid(row=0, column=0, padx=(220, 0), pady=3)
        self.set_status(f"正在同步...")

        wd = self.config.get_webdav()
        games = self.config.get_games()
        game = games[self._selected_game_idx]
        local_path = self._get_effective_path(game)
        remote_base = wd.get("remote_path", "/game_saves").rstrip("/")
        remote_path = f"{remote_base}/{safe_path_name(game.get('name', 'unknown'))}"

        self.client.reconfigure(
            url=wd.get("url", ""),
            username=wd.get("username", ""),
            password=wd.get("password", ""),
            verify_ssl=wd.get("verify_ssl", True)
        )
        self.sync_mgr = SyncManager(self.client)

        def progress_cb(current, total, filename, status):
            pct = current / total if total > 0 else 0
            self.after(0, lambda: self.progress_bar.set(pct))
            self.after(0, lambda: self.lbl_progress.configure(
                text=f"{current}/{total}  {filename}"
            ))
            self.after(0, lambda: self.set_status(
                f"同步中... {current}/{total}"
            ))

        def do_sync():
            errors = []
            try:
                self.client.ensure_path(remote_path)
                new_results, _stats = self.sync_mgr.compare(local_path, remote_path)
                if self._current_compare:
                    old_checked = {r.filename: r.checked for r in self._current_compare}
                    for r in new_results:
                        if r.filename in old_checked:
                            r.checked = old_checked[r.filename]
                if mode == "upload":
                    self.sync_mgr.upload_files(
                        local_path, remote_path, new_results,
                        progress_cb=progress_cb
                    )
                elif mode == "download":
                    self.sync_mgr.download_files(
                        local_path, remote_path, new_results,
                        progress_cb=progress_cb
                    )
                else:
                    self.sync_mgr.smart_sync(
                        local_path, remote_path, new_results,
                        progress_cb=progress_cb
                    )
            except WebDAVError as e:
                errors.append(str(e))
            except Exception as e:
                errors.append(f"未知错误: {str(e)}")
            self.after(0, lambda: self._on_sync_done(mode, errors))

        threading.Thread(target=do_sync, daemon=True).start()

    def _on_sync_done(self, mode, errors):
        self._sync_running = False
        self._set_buttons_state("normal")
        self.progress_bar.grid_forget()
        self.lbl_progress.grid_forget()

        if errors:
            self.set_status(f"同步完成，但有 {len(errors)} 个错误")
            messagebox.showerror("同步出错", "\n".join(errors[:5]))
        else:
            mode_label = {"upload": "上传", "download": "下载", "smart": "智能同步"}
            self.set_status(f"{mode_label.get(mode, '同步')}完成！")
            now = datetime.now().isoformat()
            if mode in ("upload", "smart"):
                self.config.update_game(
                    self._selected_game_idx, last_sync_upload=now
                )
            if mode in ("download", "smart"):
                self.config.update_game(
                    self._selected_game_idx, last_sync_download=now
                )
            messagebox.showinfo("完成", f"同步{mode_label.get(mode, '')}已完成！")

        self._compare_current()

    # ─── 批量同步 ────────────────────────────────────────────
    def _toggle_select_all_games(self):
        check_all = bool(self.cb_game_select_all.get())
        any_changed = False
        for cb in self._game_checks:
            if check_all:
                if not cb.get():
                    cb.select()
                    any_changed = True
            else:
                if cb.get():
                    cb.deselect()
                    any_changed = True
        if not any_changed and not check_all:
            self.cb_game_select_all.deselect()

    def _batch_sync(self):
        all_games = self.config.get_games()
        if not all_games:
            messagebox.showinfo("提示", "请先添加游戏")
            return
        wd = self.config.get_webdav()
        if not wd.get("url"):
            messagebox.showinfo("提示", "请先设置WebDAV服务器")
            return

        checked = []
        for i, cb in enumerate(self._game_checks):
            if i < len(all_games) and cb.get():
                checked.append((i, all_games[i]))
        if not checked:
            messagebox.showinfo("提示", "请勾选要同步的游戏")
            return

        if not messagebox.askyesno(
            "批量智能同步",
            f"将对 {len(checked)}/{len(all_games)} 个游戏进行智能同步\n"
            f"（上传本地较新的文件，下载云端较新的文件）\n\n"
            f"确定继续？"
        ):
            return

        self._sync_running = True
        self._set_buttons_state("disabled")
        self.set_status("批量同步中...")
        self.progress_bar.set(0)
        self.progress_bar.grid(row=0, column=0, padx=(10, 0), pady=3)
        self.lbl_progress.grid(row=0, column=0, padx=(220, 0), pady=3)

        self.client.reconfigure(
            url=wd.get("url", ""),
            username=wd.get("username", ""),
            password=wd.get("password", ""),
            verify_ssl=wd.get("verify_ssl", True)
        )
        sync_mgr = SyncManager(self.client)
        remote_base = wd.get("remote_path", "/game_saves").rstrip("/")

        def do_batch():
            errors = []
            total_games = len(checked)
            for gi, (real_idx, game) in enumerate(checked):
                name = game.get("name", "?")
                local = self._get_effective_path(game)
                if not local or not os.path.isdir(local):
                    continue
                remote = f"{remote_base}/{safe_path_name(name)}"
                try:
                    self.client.ensure_path(remote)
                    results, _ = sync_mgr.compare(local, remote)
                    if not results:
                        continue

                    def batch_progress(current, total, fname, status):
                        pct = (gi + current / max(total, 1)) / total_games
                        self.after(0, lambda p=pct: self.progress_bar.set(p))
                        self.after(0, lambda n=name, c=current, t=total: self.lbl_progress.configure(
                            text=f"[{n}] {c}/{t}"
                        ))
                        self.after(0, lambda n=name, c=current, t=total, fn=fname: self.set_status(
                            f"批量同步 [{n}] {c}/{t} - {fn}"
                        ))

                    sync_mgr.smart_sync(local, remote, results,
                                        progress_cb=batch_progress)
                    now = datetime.now().isoformat()
                    self.config.update_game(real_idx, last_sync_upload=now,
                                            last_sync_download=now)
                except Exception as e:
                    errors.append(f"[{name}] {e}")
            self.after(0, lambda: self._on_batch_done(errors))

        threading.Thread(target=do_batch, daemon=True).start()

    def _on_batch_done(self, errors):
        self._sync_running = False
        self._set_buttons_state("normal")
        self.progress_bar.grid_forget()
        self.lbl_progress.grid_forget()
        if errors:
            self.set_status(f"批量同步完成，{len(errors)} 个错误")
            messagebox.showerror("错误", "\n".join(errors[:5]))
        else:
            self.set_status("批量同步全部完成！")
            messagebox.showinfo("完成", "所有游戏同步完成！")
        self._refresh_game_list()
        self._compare_current()

    # ─── 辅助方法 ────────────────────────────────────────────
    def set_status(self, text):
        self.lbl_status.configure(text=text)

    def _set_buttons_state(self, state):
        for btn in [self.btn_upload, self.btn_download, self.btn_smart,
                     self.btn_batch, self.btn_refresh, self.btn_add_game,
                     self.btn_del_game, self.btn_edit_game, self.btn_steam_scan,
                     self.btn_test, self.btn_save_wd]:
            try:
                btn.configure(state=state)
            except Exception:
                pass

    def _on_theme_change(self, choice):
        mapping = {"跟随系统": "system", "浅色": "light", "深色": "dark"}
        mode = mapping.get(choice, "system")
        self.config.set_theme(mode)
        ctk.set_appearance_mode(mode)

    def _apply_theme(self):
        mode = self.config.get_theme()
        ctk.set_appearance_mode(mode)
        mapping = {"system": "跟随系统", "light": "浅色", "dark": "深色"}
        self.theme_menu.set(mapping.get(mode, "跟随系统"))

    def _on_close(self):
        try:
            w = self.winfo_width()
            h = self.winfo_height()
            if w > 100 and h > 100:
                self.config.set_window_size(w, h)
        except Exception:
            pass
        self.destroy()


def main():
    app = GameCloudSaveApp()
    app.mainloop()


if __name__ == "__main__":
    main()
