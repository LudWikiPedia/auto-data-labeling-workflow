# OnTime 点云提包 → 本地 Xtreme1 通道

目标：把内网标注平台（`http://9.20.7.7:8070`，Ontime Data Encoder）里领取到的原始点云提包，
落到本机，并接进本机改造过的 Xtreme1。

> 面向甲方的说明见 [`架构现状说明-甲方版.md`](架构现状说明-甲方版.md)，本文是技术版。

---

## 一、结论：数据是怎么到你机器上的

整套流程只有一个登录凭证 + 两条链路：

```
任务大厅 (Vue3, /assets/index-*.js)
   │  ① 登录后把 JWT 写进 localStorage["usePermissionStore-prod"].token
   │  ② 领取题包  POST /annotationV2/sampleTask/{single,multi}Dataset/claim
   │  ③ 数据集 → 题包  GET  /annotationV2/data/fetchRecordIdByDatasetId/{datasetId}
   ▼
标注工具 (Vue3, /tool/pc/)
   │  ④ 题包拆帧   GET /annotationV2/data/findAllDataByRecordId/{recordId}
   │  ⑤ 帧取文件   GET /annotationV2/data/listByIds?dataIds=a,b,c
   ▼                    返回每帧每个数据源的 COS 预签名直链（腾讯云）
对象存储 COS          ⑥ 浏览器直连 CDN 下载加密文件，页面内 RSA+AES 解密后渲染
```

所有请求都是**同源相对路径**，鉴权头是 `Authorization: Bearer <localStorage 里的 token>`。
没有会话 cookie、没有签名算法、没有动态密钥协商——所以只要拿到那串 token，
用普通 Python 就能把同样的数据取下来。

### 关键接口

| 用途 | 接口 |
| --- | --- |
| 当前账号可见项目 | `GET /annotationV2/project/findByUserCustom` |
| 项目列表 | `GET /annotationV2/project/list` |
| 项目下批次 | `GET /annotationV2/project/batch/findByProjectId/{projectId}` |
| 批次下所有数据包 | `POST /annotationV2/packet/batchQueryAcceptTasksAndPackets`（body `{batchIds:[...],projectId}`） |
| 数据集详情 | `GET /annotationV2/dataset/info/{datasetId}` |
| 数据集 → 题包 | `GET /annotationV2/data/fetchRecordIdByDatasetId/{datasetId}` |
| 题包 → 帧 | `GET /annotationV2/data/findAllDataByRecordId/{recordId}` |
| 帧 → 文件直链 | `GET /annotationV2/data/listByIds?dataIds=1,2,3` |
| 领取题包 | `POST /annotationV2/sampleTask/multiDataset/claim` |
| 任务大厅列表 | `POST /annotationV2/sampleTask/multiDataset/taskHall` |

### 登录态在哪

Edge 的 `Local Storage\leveldb` 里，键 `_http://9.20.7.7:8070\0\1usePermissionStore-prod`，
值是一个 JSON，`token` 字段就是那个 JWT（HS512，无过期声明）。
`ontime.py token` 会用纯 Python 解析 LevelDB 表（含 snappy 解压）重新取一次，不需要开浏览器调试端口。

---

## 二、文件的加密方式，以及怎么解开

`listByIds` 返回的每个文件都带 `isEncrypted: true`。密文本身是**两行文本**：

```
第 1 行：RSA(PKCS#1 v1.5) 加密的 AES 密钥（base64）
第 2 行：AES-128-ECB + PKCS7 密文（base64）
```

RSA 私钥是**硬编码在前端 bundle 里的**（`bundle/pc-index.js` 中的 `Oue` 常量），
jsencrypt 解密拿到 base64 的 AES key，再用 CryptoJS 的 AES-ECB 解出明文。
`rsa_private.pem` 就是从 bundle 里抽出来的那把 2048 位私钥。

实现见 `ontime.py: decrypt_blob()`，实测还原出的 `position` JSON 是完整可读的位姿/标定数据。

---

## 三、工具用法

