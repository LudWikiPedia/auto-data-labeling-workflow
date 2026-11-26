# Docker 到底解决什么问题，以及这个项目该怎么用

给"听说过 Docker 但没细究"的队友看。

---

## 一、先纠正三个常见误解

### 误解 1：「Docker 是把项目文件夹塞进去，顺便隔离源码」

不完全对。镜像是**构建那一刻的只读快照**：

```
docker build   → 把当前文件复制进镜像（此后镜像里的代码和你的仓库就没关系了）
docker run     → 从镜像启动容器，跑的是快照里那份副本
```

- 你改代码，镜像**不会自动跟着变**，必须重新 `build`（或者用"挂载"把宿主目录盖进去）。
- 所谓"隔离"，讲的是**运行环境**（容器有自己的系统库、Python、依赖版本），
  **不是**"把你的源码藏起来"。镜像里的代码谁拿到都能 `docker run sh` 进去看。

### 误解 2：「Docker 是为了解决"在我机器能跑"」

这条是对的。更准确地说：**它把"环境"变成了可交付的产物**。
队友不用装 Python 3.9/3.11、不用凑 `cryptography` 版本、不用担心 Alpine 和 Windows 差异，
`docker run` 出来就是同一套。

### 误解 3：「所以我应该把整个项目扔进去」

**恰恰相反。** 整个扔进去会同时踩五个坑：

| 坑 | 后果 |
| --- | --- |
| 把数据打进去 | `raw/` 600 MB + `bundle/` 20 MB，镜像从 137 MB 涨到几 GB，推给队友要传半天 |
| 把凭据打进去 | `_auth.json`（登录态）和 `rsa_private.pem`（解密私钥）**固化在镜像层里，删不掉**，谁拿到镜像谁就有你账号和数据钥匙 |
| 代码改动要重建 | 改一行 `.py` 就得 `build` 一次，调试体验极差 |
| 调试变难 | 断点、日志、热重载全都隔着容器 |
| 缓存全废 | `node_modules`/`__pycache__`/`.git` 也会被打包，构建变慢 |

---

## 二、这个项目「最美」的姿势：三层分离

```
┌─────────────────────────────────────────────┐
│ 第一层：镜像 = 只有环境                        │  python:3.11-alpine
│   Python + requests + cryptography            │  + 两个依赖
├─────────────────────────────────────────────┤
│ 第二层：卷挂载 = 源码实时同步                   │  -v ./:/app
│   改 .py 立即生效，不用重新 build               │
├─────────────────────────────────────────────┤
│ 第三层：环境变量 = 凭据只在运行时出现            │  ONTIME_TOKEN
│   镜像里查不到 token 和私钥                     │  ONTIME_RSA_PEM
└─────────────────────────────────────────────┘
```

一句话：**镜像装环境，卷装代码，环境变量装钥匙。**

> 这条规则不是洁癖。`docker history` 能看到镜像每一层的内容，
> 一旦凭据被 `COPY` 进去，就算后面 `RUN rm` 删掉，历史层里照样能捞出来。

---

## 三、这份交付物长什么样

| 文件 | 作用 |
| --- | --- |
| `Dockerfile` | 基于 `python:3.11-alpine`，装 `requests` + `cryptography`（`python-snappy` 装不上会自动跳过，只影响读浏览器缓存） |
| `.dockerignore` | 排除 `raw/`、`bundle/`、`_auth.json`、`*.pem`、`inventory*.json`、`__pycache__` |
| `docker-compose.tools.yaml` | 端口 18091、源码卷挂载、`ONTIME_BASE` / `XTREME1_BASE` / `ONTIME_TOKEN` 环境变量 |

镜像里只有 9 个运行必需脚本 + `requirements.txt`，**137 MB**，
分析用的 `probe_*` / `analyze*` / `crawl_chunks` 都没进去。

### 队友怎么用（三条命令）

