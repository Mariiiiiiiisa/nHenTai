# nHenTai

这是一个nhentai下载器，通过 nhentai 官方 API  拉取API账号的收藏列表并以zip文件形式批量下载本子的命令行脚本，本项目依据官方API文档严格限速，请勿修改等待时长，否则会出发429报错，严重可能封号。支持分页循环拉取、本地 **mongita**（内嵌文件数据库，无需安装 MongoDB 服务）或远程 **MongoDB** 存储记录、请求限流与指数退避重试、下载成功后可选删除收藏，以及可选的 mongita → MongoDB 数据迁移。

> 本项目另有一个 可视化界面版本（`nHentai`，发布于releases中，有需要可以自行下载`），核心下载与重试逻辑与本项目保持一致。

---

## 1. 目录与文件说明

| 文件                    | 作用                                                                                                                         |
| --------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| `core.py`             | 主入口。`RequestWithApi` 封装收藏列表读取、下载地址解析、删除收藏；负责限流、429 / 网络异常重试和主流程调度。                                                         |
| `download_model.py`   | `Downloader` 流式下载 zip 到 `.part` 临时文件，完成后原子替换为正式文件；含 429 退避、断流清理和文件名清洗。                                                     |
| `database_model.py`   | `ConnectMongoDB` 封装记录读写：按 `status`（`uncompleted` / `complete`）筛选、存储、更新；含可选的 `migrate_from_mongita` 迁移方法；**直接运行本文件即可执行迁移**。 |
| `settings.py`         | `load_settings()` 读取并校验 `config.cfg`（自动按本文件所在目录定位配置）。                                                                      |
| `exceptions_model.py` | 自定义异常体系：所有业务异常均继承自 `NhentaiError`。                                                                                         |
| `config.cfg`          | 配置文件。                                                                                                                      |
| `requirements.txt`    | Python 第三方依赖清单。                                                                                                            |
| `mongo_data/`         | 默认本地存储目录（mongita 数据文件），首次运行自动创建。                                                                                           |

---

## 2. 环境与安装

- 推荐 Python **3.10+**（已在 Python 3.10.11 下验证通过）。
- 默认使用本地 mongita 时，**不需要**安装 MongoDB 数据库服务；只有当你填写了 `[database] mongoclient` 连接外部 MongoDB 时才需要对应服务可用。

```bash
# 在项目根目录打开终端
python -m venv .venv
# Windows PowerShell:
.\.venv\Scripts\Activate.ps1
# Linux / macOS:
# source .venv/bin/activate

python -m pip install -r requirements.txt
```

---

## 3. 配置说明（`config.cfg`）（必读！！！）

完整结构如下：

```ini
[api]
key = 你的APIKey

[download]
path = F://comic

[requests]
mail = 你的邮箱地址
; 是否启用删除收藏，1表示启用，0表示禁用
switch = 1

[database]
; 选填 本地数据库：'mongodb://localhost:27017/'
mongoclient =
; 选填：是否把本地 mongita(mongo_data) 数据迁移到 MongoDB（1 启用，0 禁用；仅 mongoclient 非空时生效）
migrate = 0
```

| 配置项                      | 必填  | 说明                                                                                                         |
| ------------------------ | --- | ---------------------------------------------------------------------------------------------------------- |
| `[api] key`              | 是   | nhentai 账号的 API Key，请求头以 `Authorization: Key <key>` 发送。不能为空。                                               |
| `[download] path`        | 是   | zip 下载保存目录，不存在时自动创建。Windows 下可用 `F:/comic` 或 `F://comic` 写法。                                               |
| `[requests] mail`        | 是   | 填入邮箱，程序会拼入请求头 `User-Agent: Myspider/0.1.0/<mail>`，邮箱可以随意填，假的都可以，但是不能为空。                                    |
| `[requests] switch`      | 是   | 只能是 `1` 或 `0`。`1`：下载成功后删除远端收藏；`0`：保留远端收藏，仅把本地数据库记录标记为 `complete`。建议开启删除，否则收藏数量多了会拉低下载效率。                   |
| `[database] mongoclient` | 否   | 留空使用本地 mongita；填写 MongoDB 连接串（如 `mongodb://localhost:27017/`）则连接 MongoDB。如果没有mongoDB不要填写此字段。               |
| `[database] migrate`     | 否   | 默认 `0`。为 `1` 且 `mongoclient` 非空时，每次创建数据库连接会自动把本地 mongita 数据幂等同步到 MongoDB。如果有mongoDB数据库，可以将临时数据库文件导入到数据库当中。 |