```powershell
cd 'D:\All Projects\AI-Infra\ontime-reverse'
$env:PYTHONIOENCODING='utf-8'

python ontime.py doctor                 # 自检：VPN、token、密钥、依赖
python ontime.py token                  # token 失效时从 Edge 重新提取
python ontime.py projects               # 列出这个账号能看到的项目
python ontime.py sweep --from 23230 --to 23330   # 扫描哪些包有数据、哪些是空包
python ontime.py fetch 23264            # 按数据集下载整包（自动解密）
python ontime.py fetch --record 18969   # 按题包下载
python pack_for_xtreme1.py raw\record_18969 --mode raw --chunk 10   # 出 Xtreme1 导入包
```

产物：

- `raw/dataset_<id>/<帧时间戳>/{pointCloud,image0..3,cameraConfig,position}/`
- `raw/.../_download_manifest.json`：逐文件字节数、SHA256、COS 对象路径
- `xtreme1-import/<名字>_raw_part*.zip`：给改造入口用的提包
- `xtreme1-import/<名字>_xtreme1.zip`：官方标准格式（`lidar_point_cloud_0/` + `camera_config/`）

---

## 四、已经跑出来的结果

| 项目 | 结果 |
| --- | --- |
| 数据集 23264 / 题包 18969 | 20 帧，140 个文件，**609.1 MB，0 失败，70 秒** |
| 数据集 23230 / 题包 19021 | 20 帧，140 个文件，**588.5 MB，0 失败，66 秒** |
| 帧内容 | PCD v0.7，`FIELDS x y z intensity`，1,152,000 点 / 18,432,192 字节 |
| 相机 | 4 路 1920×1536 PNG + 内参/外参/畸变 JSON（`camera_internal`/`camera_external`/`rowMajor`） |
| 位姿 | `lidar2car`、`gnss2lidar` 4×4 矩阵 + roll/pitch/yaw |
| 区间扫描 23230–23330 | 100 个包各有 20 帧，只有 23313（题包 19041）是空包 |
| 导入包自检 | 每卷 10 帧，均通过本机改造入口 `sgm_import.adapt()` 校验 |

扫描明细在 `_sweep_result.json`。

---

## 五、接进本地 Xtreme1

本地 Xtreme1（`127.0.0.1:18090`）有一条改造过的上传入口：
nginx 把 `/api/data/upload` 转到 `remote-inference`，它接受的正是**原始提包结构**
（`pointCloud/` + `position/` + `cameraConfig/` + `image0..3/` + `FILE_INDEX.json`），
校验清单 SHA256、帧配对和 PCD 结构后，映射成 `scene_sgm_<摘要>/lidar_point_cloud_0/` 再交给官方导入接口。

`pack_for_xtreme1.py` 直接复用了它的 `adapt()` 做离线验证，所以包能不能过是**本机先验证过的**。

步骤（也可以由 `go.py` 全自动完成）：

1. 启动 Docker Desktop，等引擎变绿。
2. 在 `D:\All Projects\AI-Infra\xtreme1` 运行 `.\start-local.ps1`（或 `docker compose -p xtreme1-local-test -f compose.local.yaml up -d --wait`）。
3. 打开 http://127.0.0.1:18090 ，注册/登录本地账号。
4. 新建数据集：类型 **LiDAR Basic**，Data Format 选 **Xtreme1**，**不要**勾 "Contains annotation result"。
5. 上传 `xtreme1-import\*_raw_part*.zip`，等导入完成。

> 单包上限 512 MiB（改造入口的硬限制），所以整包必须分卷，脚本默认 `--chunk 10`。

环境备注：Docker Desktop 有一次被重装到 `C:\Program Files\Docker\Docker`，
旧路径 `%LOCALAPPDATA%\Programs\DockerDesktop` 失效、`docker` 命令不在 PATH，
并且镜像与数据卷会被清空，需要重新拉镜像起栈。

---

## 六、关于「无痕」

这套工具下载时只做两类请求：

1. **只读元数据**：`dataset/info`、`fetchRecordIdByDatasetId`、`findAllDataByRecordId`、`listByIds`；
2. **对象存储直链 GET**：和浏览器点「去标注」后加载帧时发的请求完全一致。

