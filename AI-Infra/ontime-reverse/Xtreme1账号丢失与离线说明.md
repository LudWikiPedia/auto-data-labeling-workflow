# 账号为什么没了，以及这个平台到底离不离线

## 一、登录失败的真正原因

截图里的 `User not register` 不是密码错，是**这个邮箱在库里根本不存在**。

原因：**Docker Desktop 重装把数据卷一起清空了**，MySQL 是从零初始化的。

证据（直接查了容器里的数据库）：

| 检查项 | 结果 |
| --- | --- |
| MySQL 数据卷创建时间 | `2026-11-05 09:25:13Z`（= 北京时间 17:25，正是我重启栈的时刻） |
| 重装前的卷 | 已不存在（`docker volume ls` 当时是空的） |
| 现有用户表 | 只有 `admin` + 5 个我脚本自动注册的测试账号 |
| `9806009@qq.com` | **不存在** → 所以提示 "User not register" |
| 现有数据集 | 只剩 4 个：`LiDAR Fusion Trial`、`Image Trial`（首次启动自动建）+ `Ontime_18969`、`Ontime_23230`（我导入的） |
| 标注对象数 | 0（新库，还没有任何标注） |

也就是说：**重装清掉的不只是镜像，还有数据库卷**——你之前注册的账号、建的数据集、标的框，全部随之消失，且无法从镜像里恢复。

### 已经帮你重建

| 项 | 值 |
| --- | --- |
| 登录邮箱 | `9806009@qq.com` |
| 临时密码 | `Xtreme1@2026` |
| 用户 id | 7 |
| 验证 | 已用 `/api/user/login` 实测通过 |

> 登录后建议改密码（右上角用户中心 → Change password）。
> 注意：这个平台**没有邮箱验证、没有短信验证码**，注册只写数据库，
> 所以任何邮箱字符串都能直接注册——这也是它能完全离线用的原因之一。

---

## 二、怎么避免再丢一次

### 立刻可做：一键备份

双击 **`backup-xtreme1.cmd`**：

```
[1/3] dumping database...
[2/3] copying to host...
[3/3] pruning old backups (keep 10)...
DONE -> backups\xtreme1-20261105-1855.sql  (219009 bytes)
```

- 导出到 `backups\xtreme1-<时间>.sql`，自动保留最近 10 份
- 带大小校验：小于 10 KB 视为失败并删掉，不会留下"看起来成功其实是空文件"的坑
- 恢复用脚本结束时打印的那条命令：

```powershell
docker exec -i xtreme1-local-test-mysql-1 mysql -uxtreme1 -pRc4K3L6f xtreme1 < backups\xtreme1-20261105-1855.sql
```

> 备份只含**数据库**（账号、数据集结构、标注结果）。
> 原始点云和图片在 MinIO 卷里，另有几个 GB；如果你也要备，再加一步
> `docker run --rm -v xtreme1-local-test_minio-data:/data -v ${PWD}/backups:/out alpine tar czf /out/minio.tgz -C /data .`

### 三条纪律

| 纪律 | 说明 |
| --- | --- |
| 永远不要 `docker compose down -v` | `-v` 会删数据卷。`D:\...\xtreme1\LOCAL-TEST.md` 里早就写了这条，这次是重装绕过了它 |
| 重装/卸载 Docker 前先跑一次备份 | 卸载会连带删除卷，官方安装器不会问你 |
| 大改动前打一次快照 | 改 compose、换镜像版本、跑批量导入之前，先双击备份 |

### 可选：把数据库改成绑定挂载

当前 MySQL 用**命名卷**（`xtreme1-local-test_mysql-data`），它存在 Docker 的虚拟磁盘里，
重装 Docker 就没了。改成绑定到宿主目录后，数据落在 `D:\` 真实文件系统上：

```yaml
# compose.local.yaml 里 mysql 段
volumes:
  - ./data/mysql:/var/lib/mysql      # 代替 mysql-data:/var/lib/mysql
```

代价：路径权限、备份方式都要跟着调整。**建议先养成双击备份的习惯**，比改结构省事。

---

## 三、这个平台是不是没有云端？离线能用吗？

### 结论：本地 Xtreme1 是**纯自托管**，没有厂商云；镜像拉齐之后可以完全离线用。

证据（都是刚从运行中的环境里查的）：

| 检查项 | 结果 |
| --- | --- |
| nginx 的全部上游 | `backend:8080`、`frontend:80`、`minio:9000`、`remote-inference:18765` —— **全是容器名，没有外网地址** |
| 前端 `main/index.html`、`pc-tool/index.html` 里的外部 URL | **一个都没有**（无 CDN、无字体外链、无统计脚本） |
| 各服务网络 | 全部只在 `xtreme1-local-test_default` 这个桥接网络里 |
| 注册/登录 | 只写本地 MySQL，无邮箱/短信验证 |
| 我们跑过的导入流水线 | 只连 `127.0.0.1:18090`，全程没出本机 |

### 分场景说明

| 操作 | 离线可用 | 前提 |
| --- | --- | --- |
| 登录、建数据集、看帧、标注、保存 | ✅ | 栈已启动 |
| 导入本地 zip（含原始提包适配） | ✅ | 栈已启动 |
| 导出标注结果 | ✅ | 栈已启动 |
| **首次部署 / 重装后启动** | ❌ 需要联网 | 要拉镜像（`nginx`、`mysql`、`xtreme1-backend` 等约 8 GB） |
| 「远程识别当前帧」（remote-inference） | ❌ 需要联网 | 默认发到 `desktop-ovrhstk.tailaeb9e7.ts.net`（同学的 GPU 机器，走 Tailscale）；不用这个按钮就当它不存在 |
| 本地模型（`--profile model` + NVIDIA） | ✅ | 需本地 GPU 与模型镜像已拉取 |

还有一个容易被忽略的点：`start-local.ps1` 里用的是 `--pull never`。
**镜像被清空后它会直接失败**（这次就是），需要先联网 `docker compose up -d`（不带 `--pull never`）
把镜像拉回来，之后再离线启动就没问题了。

### 顺带区分一下两个"平台"

| | 本地 Xtreme1 | 甲方内网标注平台（Ontime） |
| --- | --- | --- |
| 部署形态 | 自托管、开源源码 + 官方镜像 | 厂商部署在甲方内网 |
| 有没有服务器 | 没有厂商云，全部本机容器 | 有自己的服务器 + 腾讯云 COS |
| 断网能用吗 | 能（镜像已就绪时） | **不能**，取数必须连 VPN |
| 数据在哪 | 本机 `xtreme1-local-test_minio-data` 卷 | 甲方平台 + 腾讯云对象存储 |

所以「不联网也能用」只对本地 Xtreme1 成立；
**从标注平台取数据这一步，永远需要 VPN**（详见 `运行前提与界面说明.md`）。