```powershell
# 1) 拿到项目和镜像
git clone <仓库> ; cd ontime-reverse
docker compose -f docker-compose.tools.yaml up -d --build

# 2) 注入登录态（从自己机器上的浏览器取，或找项目负责人要临时账号）
$env:ONTIME_TOKEN = "<token>"
docker compose -f docker-compose.tools.yaml up -d

# 3) 打开控制台
#    http://127.0.0.1:18091
```

临时跑别的命令：

```powershell
docker compose -f docker-compose.tools.yaml run --rm console python ontime.py doctor
docker compose -f docker-compose.tools.yaml run --rm console python count_packets.py
```

---

## 四、实测结论（不是推测）

用这份 Dockerfile 真构建、真跑过：

| 验证项 | 结果 |
| --- | --- |
| 镜像构建 | 成功，137 MB |
| 镜像内是否含 `_auth.json` / `rsa_private.pem` | **都不在**（按设计排除） |
| 容器内访问内网平台 `9.20.7.7:8070` | **HTTP 200** —— Docker Desktop 的 NAT 会走宿主 VPN 路由 |
| 容器内跑 `ontime.py doctor` | 连通 200 / token 有效（56 项权限）/ 私钥就绪 / 依赖齐全 |
| 容器内跑 `count_packets.py` | 正常，读出 734 个数据包 |
| 容器内访问宿主机的 Xtreme1 | **HTTP 200**（用 `host.docker.internal`） |
| `docker compose config` | 校验通过 |
| 容器内导入 Xtreme1 | 未跑（会重复建数据集），但通路已验证 200 |

### 两个必须知道的网络坑

1. **容器访问宿主机不能用 `127.0.0.1`**：容器里的 `127.0.0.1` 是容器自己。
   要用 `host.docker.internal`，compose 里已经通过 `extra_hosts` 配好。
2. **`docker build` 和「容器内」不是同一个网络**：
   本机 `build` 拉 `docker.io` 时报 DNS 污染（`auth.docker.io` 解析到 31.13.112.4），
   但**容器内**访问 docker.io 和 pypi 都是 200。
   所以这份 Dockerfile 特意用本地已有的 `python:3.11-alpine` 当底座，
   只有 `RUN pip install` 走容器网络才成功。换一台机器如果 docker.io 正常，可以换回 `python:3.11-slim`。

---

## 五、什么时候**不该**用 Docker

Docker 不是万灵药。这个项目里：

| 场景 | 建议 |
| --- | --- |
| 队友也是 Windows + 装过 Python | **别用 Docker**，直接 `pip install -r requirements.txt` + 双击 `启动控制台.cmd`，一条命令的事，Docker 反而多一层 |
| 队友用 Mac/Linux，或 Python 版本乱七八糟 | 用 Docker，价值就在这 |
| 要交付给甲方做演示 | 用 Docker（可控、可复现），或者干脆只给导出好的 zip |
| 只是自己调试 | **别用 Docker**，多一层网络和文件路径问题，纯属自找麻烦 |

还有一个这个项目特有的点：**取包要读浏览器里的登录态**。
容器里没有你的 Edge 配置，所以必须用 `ONTIME_TOKEN` 环境变量注入
（代码已支持：环境变量 > `_auth.json` > Edge 提取）。
如果你只在容器里跑"打包/导入"，连 token 都不用。

---

## 六、Xtreme1 本身就是最好的「环境打包」例子

对比一下就很清楚：

| | 你的数据通道工具 | Xtreme1 |
| --- | --- | --- |
| 语言/依赖 | Python + 3 个包 | Java + Vue + MySQL + Redis + MinIO + 2 个闭源服务 |
| 不打容器能不能跑 | 能，`pip install` 就行 | 不能，`pcd-tools` 只有镜像 |
| 适合 Docker 吗 | 可选 | **必须** |

所以：**Docker 的价值和"环境有多复杂"成正比**。
三个 Python 包的工具上 Docker，收益很小；九个微服务的平台不上 Docker，根本发不出去。