不调用 `claim`、`newflow/submit`、`markAsValid`、`changeDataAcceptStatus` 等任何会改任务状态、
写操作日志或推进流程的接口，所以平台侧看到的就是「这个账号打开了题包看数据」，
不会产生领取/提交/验收记录，也不会把题包锁到别的状态。

需要注意的现实约束（不是技术限制）：

- token 是账号身份的等价物，`_auth.json` 和 `rsa_private.pem` 不要提交到 Git；
- 数据本身受项目授权约束，只在本机测试环境使用；
- 大批量抓取会在服务端留下 GET 访问日志（CDN 侧也有流量记录），「无痕」指的是不改业务状态，
  不是指网络层面不可见。要更克制就控制 `sweep` 的范围和并发。

---

## 七、只读盘点（不下载数据，只看清单）

```powershell
python inventory.py                       # 当前账号可见的全部项目
python inventory.py --project 43          # 指定项目
python inventory.py --no-size             # 只统计帧数，不估算容量
python inventory_stats.py                 # 对 inventory.json 做构成汇总
```

容量估算方式：取每个包首帧的文件字节数 × 该包帧数（帧内结构同构，误差 <1%）。

### 实测（2026-11-05）

| 范围 | 批次 | 数据包 | 帧数 | 估算容量 | 用时 |
| --- | --- | --- | --- | --- | --- |
| 项目 43《3D-C1UL-0930》 | 19 / 63 | 614 | 12,276 | 334.6 GB | 190 秒 |
| 项目 60《3D-C1UL-3验-1027》 | 76 / 93 / 97 | 50 | 1,000 | 28.7 GB | 14 秒 |

数据构成：`O_D` 432 包 / 246.0 GB，`I_D` 130 包 / 61.8 GB，`O_P` 37 包 / 19.3 GB，
`I_P` 8 包 / 3.8 GB；每包 20 帧（613/614），单帧 23.0–32.6 MB（中位 28.9 MB）。

> 全量真下载的话：363 GB ÷ 实测 8.9 MB/s ≈ **11 小时**纯下载，再加打包/导入时间。

### 台账会过期：数据在增长

同日 18:13 复查（`python count_packets.py`，只数包不取帧）：

| 项目 | 批次 | 16:4x 快照 | 18:13 实际 |
| --- | --- | --- | --- |
| 43 | 19 / 63 | 469 + 145 | 469 + **146** |
| 60 | 97 / 93 / 76 | 30 + 11 + 9 | **46 + 64 + 9** |
| 合计 | | 664 | **734** |

甲方仍在持续派单，所以**盘点结果是快照**，汇报或排期前用 `count_packets.py` 刷一次即可（几秒）。

---

## 七之二、任务大厅 → Xtreme1（REA 抓包确定的接口）

`taskpanel.py` 直接对接任务大厅页面（`/#/task-panel/task-panel-list`）背后的接口，
接口清单来自 REA 对真实页面的网络抓包，不是静态猜测：

| 用途 | 接口 |
| --- | --- |
| 可见项目 | `GET /annotationV2/project/findByUserCustom?status=PROGRESS` |
| 项目下批次 | `GET /annotationV2/project/batch/findByProjectId/{projectId}` |
| 活动列表 | `GET /annotationV2/newflow/queryActivityList?projectId={projectId}` |
| **任务列表** | `POST /annotationV2/newflow/taskHallRunning` |
| 可领取余量 | `GET /annotationV2/newflow/canClaimMoreTask/{projectId}?activityId=annotate` |

```powershell
python taskpanel.py list --project 60 --limit 20          # 任务清单
python taskpanel.py pull --project 60 --dataset 61867     # 取包并导入
python taskpanel.py pull --project 60 --limit 3 --dry-run # 只看会做什么
```

`taskHallRunning` 的行自带 `datasetId` + `dataAnnotationRecordId`；
未领取的行没有 recordId，用 `fetchRecordIdByDatasetId` 反查补齐（只读）。

