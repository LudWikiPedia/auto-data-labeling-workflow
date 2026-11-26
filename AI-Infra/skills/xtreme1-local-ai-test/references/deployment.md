# 部署与排障细节

核查日期：2026-11-02。命令根据新电脑、所选版本和实际权限调整；旧版本信息用于识别兼容问题，不要求永远固定该版本。

## 版本、Compose、示例数据

- [Xtreme1 仓库](https://github.com/xtreme1-io/xtreme1)
- [Release 与已知问题](https://github.com/xtreme1-io/xtreme1/releases)
- [官方 Compose](https://github.com/xtreme1-io/xtreme1/blob/main/docker-compose.yml)
- [官方示例数据](https://github.com/xtreme1-io/asset/tree/main/datasets)
- [Windows Docker 安装](https://docs.docker.com/desktop/setup/install/windows-install/)
- [Windows 容器 GPU 支持](https://docs.docker.com/desktop/features/gpu/)
- [Linux NVIDIA 容器工具](https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html)

选择官方稳定 Release；核查时为 v0.9.3。平台前后端保持同版本。辅助与模型镜像可能没有固定标签，拉取后记录 RepoDigests；后续命令使用同一派生配置。

以下以 `compose.local.yaml`、项目名 `xtreme1-ai-test` 为例。设为会话变量或每次显式指定，不假设上次对话变量存在：

```text
docker compose -p xtreme1-ai-test -f compose.local.yaml config --quiet
docker compose -p xtreme1-ai-test -f compose.local.yaml config --services
docker compose -p xtreme1-ai-test -f compose.local.yaml pull
docker compose -p xtreme1-ai-test -f compose.local.yaml up -d
docker compose -p xtreme1-ai-test -f compose.local.yaml ps
docker compose -p xtreme1-ai-test -f compose.local.yaml logs --tail 80 backend
```

这是平台阶段，未启用模型 profile。用 YAML 解析或审慎生成完整派生文件。多文件合并时 ports 可能追加而非替换，不能只添加新端口就认定旧端口消失；用 `config` 检查有效配置，`ps` 检查实际端口。

网页绑定可用的 `127.0.0.1:端口:80`，其余服务默认仅容器网络可达。Windows 用 `Get-NetTCPConnection`、`netsh interface ipv4 show excludedportrange protocol=tcp` 查端口；18090 只是候选，不保证新电脑可用。

新安装后 CLI/凭据 helper 不在 PATH，只调整本次会话 PATH。Docker Windows 安装位置可能是当前用户目录或 Program Files，先检测。不要照搬另一台电脑的绝对路径或重装正常的软件。

v0.9.3 后端镜像包含官方 zip，首次启动异步初始化数据；backend healthy 不等于示例解析完成。核对日志和页面帧数，必要时只读查询实际版本数据表。已核查版本表名为 `dataset` 和 `data`，不是 `data_info`；点云示例 16 帧、图片示例 12 张。

自动导入失败可使用官方源文件，先验证 HTTP 状态与 zip 完整性：

- `https://raw.githubusercontent.com/xtreme1-io/asset/main/datasets/xtreme1-lidar-fusion-trial.zip`
- `https://raw.githubusercontent.com/xtreme1-io/asset/main/datasets/xtreme1-image-trial.zip`

通过平台正常导入。按现场 UI 和权限完成登录/注册，不猜默认密码；用户自行设置凭据，不写入报告。

## 模型与硬件兼容

- [官方检测服务](https://github.com/xtreme1-io/point-cloud-object-detection)
- [实际请求与响应 app.py](https://github.com/xtreme1-io/point-cloud-object-detection/blob/main/pcdet_open/app.py)
- [模型镜像 Dockerfile](https://github.com/xtreme1-io/point-cloud-object-detection/blob/main/Dockerfile)
- [基础镜像依赖](https://github.com/xtreme1-io/point-cloud-object-detection/blob/main/base_image/Dockerfile)
- [CenterPoint 配置](https://github.com/xtreme1-io/point-cloud-object-detection/blob/main/pcdet_open/cfgs/nuscenes_models/cbgs_voxel0075_res3d_centerpoint.yaml)

核查时公开源文件使用 CUDA 10.2、PyTorch 1.10.1+cu102、spconv-cu102，编译架构列表主要覆盖早期 GPU。RTX 40 等新 GPU 不能仅因驱动较新就认定兼容；公开 Dockerfile 也不证明当前镜像内容相同。先检查容器实际环境，再做单帧推理；区分驱动、runtime、Python ABI、spconv、CUDA kernel 和显存错误。

只启动点云模型：

```text
docker compose -p xtreme1-ai-test -f compose.local.yaml --profile model pull point-cloud-object-detection
docker compose -p xtreme1-ai-test -f compose.local.yaml --profile model up -d point-cloud-object-detection
docker compose -p xtreme1-ai-test -f compose.local.yaml logs --tail 100 point-cloud-object-detection
docker compose -p xtreme1-ai-test -f compose.local.yaml exec -T point-cloud-object-detection nvidia-smi
```

核实有效 GPU 配置。官方 `runtime: nvidia` 可能不适合现场 Windows 设置，可用当前 Compose 支持的 GPU 设备请求配置该服务，再核对容器设备；不要修改系统全局默认 runtime。启动命令必须带服务名，否则整个 model profile 会把图像模型也启动。

权重加载不证明 CUDA 自定义算子已执行。OOM 时先记录错误，停止本项目的重复任务，保持单 worker/单帧；不终止他人的 GPU 程序。若确需减少体素数/范围，保留原配置并说明测试条件改变，不能以缩小后的范围宣称原范围通过。

## 地址路由

```text
浏览器 → nginx → backend → point-cloud-object-detection
                               ↓
                     通过 pointCloudUrl 获取 PCD → 推理
```

每个容器的 localhost 都只代表自己。模型 API 与文件 URL 分别验证。部分版本按浏览器 Host 拼文件 URL，用 localhost 打开平台后，模型收到的文件地址可能指向模型容器自身。

1. 读取一个真实请求，脱敏保留结构；从模型容器请求该点云 URL，校验状态、非空字节和 PCD 头。HTML、登录页、XML 错误不算点云。
2. 优先使用所选版本已有的内部地址配置/修复。必要时仅在本项目添加小型 URL 适配或挂载修改的模型文件：只将本实例已知来源的文件地址映射到同网络 nginx/MinIO，核对路径与查询参数。
3. 预签名 URL 必须保留查询参数和签名所需 Host/路径。不盲改 Host 或删除签名；可用保留 Host 的连接路由、受控反向代理或平台内部 URL，再实际验证 GET 成功。信息不足则停于 G5，不编造已修复。
4. 容器内验证 `host.docker.internal`，Linux 不默认存在；存在也不代表仅绑定主机回环的端口可达。不要以换网页 URL 或开放所有端口替代检查。

不关闭 iKuuu/VPN、不修改系统 DNS/hosts、不关闭防火墙、不公开 MinIO 数据来凑通。UI 权限拒绝时不使用终端浏览器或其他自动化绕过。

## 直接服务协议与平台协议

直接模型服务是 `POST /pointCloud/recognition`。下面只是格式示例，运行时填写真实测试帧 ID 和已验证可下载的文件 URL，不能发送示意地址：

```json
{
  "datas": [{"id": 1, "pointCloudUrl": "http://verified-data-origin/path/to/frame.pcd"}]
}
```

公开 app.py 只读取点云进行识别，不需要相机视觉模型。响应对象格式示意如下，不是实测预测：

```json
{
  "code": "OK",
  "data": [{
    "id": 1, "code": "OK",
    "objects": [{
      "label": "CAR", "confidence": 0.8,
      "x": 1.0, "y": 2.0, "z": 0.8,
      "dx": 4.5, "dy": 1.8, "dz": 1.6,
      "rotX": 0.0, "rotY": 0.0, "rotZ": 0.5
    }]
  }]
}
```

以实际 app.py 为准；旧 README 可能写 dimX/dimY/dimZ，公开实现实际为 dx/dy/dz。字段不符先检查平台消费逻辑，不盲改。每帧 code 必须检查，HTTP 200/外层 OK 不掩盖内层 SystemError。

平台 `/api/model/pointCloud/recognition` 是另一层协议，通常按 dataId、类别和阈值构造任务，并可能异步保存；检查实际 DTO/前端请求，不把上面的 datas 原样发过去。模型响应成功和平台任务完成状态均要确认。

核查版本配置含 10 类，范围约 x/y ±54m、z -5m 至 3m；运行时以实际配置为准。检查单位、轴向、强度字段和高度原点。不能把所有点独立归一化到 0–1，也不能把绝对坐标直接当传感器局部坐标。尺度错误修数据适配，不用拖框掩盖。

## 证据与停止

新测试数据集记录“调用前 0 框”；日志/真实 JSON 证明模型产出，界面证明接入，修改后保存重载证明闭环。API 返回多框而界面少框时核对类别映射、阈值和任务状态，不直接认定推理失败。

示例用于技术验证，模型输出不等于 SGM 合格标注；没有逐目标对照不报告准确率。平台许可不等于模型可商用。本 skill 不做训练、尺寸先验补全或十组 yaw 投票改造。

停止并保留数据：

```text
docker compose -p xtreme1-ai-test -f compose.local.yaml stop
```

保留配置、项目名、卷、摘要和报告；不执行 down -v 或 docker system prune。失败记录阶段、原因及恢复命令，不反复重装所有组件。
