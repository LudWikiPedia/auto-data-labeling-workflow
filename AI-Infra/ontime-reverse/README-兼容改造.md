# 两套方案的适配分析与合并方案

结论先说：**两套系统在"末端"完全兼容（都走同一个 Xtreme1 改造入口、同一个适配器规则），
但在"入口"上是互斥的两种假设。** 你那个扩展没跑通，不是代码质量问题，是它赌错了一件事。

> **状态：融合改造已落地（2026-11-23）**
>
> | 改动 | 文件 | 结果 |
> | --- | --- | --- |
> | 新增本机交接服务 | `ontime-reverse/handoff.py` | 实测 403/202/完成，见第五节 |
> | 新增扩展客户端 | `portal-link-helper/handoff-client.js` | 5 个新测试通过 |
> | background 引入 | `background.js` 第 2 行加一个文件名 | 语法通过，原 20 个测试未受影响 |
> | 弹窗按钮 | `popup.html` / `popup.js` 加「让本机取整包」 | 42 个测试全绿 |
> | 版本 | `manifest.json` 1.3.0 → 1.4.0 | 需在 edge://extensions 重新加载 |

---

## 一、你的扩展为什么抓不到东西（有证据）

扩展的设计前提是：**浏览器里会出现一个下载完成的 ZIP/PCD 文件**，然后由本机 bridge 接手。

它自己的诊断计数器就把结论写出来了。`editor-signal.js` 用 `PerformanceObserver` 统计：

```js
const same = url.origin === location.origin;
const field = /\.pcd$/i.test(url.pathname) ? (same ? 'localPcd' : 'otherPcd') : ...
```

而甲方平台的真实取数路径是：

```
GET .../pointCloud/1785997273.200.pcd?sign=...&x-cos-security-token=...
    host = gt-bucket-1356874359.cos.ap-shanghai-adc.myqcloud.com   ← 跨站
```

所以：**路径确实以 `.pcd` 结尾，但 origin 是腾讯云 COS，`same=false`** → 计数进 `otherPcd`。

这正是你 `使用说明.txt` 第 18 行描述的症状：

> 跨站 PCD/ZIP 或"其他后台请求"在增加、同站 PCD/ZIP 为零：这可以帮助判断下一步，
> 但不能证明已下载了原包。此版本没有自动导入其他存储域名……

于是：`localPcd` / `localZip` 永远是 0 → 扩展没有可交接的文件 → bridge 永远收不到任务 →
弹窗一直显示"等待可导入文件"。**整条链没有一处故障，只是前提不成立。**

更关键的一层：平台的点云**根本不产生浏览器下载事件**。页面是用 XHR 取加密块、
在内存里用前端内置私钥解密后直接喂给 Three.js 渲染。文件从未落盘，`chrome.downloads` 无从触发。

---

## 二、两套方案的对照

| 维度 | 你的方案（扩展 + bridge） | 我的方案（taskpanel / go / handoff） |
| --- | --- | --- |
| 取数假设 | 浏览器下载完成文件 | 直接调平台接口 + 直连 COS |
| 解密位置 | 平台页面（自动，若文件已落盘） | 本地 Python（`rsa_private.pem`） |
| 触发方式 | 用户点「去标注」→ 监听下载 | 命令行 / 本机服务 |
| 入口 | `chrome.downloads` + webRequest | 平台 REST（`taskHallRunning` 等） |
| 人际交互 | 弹窗、配对码、进度 | 目前偏命令行（有网页控制台） |
| 末端导入 | `POST /api/data/upload` + 适配器 | **完全相同** |
| 数据集命名 | `SGM-包<id>-<hash>` | `Ontime_<datasetId>_<批次>` |
| 去重 | 有（identity+sha256，SQLite） | 无 |
| 断点/重试 | 有（状态机 + alarm 重试） | 无（失败重跑） |
| 部分帧导入 | 支持（`frame_queue`，按已加载帧） | 支持（`--frames N`） |
| 认证 | 配对码 + 本地 Xtreme1 账号 | `_auth.json` + 每次注册临时账号 |
| 大小限制 | 512 MiB（同） | 512 MiB（同） |

**共同点很关键**：`bridge.py` 第 26 行 `from sgm_import import ZIP_LIMIT, entries`，
和我的 `pack_for_xtreme1.verify_with_adapter()` 引用的是**同一个适配器模块**。
也就是说两套系统对"什么样的包能进 Xtreme1"的判断标准完全一致。

实测证据：bridge 的 `frame_count()` 认两种包——
`pointCloud/*.pcd + FILE_INDEX.json`（**正是我 `pack_for_xtreme1.py` 的输出格式**）
和 `lidar_point_cloud_0|point_cloud/*.pcd`（官方格式）。
所以**我出的包可以直接丢给 bridge 导入**，反之亦然。

---

## 三、两种可选合并方式

### 方式 A：扩展当"触发器"，本机负责取数（推荐）

保留扩展已经做好的部分（识别题包、解析标注页 URL、配对、进度弹窗、去重），
把"等下载"换成"上报编号"：

```
扩展（已有能力）                     本机（新增）
─────────────────                ──────────────────────────────
任务大厅点「去标注」
  → 记住 packetId
标注页 URL 解析
  → editor{projectId, recordId, datasetId}
                    ──POST /v1/handoff──▶  handoff.py（新，127.0.0.1:18768）
                                           解析编号 → 取清单 → 直连 COS
                                           → RSA/AES 解密 → 打包分卷
                                           → 导入 Xtreme1
                    ◀──轮询 /v1/jobs/{id}──  {state, frames, viewerUrl}
弹窗显示"已导入 N 帧 / 打开数据集"
```