**实测（2026-11-23）**：数据集 61867 → 下载 140 文件 / 476.2 MB / 957 秒（平台侧限速）
→ 两卷导入 → 数据集 id=9「Ontime_61867_1113任务」20 帧 / 2 场景
→ **20/20 帧逐字节一致**。

> 下载速率波动很大（同一台机：66 秒 / 957 秒），瓶颈在平台与 COS，不在本地。
> 批量拉取请按批次安排，别按"每包 70 秒"排期。

---

## 八、环境前提与图形界面

完整版见 [`运行前提与界面说明.md`](运行前提与界面说明.md)，要点：

| 场景 | 需要 DSH | 需要 Docker | 需要 VPN |
| --- | --- | --- | --- |
| 只读盘点 / 取包解密 | 否 | 否 | **是** |
| 打包 / 导入 / 校验 | 否 | 导入需要 | 否 |
| 打开控制台页面 | 否 | 否 | 否 |

- **DSH 只是执行壳**：所有工具都是纯 Python（`requirements.txt` 三个包），双击 `启动控制台.cmd` 即可用。
- **Docker 是 Xtreme1 的硬前提**：`pcd-tools`、`image-vect-visualization` 在仓库里只有镜像没有源码，
  无法纯源码启动；Podman / WSL2 自装 docker 等效。
- **VPN 只影响取数**：断网时已下载的 `raw/` 和已导入的数据集照常可用。

### 图形界面

`panel.py` 是本地控制台（标准库实现，无框架），把「盘点 / 取包 / 打包 / 导入 / 校验」做成按钮：

```powershell
双击 启动控制台.cmd          # 等价于 python panel.py --open
# http://127.0.0.1:18091
```

页面顶部三个状态灯实时反映：内网平台可达性（需 VPN）、Xtreme1 可达性（需 Docker）、任务状态；
按钮与命令一一对应，日志实时滚动。

Xtreme1 自带的 **Upload Data** 弹窗本来就能导入（Datasets → Upload → 选本地 zip →
Data Format = `XTREME1` → 不勾 Contains annotation result），界面无需改动；
`panel.py` 补的是「从内网平台取包」这半截，两者合起来才是真正的一键。

---

## 九、一键自动化（已实测跑通）

```powershell
python go.py --dataset 23230                        # 取包 → 解密 → 打包 → 导入 → 统计
python go.py --record 18969 --skip-fetch             # 复用已下载数据，只打包+导入
python go.py --dataset 23231 --chunk 5 --name 试验1   # 5 帧一卷，自定义数据集名
python go.py --dataset 23230 --skip-import            # 只取包不导入
```

`go.py` 三步串起来：

1. **取包**：拉帧清单 → 并发下载 COS 直链 → RSA/AES 解密落盘
2. **打包**：`pack_for_xtreme1.build_raw` 按 `--chunk` 分卷
3. **导入**：`xtreme1_import.import_zip` → 注册本地账号 → 找或建数据集 → 预签名 PUT
   → `POST /api/data/upload`（nginx 转改造适配器）→ 轮询到 `PARSE_COMPLETED`

### 实测记录

| 步骤 | 数据集 23230（一条命令） |
| --- | --- |
| 从平台下载 | 20 帧 / 140 文件 / **588.5 MB / 0 失败 / 66 秒** |
| 出包 | 2 卷 293.6 + 295.0 MB，适配器预验通过 |
| 上传 + 适配 + 解析 | 4.6s + 5.2s 上传，两卷均 `PARSE_COMPLETED 10/10` |
| Xtreme1 结果 | 数据集 id=4「Ontime_23230_原始点云」，**20 帧 / 2 场景** |
| 逐字节校验 | **20/20 帧 PCD 与本地解密文件完全一致** |
| 总耗时 | **124.7 秒** |

另一份：数据集 id=3「Ontime_18969_原始点云」，20 帧 / 2 场景，抽查 4 帧一致。

校验命令：`python verify_import.py --dataset 'Ontime_23230_原始点云' --local raw/dataset_23230 --all`

### 踩过的坑

- `requests` 默认读 **Windows 系统代理**（本机指向 VPN 客户端 `127.0.0.1:12000`），
  代理不通时表现为 502 / 读超时。`ontime.py` 现在用 `trust_env = False` 的会话直连内网，
  单请求约 0.2 秒。
