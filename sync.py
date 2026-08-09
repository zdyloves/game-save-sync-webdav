"""
同步管理模块 - 负责本地与云端文件的比对和同步操作
"""

import os
import urllib.parse
from pathlib import Path
from datetime import datetime, timezone
from urllib.parse import urlparse

from webdav import WebDAVError


class SyncResult:
    """单文件比对结果"""
    LOCAL_NEWER = "local_newer"
    REMOTE_NEWER = "remote_newer"
    SAME = "same"
    LOCAL_ONLY = "local_only"
    REMOTE_ONLY = "remote_only"

    ACTION_UPLOAD = "upload"
    ACTION_DOWNLOAD = "download"
    ACTION_SKIP = "skip"

    STATUS_LABELS = {
        LOCAL_NEWER: "本地较新",
        REMOTE_NEWER: "云端较新",
        SAME: "一致",
        LOCAL_ONLY: "仅本地有",
        REMOTE_ONLY: "仅云端有"
    }

    def __init__(self, filename, status, local_mtime, remote_mtime,
                 local_size=0, remote_size=0, remote_raw_path=None,
                 is_dir=False):
        self.filename = filename
        self.status = status
        self.local_mtime = local_mtime
        self.remote_mtime = remote_mtime
        self.local_size = local_size
        self.remote_size = remote_size
        self.remote_raw_path = remote_raw_path
        self.is_dir = is_dir
        self.checked = True

        if status in (self.LOCAL_NEWER, self.LOCAL_ONLY):
            self.suggested_action = self.ACTION_UPLOAD
        elif status in (self.REMOTE_NEWER, self.REMOTE_ONLY):
            self.suggested_action = self.ACTION_DOWNLOAD
        else:
            self.suggested_action = self.ACTION_SKIP

    @property
    def status_label(self):
        return self.STATUS_LABELS.get(self.status, self.status)

    @property
    def action_label(self):
        labels = {
            self.ACTION_UPLOAD: "上传",
            self.ACTION_DOWNLOAD: "下载",
            self.ACTION_SKIP: "跳过"
        }
        return labels.get(self.suggested_action, "跳过")


