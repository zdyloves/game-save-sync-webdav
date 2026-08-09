"""
WebDAV客户端模块 - 负责与WebDAV服务器的所有交互
支持文件列表、上传、下载、创建目录等操作
"""

import os
import xml.etree.ElementTree as ET
from datetime import datetime, timezone
from urllib.parse import quote, unquote

import requests
from requests.auth import HTTPBasicAuth


class WebDAVError(Exception):
    """WebDAV操作异常"""
    pass


class WebDAVClient:
    """WebDAV客户端，封装所有WebDAV协议操作"""

    def __init__(self, url="", username="", password="",
                 timeout=30, verify_ssl=True):
        self.base_url = url.rstrip("/") if url else ""
        self.username = username
        self.password = password
        self.timeout = timeout
        self.verify_ssl = verify_ssl
        self._init_session()

    def _init_session(self):
        """初始化HTTP会话"""
        self.session = requests.Session()
        self.session.verify = self.verify_ssl
        self.session.headers["User-Agent"] = "GameCloudSave/2.0"
        if self.username:
            self.session.auth = HTTPBasicAuth(self.username, self.password)

    def reconfigure(self, url="", username="", password="",
                    verify_ssl=True, timeout=30):
        """重新配置连接参数"""
        self.base_url = url.rstrip("/") if url else ""
        self.username = username
        self.password = password
        self.verify_ssl = verify_ssl
        self.timeout = timeout
        self._init_session()

    def _url(self, path=""):
        """构建完整URL"""
        if not path:
            return self.base_url
        if path.startswith("http://") or path.startswith("https://"):
            return path
        path = path.lstrip("/")
        segments = path.split("/")
        encoded = "/".join(quote(s, safe="") for s in segments)
        return f"{self.base_url}/{encoded}"

    def test_connection(self):
        """测试WebDAV服务器连接"""
        if not self.base_url:
            return False, "请先填写服务器地址"
        try:
            resp = self.session.options(
                self.base_url,
                timeout=self.timeout
            )
            dav_header = resp.headers.get("DAV", "")
            if "1" in dav_header or "2" in dav_header:
                return True, "连接成功 - 服务器支持WebDAV协议"
            if resp.status_code in (200, 204, 401):
                return True, "连接成功"
            return False, f"服务器返回异常状态: {resp.status_code}"
        except requests.exceptions.ConnectionError:
            return False, "无法连接到服务器，请检查URL是否正确"
        except requests.exceptions.Timeout:
            return False, "连接超时，请检查网络或服务器状态"
        except requests.exceptions.SSLError:
            return False, "SSL证书验证失败，可尝试在设置中关闭SSL验证"
        except requests.exceptions.InvalidURL:
            return False, "URL格式不正确，请以 http:// 或 https:// 开头"
        except Exception as e:
            return False, f"连接失败: {str(e)}"

    def list_files(self, path="", depth="1"):
        """
        使用PROPFIND列出目录中的文件
        返回文件信息列表，每项包含 name, path, size, mtime, is_dir
        """
        url = self._url(path)
        headers = {
            "Depth": str(depth),
            "Content-Type": "application/xml; charset=utf-8"
        }

        body = (
            '<?xml version="1.0" encoding="utf-8"?>\n'
            '<d:propfind xmlns:d="DAV:">\n'
            '  <d:prop>\n'
            '    <d:getlastmodified/>\n'
            '    <d:getcontentlength/>\n'
            '    <d:resourcetype/>\n'
            '    <d:displayname/>\n'
            '  </d:prop>\n'
            '</d:propfind>'
        )

        try:
            resp = self.session.request(
                "PROPFIND", url,
                headers=headers,
                data=body.encode("utf-8"),
                timeout=self.timeout
            )
        except Exception as e:
            raise WebDAVError(f"列出文件失败: {str(e)}")

        if resp.status_code == 207:
            return self._parse_propfind(resp.text, self._url(path))
        elif resp.status_code == 404:
            return []
        elif resp.status_code == 401:
            raise WebDAVError("认证失败，请检查用户名和密码")
        else:
            raise WebDAVError(f"服务器返回错误: HTTP {resp.status_code}")

    def list_all_files(self, path=""):
        """递归列出目录下所有文件（排除目录项）"""
        try:
            items = self.list_files(path, depth="infinity")
        except WebDAVError:
            items = self._recursive_list(path)

        return [f for f in items if not f.get("is_dir")]

    def _recursive_list(self, path=""):
        """递归列出文件（服务器不支持Depth:infinity时的后备方案）"""
        all_items = []
        try:
            items = self.list_files(path, depth="1")
        except WebDAVError:
            return all_items

        for item in items:
            if item.get("is_dir"):
                raw_path = item.get("raw_path", "")
                if raw_path:
                    rel = raw_path
                    if rel.startswith(self.base_url):
                        rel = rel[len(self.base_url):]
                    rel = rel.strip("/")
                    if rel and rel != path.strip("/"):
                        try:
                            sub = self._recursive_list(rel)
                            all_items.extend(sub)
                        except WebDAVError:
                            pass
            else:
                all_items.append(item)
        return all_items

    def _parse_propfind(self, xml_data, request_url):
        """解析PROPFIND返回的XML数据"""
        ns = {"d": "DAV:"}
        files = []

        try:
            root = ET.fromstring(xml_data)
        except ET.ParseError:
            return files

        req_path = unquote(request_url.rstrip("/"))

        for response in root.findall("{DAV:}response"):
            href_elem = response.find("{DAV:}href")
            if href_elem is None or not href_elem.text:
                continue

            raw_href = href_elem.text.strip()

            # 跳过请求的目录本身
            decoded_href = unquote(raw_href.rstrip("/"))
            if decoded_href == req_path or raw_href.rstrip("/") == request_url.rstrip("/"):
                continue

            propstat = response.find("{DAV:}propstat")
            if propstat is None:
                continue

            status_elem = propstat.find("{DAV:}status")
            if status_elem is not None and "200" not in status_elem.text:
                continue

            prop = propstat.find("{DAV:}prop")
            if prop is None:
                continue

            # 获取资源类型（判断是否为目录）
            res_type = prop.find("{DAV:}resourcetype")
            is_dir = False
            if res_type is not None:
                is_dir = res_type.find("{DAV:}collection") is not None

            # 获取最后修改时间
            lastmod_elem = prop.find("{DAV:}getlastmodified")
            mtime = None
            if lastmod_elem is not None and lastmod_elem.text:
                mtime = self._parse_http_date(lastmod_elem.text.strip())

            # 获取文件大小
            size_elem = prop.find("{DAV:}getcontentlength")
            size = 0
            if size_elem is not None and size_elem.text:
                try:
                    size = int(size_elem.text)
                except ValueError:
                    pass

            # 提取文件名
            name = unquote(raw_href.rstrip("/").split("/")[-1])
            if not name and not is_dir:
                continue

            files.append({
                "name": name,
                "path": raw_href,
                "raw_path": raw_href,
                "size": size,
                "mtime": mtime,
                "is_dir": is_dir
            })

        return files

    @staticmethod
    def _parse_http_date(date_str):
        """解析HTTP日期格式 (RFC 1123 / RFC 850 / asctime)"""
        formats = [
            "%a, %d %b %Y %H:%M:%S %Z",   # RFC 1123
            "%A, %d-%b-%y %H:%M:%S %Z",    # RFC 850
            "%a %b %d %H:%M:%S %Y",        # asctime
            "%a, %d %b %Y %H:%M:%S GMT",
        ]
        for fmt in formats:
            try:
                dt = datetime.strptime(date_str, fmt)
                return dt.replace(tzinfo=timezone.utc)
            except ValueError:
                continue
        return None

    def upload_file(self, local_path, remote_path, progress_cb=None):
        """上传文件到WebDAV服务器"""
        url = self._url(remote_path)
        try:
            file_size = os.path.getsize(local_path)
        except OSError as e:
            raise WebDAVError(f"无法读取本地文件: {e}")

        def data_generator():
            sent = 0
            with open(local_path, "rb") as f:
                while True:
                    chunk = f.read(131072)
                    if not chunk:
                        break
                    sent += len(chunk)
                    if progress_cb:
                        progress_cb(sent, file_size)
                    yield chunk

        try:
            resp = self.session.put(
                url, data=data_generator(),
                timeout=self.timeout
            )
        except Exception as e:
            raise WebDAVError(f"上传失败: {e}")

        if resp.status_code not in (200, 201, 204):
            raise WebDAVError(
                f"上传失败 (HTTP {resp.status_code}): "
                f"{resp.text[:200] if resp.text else '无详细信息'}"
            )
        return True

    def download_file(self, remote_path, local_path, progress_cb=None):
        """从WebDAV服务器下载文件"""
        url = self._url(remote_path)
        try:
            resp = self.session.get(url, stream=True, timeout=self.timeout)
        except Exception as e:
            raise WebDAVError(f"下载失败: {e}\nURL: {url}\n输入路径: {remote_path[:300]}")

        if resp.status_code != 200:
            msg = resp.text[:200] if resp.text else ""
            raise WebDAVError(
                f"下载失败 (HTTP {resp.status_code})\n"
                f"输入路径: {remote_path[:300]}\n"
                f"请求URL: {url}\n{msg}")

        total = int(resp.headers.get("content-length", 0))
        os.makedirs(os.path.dirname(local_path) if os.path.dirname(local_path) else ".", exist_ok=True)

        try:
            dl = 0
            with open(local_path, "wb") as f:
                for chunk in resp.iter_content(chunk_size=131072):
                    if chunk:
                        f.write(chunk)
                        dl += len(chunk)
                        if progress_cb:
                            progress_cb(dl, total if total else dl)
        except Exception as e:
            if os.path.exists(local_path):
                os.remove(local_path)
            raise WebDAVError(f"写入文件失败: {e}")
        return True

    def create_directory(self, path):
        """在WebDAV服务器上创建目录"""
        url = self._url(path)
        try:
            resp = self.session.request("MKCOL", url, timeout=self.timeout)
        except Exception as e:
            raise WebDAVError(f"创建目录失败: {e}")
        if resp.status_code not in (201, 200, 204, 405):
            raise WebDAVError(f"创建目录失败 (HTTP {resp.status_code})")
        return True

    def ensure_path(self, path):
        """确保远程路径存在（递归创建目录）"""
        segments = path.strip("/").split("/")
        current = ""
        for seg in segments:
            current = f"{current}/{seg}" if current else seg
            try:
                self.create_directory(current)
            except WebDAVError:
                pass
        return True

    def delete_file(self, path):
        """删除WebDAV上的文件"""
        url = self._url(path)
        try:
            resp = self.session.delete(url, timeout=self.timeout)
        except Exception as e:
            raise WebDAVError(f"删除失败: {e}")
        return resp.status_code in (200, 204, 404)
