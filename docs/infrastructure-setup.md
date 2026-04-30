# StarRocks 安装配置文档

> 环境：Ubuntu 24.04 x86_64，VirtualBox 虚拟机，局域网 IP：`64.176.62.74`
> 操作日期：2026-04-03

---

## StarRocks

### 部署方式

使用 Docker 单机模式（allin1-ubuntu），包含 FE + BE + Broker。

### 前置依赖

```bash
# 安装 Java 11
apt-get install -y openjdk-11-jdk-headless

# 安装 Docker
apt-get install -y docker.io
systemctl enable --now docker
```

### Docker 镜像加速（国内环境）

`/etc/docker/daemon.json`：

```json
{
  "registry-mirrors": [
    "https://docker.m.daocloud.io",
    "https://dockerproxy.com",
    "https://hub-mirror.c.163.com",
    "https://mirror.baidubce.com"
  ]
}
```

若系统有 HTTP 代理，还需配置 Docker 走代理（`/etc/systemd/system/docker.service.d/proxy.conf`）：

```ini
[Service]
Environment="HTTP_PROXY=http://127.0.0.1:7891"
Environment="HTTPS_PROXY=http://127.0.0.1:7891"
Environment="NO_PROXY=localhost,127.0.0.1"
```

```bash
systemctl daemon-reload && systemctl restart docker
```

### 拉取镜像

```bash
docker pull starrocks/allin1-ubuntu:3.3.11
```

镜像大小：约 5 GB

### 启动容器

```bash
# 创建数据持久化目录
mkdir -p /opt/starrocks/fe/meta /opt/starrocks/be/storage

# 启动容器
docker run -d \
  --name starrocks \
  --hostname starrocks \
  --restart=always \
  -p 9030:9030 \
  -p 8030:8030 \
  -p 8040:8040 \
  -v /opt/starrocks/fe/meta:/data/deploy/starrocks/fe/meta \
  -v /opt/starrocks/be/storage:/data/deploy/starrocks/be/storage \
  --ulimit nofile=65536:65536 \
  starrocks/allin1-ubuntu:3.3.11
```

FE 启动约需 60-90 秒，可观察日志：

```bash
docker logs -f starrocks
```

看到 `FE started successfully` 后即可连接。

### 创建数据库与设置密码

```bash
# 初始无密码连接
mysql -h 127.0.0.1 -P 9030 -u root
```

```sql
CREATE DATABASE IF NOT EXISTS tushare;
SET PASSWORD FOR 'root'@'%' = PASSWORD('12345');
```

### 连接信息

| 项目 | 值 |
|------|-----|
| SQL 端口（MySQL 协议） | 9030 |
| FE HTTP 端口（Web UI） | 8030 |
| BE HTTP 端口 | 8040 |
| 用户名 | root |
| 密码 | 12345 |
| 数据库 | tushare |
| 局域网地址 | 64.176.62.74:9030 |

```bash
# MySQL 客户端连接
mysql -h 64.176.62.74 -P 9030 -u root -p12345 tushare
```

```python
# Python SQLAlchemy 连接
import sqlalchemy
engine = sqlalchemy.create_engine(
    "mysql+pymysql://root:12345@64.176.62.74:9030/tushare"
)
```

FE Web 管理界面：`http://64.176.62.74:8030`

### 数据持久化路径

| 数据类型 | 宿主机路径 |
|---------|-----------|
| FE 元数据 | `/opt/starrocks/fe/meta` |
| BE 存储数据 | `/opt/starrocks/be/storage` |

### 常用运维命令

```bash
# 查看容器状态
docker ps | grep starrocks

# 查看启动日志
docker logs --tail 50 starrocks

# 停止 / 启动 / 重启
docker stop starrocks
docker start starrocks
docker restart starrocks

# 检查 FE 状态
mysql -h 127.0.0.1 -P 9030 -u root -p12345 -e "SHOW FRONTENDS\G"

# 检查 BE 状态
mysql -h 127.0.0.1 -P 9030 -u root -p12345 -e "SHOW BACKENDS\G"
```