class SyncManager:
    """同步管理器"""

    def __init__(self, webdav_client):
        self.client = webdav_client

    def _scan_local(self, local_path):
        """扫描本地目录，返回 (files字典, dirs集合)"""
        files = {}
        dirs = set()
        base = Path(local_path)
        if not base.exists() or not base.is_dir():
            return files, dirs

        for entry in base.rglob("*"):
            rel = str(entry.relative_to(base)).replace("\\", "/")
            if entry.is_file():
                st = entry.stat()
                files[rel] = {
                    "abs_path": str(entry),
                    "mtime": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc),
                    "size": st.st_size
                }
            elif entry.is_dir():
                dirs.add(rel + "/")
        return files, dirs

    def get_remote_dirs(self, remote_path):
        """扫描远程目录"""
        dirs = set()
        try:
            items = self.client.list_files(remote_path, depth="infinity")
        except WebDAVError:
            items = self.client._recursive_list(remote_path)

        base_path = urlparse(self.client.base_url).path.rstrip("/")
        rp = remote_path.strip("/")

        for item in items:
            if not item.get("is_dir"):
                continue
            raw_href = item.get("raw_path", "")
            href = raw_href
            if href.startswith(self.client.base_url):
                href = href[len(self.client.base_url):]
            if base_path and href.startswith(base_path):
                href = href[len(base_path):]
            href = href.strip("/")
            href = urllib.parse.unquote(href)
            if href == rp:
                continue
            if href.startswith(rp + "/"):
                rel = href[len(rp) + 1:] + "/"
            else:
                rel = href + "/"
            if rel:
                dirs.add(rel)
        return dirs

    def get_remote_files(self, remote_path):
        """
        扫描远程目录，返回 {相对路径: 文件信息} 的字典
        """
        files = {}
        raw_files = self.client.list_all_files(remote_path)
        base_path = urlparse(self.client.base_url).path.rstrip("/")

        for f in raw_files:
            raw_href = f.get("raw_path", "")
            href = raw_href
            if href.startswith(self.client.base_url):
                href = href[len(self.client.base_url):]
            if base_path and href.startswith(base_path):
                href = href[len(base_path):]

            href = href.strip("/")
            href = urllib.parse.unquote(href)

            remote_path_clean = remote_path.strip("/")
            if href.startswith(remote_path_clean + "/"):
                rel = href[len(remote_path_clean) + 1:]
            elif href == remote_path_clean:
                continue
            else:
                rel = href

            if not rel:
                continue

            files[rel] = {
                "mtime": f.get("mtime"),
                "size": f.get("size", 0),
                "raw_href": raw_href
            }

        return files

    def compare(self, local_path, remote_path):
        """
        对比本地和远程文件及目录
        返回 (SyncResult列表, 统计信息)
        """
        try:
            local, local_dirs = self._scan_local(local_path)
        except Exception as e:
            raise WebDAVError(f"扫描本地文件失败: {e}")

        try:
            remote = self.get_remote_files(remote_path)
            remote_dirs = self.get_remote_dirs(remote_path)
        except WebDAVError:
            raise
        except Exception as e:
            raise WebDAVError(f"扫描远程文件失败: {e}")

        results = []
        all_names = set(local.keys()) | set(remote.keys())
        all_dirs = set(local_dirs) | set(remote_dirs)

        for name in sorted(all_names):
            lf = local.get(name)
            rf = remote.get(name)

            if lf and rf:
                lm = lf["mtime"]
                rm = rf["mtime"]
                if lm and rm:
                    if lm > rm:
                        status = SyncResult.LOCAL_NEWER
                    elif rm > lm:
                        status = SyncResult.REMOTE_NEWER
                    else:
                        status = SyncResult.SAME
                else:
                    status = SyncResult.SAME

                r = SyncResult(
                    name, status,
                    lf["mtime"], rf["mtime"],
                    lf["size"], rf["size"],
                    remote_raw_path=rf.get("raw_href", "")
                )
            elif lf and not rf:
                r = SyncResult(
                    name, SyncResult.LOCAL_ONLY,
                    lf["mtime"], None,
                    lf["size"], 0
                )
            else:
                remote_raw = rf.get("raw_href", "")
                r = SyncResult(
                    name, SyncResult.REMOTE_ONLY,
                    None, rf["mtime"],
                    0, rf["size"],
                    remote_raw_path=remote_raw
                )
            results.append(r)

        for name in sorted(all_dirs):
            if name in all_names:
                continue
            ld = name in local_dirs
            rd = name in remote_dirs
            if ld and rd:
                status = SyncResult.SAME
            elif ld:
                status = SyncResult.LOCAL_ONLY
            else:
                status = SyncResult.REMOTE_ONLY

            r = SyncResult(
                name.rstrip("/"), status,
                None, None, 0, 0, is_dir=True
            )
            results.append(r)

        stats = {
            "total": len(results),
            "local_newer": sum(1 for r in results if r.status == SyncResult.LOCAL_NEWER),
            "remote_newer": sum(1 for r in results if r.status == SyncResult.REMOTE_NEWER),
            "same": sum(1 for r in results if r.status == SyncResult.SAME),
            "local_only": sum(1 for r in results if r.status == SyncResult.LOCAL_ONLY),
            "remote_only": sum(1 for r in results if r.status == SyncResult.REMOTE_ONLY),
            "need_upload": sum(1 for r in results if r.suggested_action == SyncResult.ACTION_UPLOAD),
            "need_download": sum(1 for r in results if r.suggested_action == SyncResult.ACTION_DOWNLOAD),
        }
        return results, stats

    def _make_remote_path(self, remote_dir, filename, raw_href=""):
        """构建远程文件路径：强制去重，确保 remote_dir 不重复出现"""
        fn = filename.replace("\\", "/").strip("/")
        rd = remote_dir.rstrip("/").strip("/")

        if raw_href:
            href = raw_href
            if href.startswith(self.client.base_url):
                href = href[len(self.client.base_url):]
            base_path = urlparse(self.client.base_url).path.rstrip("/")
            if base_path and href.startswith(base_path):
                href = href[len(base_path):]
            href = urllib.parse.unquote(href).strip("/")
            if href:
                fn = href

        while fn.startswith(rd + "/"):
            fn = fn[len(rd) + 1:]
        if fn == rd:
            fn = ""

        path = (rd + "/" + fn).rstrip("/") if fn else rd
        return "/" + path

    def upload_file(self, local_path, remote_path, filename,
                    progress_cb=None, raw_href=""):
        """上传单个文件"""
        local_file = os.path.join(local_path, filename.replace("/", os.sep))
        remote_file = self._make_remote_path(remote_path, filename, raw_href)
        return self.client.upload_file(local_file, remote_file, progress_cb)

    def download_file(self, local_path, remote_path, filename,
                      progress_cb=None, raw_href=""):
        """下载单个文件"""
        local_file = os.path.join(local_path, filename.replace("/", os.sep))
        remote_file = self._make_remote_path(remote_path, filename, raw_href)
        return self.client.download_file(remote_file, local_file, progress_cb)

    def upload_files(self, local_path, remote_path, results,
                     progress_cb=None, file_progress_cb=None):
        """
        批量上传文件和目录（仅同步勾选的）
        """
        items = [r for r in results
                 if r.checked and r.suggested_action == SyncResult.ACTION_UPLOAD]
        total = len(items)

        for idx, r in enumerate(items):
            if progress_cb:
                progress_cb(idx, total, r.filename, "uploading")
            if r.is_dir:
                rp = self._make_remote_path(remote_path, r.filename, r.remote_raw_path or "")
                self.client.ensure_path(rp.strip("/"))
            else:
                self.upload_file(local_path, remote_path, r.filename,
                                 file_progress_cb, r.remote_raw_path or "")
            if progress_cb:
                progress_cb(idx + 1, total, r.filename, "done")

    def download_files(self, local_path, remote_path, results,
                       progress_cb=None, file_progress_cb=None):
        """
        批量下载文件和目录（仅同步勾选的）
        """
        items = [r for r in results
                 if r.checked and r.suggested_action == SyncResult.ACTION_DOWNLOAD]
        total = len(items)

        for idx, r in enumerate(items):
            if progress_cb:
                progress_cb(idx, total, r.filename, "downloading")
            if r.is_dir:
                lp = os.path.join(local_path, r.filename.replace("/", os.sep))
                os.makedirs(lp, exist_ok=True)
            else:
                self.download_file(local_path, remote_path, r.filename,
                                   file_progress_cb, r.remote_raw_path or "")
            if progress_cb:
                progress_cb(idx + 1, total, r.filename, "done")

    def smart_sync(self, local_path, remote_path, results,
                   progress_cb=None, file_progress_cb=None):
        """
        智能同步文件和目录（仅同步勾选的）
        """
        all_actions = []
        for r in results:
            if not r.checked:
                continue
            if r.suggested_action == SyncResult.ACTION_UPLOAD:
                all_actions.append(("upload", r))
            elif r.suggested_action == SyncResult.ACTION_DOWNLOAD:
                all_actions.append(("download", r))

        total = len(all_actions)
        for idx, (action, r) in enumerate(all_actions):
            if progress_cb:
                progress_cb(idx, total, r.filename, action)
            if action == "upload":
                if r.is_dir:
                    rp = self._make_remote_path(remote_path, r.filename, r.remote_raw_path or "")
                    self.client.ensure_path(rp.strip("/"))
                else:
                    self.upload_file(local_path, remote_path, r.filename,
                                     file_progress_cb, r.remote_raw_path or "")
            else:
                if r.is_dir:
                    lp = os.path.join(local_path, r.filename.replace("/", os.sep))
                    os.makedirs(lp, exist_ok=True)
                else:
                    self.download_file(local_path, remote_path, r.filename,
                                       file_progress_cb, r.remote_raw_path or "")
            if progress_cb:
                progress_cb(idx + 1, total, r.filename, "done")