---

## 4. 运行方式

**强烈建议在项目根目录（`core.py` 所在目录）作为当前工作目录运行：**

```bash
cd /d F:\vscode\code\nHenTai
python core.py
```

**为什么建议切到项目根目录再运行？**

- `settings.py` 已按模块自身路径定位 `config.cfg`，所以从哪个目录运行都能找到配置；
- 但 `database_model.py` 中的本地数据目录参数为相对路径 `'mongo_data'`，它按**当前工作目录**解析。如果在其它目录执行 `python F:\vscode\code\nHenTai\core.py`，mongita 会在你所在的当前目录下新建一份 `mongo_data`，导致读不到原来的本地记录（`migrate_from_mongita` 的默认源目录同理）。

运行过程可用 `Ctrl+C` 中断（会打印“用户中断，程序退出”并结束，已写入数据库的记录不会丢失）。程序内部也会捕获预期外异常并打印完整堆栈，不会把失败漫画错误标记为已完成。

---

## 5. 工作流程与重试策略

### 5.1 主流程

1. 创建 `RequestWithApi` 与 `ConnectMongoDB`（若配置了 `migrate=1` 且 `mongoclient` 非空，连接建立时先执行一次 mongita → MongoDB 同步）。
2. **分页循环同步收藏**：从 `page=1` 请求 `/api/v2/favorites`，每页写入数据库（已存在的 `id` 自动跳过，不覆盖原记录）；当 `page >= num_pages` 或本页 `result` 为空时停止翻页。
3. 从数据库取出所有 `status == 'uncompleted'` 的记录依次处理：
   - 调用 `call_download` 解析 zip 下载链接并下载；
   - 下载成功后调用 `delete_favorite` 按 `switch` 决定是否删除远端收藏；
   - 删除成功（或 `switch=0` 未启用删除）后，调用 `update_data` 将该记录状态更新为 `complete`。
4. 若某条记录下载成功但**删除收藏失败**：状态保持 `uncompleted` 并记录错误日志，同时加入本轮的待补删列表；本轮主循环结束后会**集中补删一次**（只重试删除收藏，**不重复下载 zip**）。补删仍失败则保留 `uncompleted` 到下次运行。

### 5.2 限流、重试与失败处理

| 环节                    | 行为                                                                                                                                                |
| --------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------- |
| API 请求限流              | GET（收藏列表）与 POST（解析下载地址）均先经过 `wait_for_interval()`，请求间隔至少 31 秒。DELETE（删除收藏）**不额外等待**，紧跟在 zip 下载完成后执行，避免在下载间隔之外再拉长单部耗时。                             |
| 收藏列表 429 限流           | 单次页面请求最多重试 5 次，采用指数退避（`3 ** attempt + 随机 3~5 秒`，且受 31 秒最小间隔约束），仍失败抛 `RequestsError`。                                                              |
| 下载地址 POST 失败          | 网络异常、HTTP 4xx/5xx、JSON 解析失败 / 缺 `url` 键均在内层有限重试，单次调用 POST 总尝试不超过 4 次。                                                                             |
| zip 文件下载失败            | 初始连接超时（`timeout=(10, 60)`）、HTTP 500 等异常以及流式读取断流（如 `ChunkedEncodingError`）都会被捕获并交由外层统一重试；写盘前使用 `.part` 临时文件，失败时清理残留 `.part`，成功后 `os.replace` 原子替换。 |
| zip 下载遇到 429          | `Downloader` 内部先做最多 3 次退避重试（重试前关闭旧流式响应连接），耗尽后抛 `DownloadError` 交给外层。                                                                              |
| `call_download` 总重试预算 | 外层最多重试 3 次（含首次共最多 4 轮完整尝试），指数退避 `3 ** retries + 随机 3~5 秒`。最终成功返回 `True`，耗尽返回 `False` 并在 `last_error` 中记录具体原因。                                     |
| 删除收藏重试                | 正常成功路径不 sleep；仅在 429 或网络异常时最多重试 3 次（首次 + 3 次重试共最多 4 次请求，按指数退避等待）；最终失败抛 `FavoriteError`，不影响后续其它漫画继续处理。                                             |