**已经写好的东西**：
- `ontime-reverse/handoff.py`：本机交接服务，端口 18768，复用 bridge 的配对码（`x1BridgePairing`）
- `portal-link-helper/handoff-client.js`：扩展侧客户端（`sgm-handoff` 消息命名空间）

**实测**（不走扩展，直接模拟它发请求）：

```
POST /v1/handoff {"recordId":"34259","frames":1}    → 202 {jobId, datasetId:61867}
... 轮询 ...
complete  已导入 20 帧   datasetId=10  viewerUrl=.../tool/pc/?datasetId=10&dataId=106&type=readOnly
```

> 注：那次传 `frames:1` 只限制了下载，打包时把磁盘上上次残留的 19 帧也带上了；
> 已修（下载后按"本次请求的前 N 帧"再裁一次打包范围）。

**要改扩展的只有两处**（都很小）：

1. `background.js` 第 2 行：
   ```js
   importScripts('bridge-client.js','frame-queue.js','handoff-client.js');
   ```
2. `popup.html` 加一个按钮，`popup.js` 里：
   ```js
   el('handoff').onclick = async () => {
     const tab = await activePage();
     const r = await chrome.runtime.sendMessage({tool:'sgm-handoff', action:'start', tabId: tab.id});
     el('importState').textContent = r.message || r.state;
   };
   ```

原来的下载监听（`chrome.downloads`）**一行不动**，继续当兜底：以后甲方要是开了"导出 ZIP"按钮，
那条路立刻能生效。

### 方式 A 已实施：改动与实测

**改了什么**（4 处，全部向后兼容）：

| 文件 | 改动 |
| --- | --- |
| `portal-link-helper/handoff-client.js` | 新增：读 `tabs[tabId]` 的 `packetId`/`editor`，POST 给本机服务，轮询状态 |
| `portal-link-helper/background.js` | 第 2 行 `importScripts` 增加一个文件名 |
| `portal-link-helper/popup.html` / `popup.js` | 加「让本机取整包」按钮与状态行，成功后复用原有的「预览点云 / 打开数据集」链接 |
| `portal-link-helper/manifest.json` | 1.3.0 → 1.4.0（无新增权限，`http://127.0.0.1/*` 已覆盖 18768） |

**测试**：`node <每个 *.test.cjs>` 逐个直跑，**42 个用例全绿**（原有 37 + 新增 5），
`background.test.cjs` 的 20 个用例未受影响。

**联调实测**（带配对码鉴权）：

| 请求 | 结果 |
| --- | --- |
| `GET /health`（无码） | `{"ready":true,"auth":true}`（健康检查不校验） |
| `POST /v1/handoff` 无配对码 | **403** `配对码无效` |
| `POST /v1/handoff` 错误配对码 | **403** `配对码无效` |
| `POST /v1/handoff` 正确配对码 `{recordId:34098, frames:1}` | **202** `{datasetId:61890, jobId:...}` |
| 轮询到结束 | `downloading → packing → importing → complete`，**1 卷 / 1 帧 / 1 场景**，88 秒，数据集 id=11 |

> 那次 `frames:1` 同时验证了帧过滤修复：只导入 1 帧，不再把磁盘上残留的旧帧一起打包。

### 方式 B：完全不用扩展（现在的默认路径）

`taskpanel.py` 已能批量跑通。适合无人值守、按批次拉取。
代价是"人在页面上"时的体验不如点按钮。

### 方式 C：我的包喂给你的 bridge（兼容性验证）

```powershell
python pack_for_xtreme1.py raw\record_34259 --mode raw --chunk 10
# 把 zip 放进 Edge 下载目录的 SGM-packets\ 下
# 扩展会把回执交给 bridge → bridge 用同一套适配器导入
```

这条路证明两边格式互通，但绕了一层文件搬运，日常不建议用。

---

## 四、推荐落地顺序

| 步骤 | 内容 | 工作量 |
| --- | --- | --- |
| 1 | 现在就能用：`taskpanel.py`（命令行）/ 网页控制台 | 已完成 |
| 2 | 起 `handoff.py`，扩展加两处补丁 → 弹窗点一下就能导入 | 约 20 行改动 |
| 3 | 扩展保留下载兜底逻辑，不动 | 0 |
| 4 | 统一数据集命名（可选）：把 handoff 的命名改成 `SGM-包<id>-<hash>` 风格，便于两套产物混排时辨认 | 小 |

---

## 五、还有一个必须先解决的前提

**两套方案都要求你本机能登录平台**（VPN + 登录态），以及**本机 Xtreme1 在跑**。
你之前重装 Docker 导致数据卷被清、账号消失——那和扩展无关，是另一回事，
恢复步骤见 `Xtreme1账号丢失与离线说明.md`。

---

## 六、一句话总结

- 你的扩展没错，是**赌错了"数据会以浏览器下载的形式出现"**这件事；
- 两套系统在 Xtreme1 的入口和包格式上**天然兼容**（共用同一个适配器模块）；
- 最短路径是：**扩展只上报编号，本机负责取数解密**（`handoff.py` 已就绪，扩展改两处）；
- 原来的下载监听留着当兜底，不冲突。