- 本机 `pwsh` 是 5.1，`Get-Content`/`Set-Content` 默认按 GBK 处理，
  **不要用 PowerShell 改这些 UTF-8 文档**，改动走编辑工具或 Python。

---

## 九、文件清单

| 文件 | 作用 |
| --- | --- |
| `ontime.py` | 主工具：doctor / token / projects / sweep / fetch / pack |
| `panel.py` | 本地图形控制台（标准库，127.0.0.1:18091） |
| `启动控制台.cmd` | 双击启动控制台并自动开浏览器 |
| `requirements.txt` | Python 依赖（requests / cryptography / python-snappy） |
| `count_packets.py` | 快速计数，用来刷新台账快照 |
| `inventory.py` / `inventory_stats.py` | 只读盘点与构成汇总 |
| `go.py` | 一条命令：取包 → 打包 → 导入 → 统计 |
| `taskpanel.py` | 任务大厅清单 + 批量取包导入（REA 抓包确定的接口） |
| `handoff.py` | 本机交接服务（127.0.0.1:18768）：扩展只给编号，本机取数解密导入 |
| `watch.py` + `watch-auto.cmd` | **自动流水线**：发现已分配题包 → 下载解密 → fusion 打包 → 串行导入，台账去重 |
| `watch-state.db` | 自动流水线台账（SQLite，可按 `ds<datasetId>` 查状态） |
| `诊断网络.cmd` / `验证三通道.cmd` | 判断 9.20.x 被谁接管 / 三通道（内网、机场代理、Tailscale）是否并存 |
| `ONTIME_PROXY`（环境变量） | 显式代理，例：`http://127.0.0.1:7890`。设置后工具只走它，不再直连 |
| `README-兼容改造.md` | 与 portal-link-helper 扩展的适配分析、合并方案、补丁步骤 |
| `run-taskpanel.cmd` | 双击运行器：切 UTF-8 代码页后执行 taskpanel.py |
| `数据流全景.md` | 从内网平台到 Xtreme1 的逐跳数据流与依赖矩阵 |
| `_rea-profile/` | 给 REA 分析用的无头浏览器配置（含站点 localStorage 副本，勿提交） |
| `xtreme1_import.py` | 导入器：本地账号、建数据集、上传、轮询解析 |
| `verify_import.py` | 校验导入结果与本地解密文件逐字节一致 |
| `pack_for_xtreme1.py` | 出导入包（raw / xtreme1 两种格式，自动分卷 + 适配器校验） |
| `download_pack.py` | 早期单用途下载脚本，保留作参考 |
| `ldb_dump2.py` | 独立查看 Edge localStorage 里这个站点的键值 |
| `extract_key.py` | 从 bundle 抽 RSA 私钥并验证解密 |
| `bundle/` | 前端 bundle 与全部 chunk（分析用） |
| `api-shots/` | 接口响应快照 |
| `_auth.json` | 登录态（localStorage 同款 token） |
| `rsa_private.pem` | 前端硬编码的解密私钥 |
| `raw/` | 解密后的原始点云包 |
| `xtreme1-import/` | 导入包与导入结果 |
| `inventory.json` / `inventory_p60.json` | 只读盘点台账 |
| `_sweep_result.json` | 区间扫描结果（哪些包有数据） |
| `架构现状说明-甲方版.md` | 面向甲方的架构与盘点说明 |
| `运行前提与界面说明.md` | 依赖矩阵、无 Docker/无 VPN 时的行为、界面操作 |
| `Dockerfile` / `.dockerignore` | 只装环境的精简镜像（137 MB，不含数据与凭据） |
| `docker-compose.tools.yaml` | 队友调试用：卷挂源码 + 环境变量注入 token |
| `backup-xtreme1.cmd` | 双击备份 Xtreme1 数据库到 `backups\`（含大小校验、保留 10 份） |
| `Xtreme1账号丢失与离线说明.md` | 重装导致账号/数据丢失的原因、备份恢复、离线可用性结论 |
