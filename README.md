# Game Save Sync via WebDAV（游戏云存档管理器）

> 用 **WebDAV 协议**把自己的游戏存档同步到任意云盘 / 从云端恢复的 Windows 桌面小工具。
> 支持手动添加存档目录，也支持自动扫描 Steam 存档。

⚠️ **项目状态：半成品 · 功能原型（MVP）**

- 这是作者**个人自用、验证想法**的阶段性作品，**不是生产级软件**。
- 基本功能已可用，但代码里存在**多处已知 bug 与未完成项**（详见 [已知问题](#-已知问题与缺陷)）。
- 如果你想直接"用"它：请先读完已知问题，数据安全风险自担；**重要存档请先手动备份**。
- 欢迎 Fork / 提 Issue / 提 PR，把它打磨成真正可靠的工具。

---

## 目录

- [功能特性](#-功能特性)
- [环境要求](#-环境要求)
- [快速开始](#-快速开始)
- [配置说明](#-配置说明)
- [WebDAV 服务器要求](#-webdav-服务器要求)
- [架构说明](#-架构说明)
- [核心流程：比对与同步](#-核心流程比对与同步)
- [已知问题与缺陷](#-已知问题与缺陷)
- [未完成功能 / Roadmap](#-未完成功能--roadmap)
- [目录结构](#-目录结构)
- [License](#-license)

---

## ✨ 功能特性

已实现：

- **WebDAV 连接测试**：自动探测服务器是否声明支持 WebDAV 协议。
- **本地 ↔ 云端文件比对**：按「修改时间 + 文件大小」判定每个文件状态：
  - 本地较新 / 云端较新 / 一致 / 仅本地有 / 仅云端有
- **三种同步模式**：
  - 上传：本地较新的文件推到云端
  - 下载：云端较新的文件拉到本地
  - 智能同步：双向按时间合并（本地较新→上传，云端较新→下载）
- **批量同步**：一次把勾选的多个游戏全部智能同步。
- **Steam 存档自动扫描**（仅 Windows）：
  - 从注册表定位 Steam 安装路径
  - 解析 `libraryfolders.vdf` 识别多个游戏库
  - 扫描 `userdata/<uid>/<appid>/remote` 存档目录
  - 解析 `appmanifest_*.acf` 显示真实游戏名
- **主题**：跟随系统 / 浅色 / 深色。
- **窗口大小记忆**：关闭时自动保存。

未实现（明确不做 / 待做）：

- 不提供 WebDAV 服务器本身，只做同步客户端。
- 不做存档内容合并（见 [Roadmap](#-未完成功能--roadmap)）。

---

## 🔧 环境要求

| 项目 | 要求 |
|------|------|
| 操作系统 | **仅 Windows**（`steam_scan.py` 依赖 `winreg` 注册表 API） |
| Python | 3.8+（开发环境 3.10 / 3.13 均可用） |
| 依赖 | `customtkinter>=5.2.0`、`requests>=2.28.0`、`urllib3>=1.26.0` |

> 无 `requirements.txt` 之外的隐藏依赖，标准 `pip` 即可。

---

## 🚀 快速开始

### 从源码运行

```bash
pip install -r requirements.txt
python main.py
```

### 打包为 exe

```bash
# 一键打包（等价于下方 PyInstaller 命令）
build.bat

# 或手动执行
pyinstaller --onefile --windowed --name "GameCloudSave" \
    --add-data "config.py;." --add-data "webdav.py;." \
    --add-data "sync.py;." --add-data "steam_scan.py;." \
    --collect-all customtkinter --clean main.py
```

产物在 `dist/GameCloudSave.exe`。把 `config.json` 放在 exe 同目录即可多电脑共用同一份配置。

> 仓库里历史遗留了 4 个 `.spec` 文件与多个命名不一致的 exe，**当前有效路径是 `build.bat` + `GameCloudSave.spec`**，其余为迭代打包遗留（见已知问题 #11）。

### 使用步骤

1. 顶部填写 **WebDAV 服务器地址 / 用户名 / 密码 / 远程存档路径**，点「测试连接」。
2. 左侧「+ 添加游戏」手动添加存档目录，或「🔍 扫描Steam」自动导入 Steam 游戏。
3. 选中游戏 →「🔄 刷新比对」查看文件差异 → 勾选要同步的文件 → 上传 / 下载 / 智能同步。
4. 或直接「📦 批量同步全部游戏」。

---

## ⚙️ 配置说明

配置文件 `config.json` 与程序（或脚本）**同一目录**，由 `config.py` 读写。示例结构：

```json
{
  "webdav": {
    "url": "https://dav.example.com/",
    "username": "your_username",
    "password": "your_password",
    "remote_path": "/game_saves",
    "verify_ssl": true
  },
  "games": [
    {
      "name": "示例游戏",
      "local_path": "D:/Games/Save",
      "game_type": "manual",
      "last_sync_upload": null,
      "last_sync_download": null
    }
  ],
  "theme": "system",
  "window": { "width": 1100, "height": 700 }
}
```

- `webdav.verify_ssl`：是否校验 SSL 证书。**GUI 尚未暴露此开关**，自签名证书服务器需手动改这里。
- `game_type`：`manual`（手动添加）或 `steam`（Steam 扫描导入）。Steam 游戏的 `local_path` 会在运行时通过 `resolve_steam_save_path()` 动态解析。
- ⚠️ **密码为明文存储**，不加密（见已知问题 #6）。

---

## 🌐 WebDAV 服务器要求

客户端使用标准 WebDAV 方法：

| 方法 | 用途 |
|------|------|
| `OPTIONS` | 连接测试，探测 `DAV` 响应头 |
| `PROPFIND` | 列出目录 / 递归列出（`Depth: infinity`） |
| `MKCOL` | 创建目录 |
| `PUT` / `GET` | 上传 / 下载 |
| `DELETE` | 删除（当前 GUI 未用到） |

- 优先使用 `Depth: infinity` 一次拉取整棵树；服务器不支持时自动降级为逐层递归列目录（`_recursive_list`）。
- 面向 Nextcloud / 坚果云类 WebDAV 设计，**未做全量服务器兼容性测试**（见已知问题 #3）。
- 建议：先用「测试连接」确认服务器可用，再同步真实存档。

---

## 🏗 架构说明

```
main.py        customtkinter GUI 入口：界面、事件、线程调度（网络操作均放后台线程）
config.py      配置管理：config.json 的读写 + 深合并 + Steam 路径动态解析
webdav.py      WebDAV 客户端：PROPFIND/PUT/GET/MKCOL/DELETE + XML 解析 + 递归降级
sync.py        同步引擎：本地/远程扫描、mtime+size 比对、上传/下载/智能同步编排
steam_scan.py  Steam 存档发现：注册表定位 + vdf/acf 解析 + userdata 扫描（仅 Windows）
```

模块职责清晰、单向依赖：`main → config / webdav / sync / steam_scan`，`sync → webdav`。无循环依赖，理论上可脱离 GUI 单独复用 `webdav.py` + `sync.py` 做命令行同步。

---

## 🔄 核心流程：比对与同步

**比对（`SyncManager.compare`）**

1. **扫描本地**：`Path.rglob("*")` 全量遍历，记录每个文件的 mtime 与 size。
2. **扫描远程**：`PROPFIND Depth:infinity`，不支持则递归降级；剥离 base_url / base_path 前缀得到相对路径。
3. **合并对比**：对「本地 ∪ 远程」的每个文件：
   - 两侧都存在 → 比较 mtime：本地新→`本地较新`，云端新→`云端较新`，相等→`一致`
   - 仅本地 → `仅本地有`（待上传）；仅远程 → `仅云端有`（待下载）
   - 目录同样参与比对（用于创建/创建空目录）
4. 输出 `SyncResult` 列表 + 统计信息（各状态计数）。

**同步（`upload_files` / `download_files` / `smart_sync`）**

- 只处理「勾选 + 建议动作匹配」的文件。
- 目录：上传时 `ensure_path` 远程建目录；下载时本地 `makedirs`。
- 文件：`PUT` / 流式 `GET`，带 chunk 级进度回调（131072 字节/块）。

> ⚠️ 判定只依赖 **mtime + size**，不做内容哈希校验 —— 这是当前最大的可靠性短板，见已知问题 #1。

---

## 🐞 已知问题与缺陷

> 以下基于对当前源码的审查逐条列出，按严重度排序。**这也是本仓库"半成品"定位的具体体现。**

### 严重（影响数据可靠性）

1. **同步判定只看 mtime + size，无内容哈希校验**
   时间戳精度不足（秒级）、服务器与本地时钟不一致、或同秒内两侧都被修改时，可能误判为「一致」而**漏同步**。快速连续写入的文件可能被跳过。→ 建议加 MD5/xxhash 复核。

2. **无重试、无断点续传**
   大文件上传中途网络抖动失败，只能整个文件重传。`requests` 层的 `timeout=30s` 对大文件可能偏紧。

3. **WebDAV 兼容性未系统测试**
   `_parse_propfind` 与路径剥离逻辑对服务器返回的 href 形态（绝对 URL / 绝对路径 / 相对路径）、`Depth:infinity` 支持、`MKCOL` 语义差异敏感，**存在边界 bug 风险**（例如目录自身被当成条目、子目录前缀剥除错误）。目前只在自用服务器上跑通过。

4. **`webdav.ensure_path` 静默吞错**
   ```python
   except WebDAVError:
       pass
   ```
   目录真实创建失败时会被吞掉，后续操作以更令人困惑的错误呈现，排障困难。

5. **Steam 扫描只覆盖一种存档结构**
   仅识别 `userdata/<uid>/<appid>/remote`。存档在「我的文档」/ 游戏自带目录下的游戏扫不到；`appmanifest` 与 `libraryfolders.vdf` 均为正则硬解析，遇到格式变体可能漏名。

6. **配置明文存储密码**
   `config.json` 含 WebDAV 密码，不加密。放在 exe 同目录方便多电脑共享，但任何能读该文件的人都能拿到明文密码。

### 轻微（体验 / 结构）

7. **`main.py` 占位输入框重复配置**：`PlaceholderEntry._on_focus_in` 中 `self.configure(show=...)` 被调用两次（无功能影响）。
8. **GUI 未暴露 SSL 开关**：`verify_ssl` 只存在于 `config.json`，自签名证书服务器只能手动改配置。
9. **同步无暂停 / 取消**：批量同步一旦开始只能等结束。
10. **单文件内进度未接入 UI**：`file_progress_cb` 未从 GUI 传入，大文件上传时只能看到整体进度。
11. **打包产物混乱**：仓库里有 4 个 `.spec`（`GCS` / `GameCloudSave` / `_New` / `_Opt`）和 3 个命名不一致的 exe（`GCS.exe` / `GameCloudSave.exe` / `GameCloudSave2.exe`），是迭代打包遗留。旧 spec（`_New` / `_Opt`）漏了 `steam_scan.py`，用它们打包 Steam 扫描会失败。
12. **远程路径构造偏脆**：`_make_remote_path` 逻辑复杂，依赖对 `raw_href` 前缀的精确剥除，`raw_href` 与 `remote_dir` 前缀不一致时可能生成错误的远程路径。

---

## 🗺 未完成功能 / Roadmap

- [ ] **内容哈希校验**（MD5 / xxhash）补充或替代 mtime 判定
- [ ] **同步冲突解决**：两侧同时修改时的合并 / 版本化处理
- [ ] **重试与断点续传**
- [ ] 单文件级进度、同步暂停 / 取消
- [ ] GUI 暴露 SSL 开关、支持导入自签证书
- [ ] **WebDAV 服务器兼容性矩阵**（Nextcloud / 坚果云 / OwnCloud / 群晖 / rclone 等）实测
- [ ] Steam 存档结构扩展（更多存档位置）
- [ ] 配置文件密码加密（Windows DPAPI）
- [ ] 收敛打包流程：删除旧 spec，统一发布脚本
- [ ] 自动同步 / 开机自启 / 系统托盘
- [ ] 同步排除规则（类似 `.gitignore`）

---

## 📁 目录结构

```
gamewebdav/
├── main.py            # GUI 入口（customtkinter）
├── config.py          # 配置管理
├── webdav.py          # WebDAV 客户端
├── sync.py            # 同步引擎
├── steam_scan.py      # Steam 存档扫描（仅 Windows）
├── requirements.txt   # Python 依赖
├── build.bat          # 一键打包脚本
├── GameCloudSave.spec # PyInstaller 配置（当前有效）
├── README.md
├── LICENSE            # MIT
└── .gitignore
```

> 仓库中**不包含** `dist/`、`build/`、`config.json`、`debug.log` 等构建产物与本地配置（均已 gitignore）——`config.json` 含明文凭据，请勿提交。

---

## 📄 License

[MIT](LICENSE) © 2026 zdyloves