> **关于同一文件名 zip**：目标文件名取自日文标题（无则取英文标题），会清理 Windows 非法字符与控制字符、处理保留设备名（如 `CON`）并截断至 150 字符。如果本地已存在同名文件，当前实现仍会重新下载并覆盖（若需要断点跳过已有文件，可自行按路径判断扩展）。

---

## 6. 数据存储位置与迁移到 MongoDB

### 6.1 mongita 数据存储在哪里

- 默认存储在 **`mongo_data/` 目录下**（相对于运行脚本时的当前工作目录，按第 4 节建议在项目根目录运行，即为 `项目根目录/mongo_data/`）。
- mongita 是内嵌文件型数据库，数据直接以文件形式保存在该目录中，不需要本地运行 MongoDB 服务。
- 数据库名与集合名均为 **`nHenTai`**。

### 6.2 可选迁移方法（在 `database_model` 模块下）

`database_model.ConnectMongoDB` 提供方法：

```python
migrate_from_mongita(source_path='mongo_data') -> int
```

- 仅当当前客户端是 `pymongo.MongoClient`（即配置了 `mongoclient`）且源 `mongo_data` 目录存在时执行，否则记录日志并返回 `0`。
- 迁移时去掉 mongita 自身的 `_id`，按业务字段 `id` 执行 `replace_one({'id': ...}, data, upsert=True)`。
  - **幂等、可重复执行**：不会在 MongoDB 里产生重复记录；
  - MongoDB 中不需要预先手动建库建表，首次写入会自动创建 `nHenTai` 数据库和 `nHenTai` 集合。
- 返回成功同步的记录条数；迁移过程出错会抛出 `MongoDBError`。

**方式一：直接运行 `database_model.py`（无需写代码，推荐）**

1. 在 `config.cfg` 填好 `[database] mongoclient`（如 `mongodb://localhost:27017/`）。`migrate` 填 `0` 或 `1` 均可，都会且只会执行一次迁移。
2. 在命令行直接执行（也可在 IDE 中直接运行该文件）：
   
   ```bash
   python database_model.py
   ```
3. 终端会直接打印迁移进度和结果（如 `数据迁移流程结束：本次共同步 N 条`）。
   - 源目录固定取 `database_model.py` 所在目录下的 `mongo_data`（绝对路径），从其它工作目录运行也能找到本地数据；
   - 若 `mongoclient` 留空（仍是本地 mongita 模式），脚本会提示原因并以退出码 `1` 结束，不会误写本地库；
   - 迁移同样按 `id` 覆盖写入（幂等），重复执行不会产生重复数据。

**方式二：通过配置在启动 `core.py` 时自动迁移**

1. 在 `config.cfg` 填好 `[database] mongoclient`，把 `migrate` 设为 `1`。
2. 启动一次 `core.py`，启动阶段即完成迁移（日志会打印 `mongita -> MongoDB 迁移完成`）。
3. **迁移完成后建议把 `migrate` 改回 `0`**：因为该方法是用本地记录**覆盖** MongoDB 同 `id` 记录（含 `status`），如果之后两边状态不一致，每次启动都覆盖可能把 MongoDB 中更新的状态回写成旧的。

**方式三：在代码中按需手动调用（不开启启动自动迁移）**

保持 `migrate = 0`，在 Python 中执行：

```python
from core import RequestWithApi
from database_model import ConnectMongoDB

spider = RequestWithApi()
conn = ConnectMongoDB(spider)      # config.cfg 里 mongoclient 需已填好
count = conn.migrate_from_mongita('mongo_data')
print('共同步条数：', count)
```

---

## 7. 常见问题

- **一直遇到 429**：程序已对 429 做退避并强制 31 秒间隔，但如果短时间内用其它客户端高频访问同一账号，仍可能持续限流。遇到连续 429 导致补删失败时，记录会安全保留为 `uncompleted`，等限流解除后再运行即可。
- **数据库更新失败**：`update_data` 单独捕获并打印“数据库状态更新失败”，不会误报为“收藏删除失败”；请检查 MongoDB 服务是否在线或本地磁盘权限。
- **下载目录权限或磁盘空间不足**：写盘失败会转为 `DownloadError` 并自动清理 `.part` 文件，不会留下看似完整的半截 zip。
- **配套 GUI 版本**：可视化版本（`nHentai`）直接编辑同结构配置并提供任务暂停 / 终止、数据迁移页和批量解压页。
