# 星澜游报（GamePulse）— 游戏官方资讯聚合网站

收集各大游戏官方在多种平台（官方网站、Steam、Bilibili、微博、TapTap、小黑盒、X / YouTube 等）发布的官方资讯、版本更新与活动公告。页面提供 **晴空浅蓝** 与 **樱花浅粉** 双浅色主题切换，采用模块化后端架构，便于后续继续扩展功能。

## 目录结构

```text
game-news-hub/
├── app.py                  # 主服务端入口（REST API + 静态资源服务）
├── config.py               # 端口、路径与请求配置
├── database.py             # SQLite 数据模型与查询层
├── seed_data.py            # 默认游戏档案、官方数据源与初始精选数据
├── collectors/             # 可扩展多平台采集器模块
│   ├── base.py             # 采集器基类与 HTML/BBCode 清洗、自动分类工具
│   ├── steam.py            # Steam 官方新闻 API 实时采集器
│   ├── mihoyo.py           # 米哈游游戏内官方公告 API 实时采集器
│   ├── rss.py              # 通用 RSS 2.0 / Atom / RSSHub 订阅源采集器
│   └── manager.py          # 多源并发调度与状态记录
└── static/                 # 前端 SPA（无需构建工具）
    ├── index.html
    ├── styles.css          # 浅蓝 / 浅粉双主题样式系统
    └── app.js
```

## 快速启动

```bash
cd game-news-hub
python app.py
```

启动后在浏览器访问：`http://127.0.0.1:8080/`

可通过环境变量自定义端口：

```bash
set GAMEPULSE_PORT=8088
python app.py
```

## 已内置核心功能

1. **实时官方源同步**：
   - 支持 **Steam 官方新闻 API**（已预置《黑神话：悟空》《怪物猎人：荒野》《艾尔登法环》等，并支持填写 AppID 添加任意 Steam 游戏）。
   - 支持 **米哈游官方公告 API**（《原神》《崩坏：星穹铁道》《绝区零》）。
   - 支持 **通用 RSS / Atom / RSSHub** 订阅源（可直接接入自建 RSSHub 的 B站、微博、小黑盒等路由）。
2. **多维筛选与浏览**：按游戏、按官方平台、按资讯分类、按关键词搜索、仅看收藏，支持卡片网格与时间轴双视图。
3. **浅蓝 / 浅粉主题切换**：顶部一键切换「💧 浅蓝」与「🌸 浅粉」色调，偏好自动记忆。
4. **订阅源与手动快讯管理**：支持启用/停用采集源、单源抓取、添加新游戏、手动收录快讯。

## 后续可扩展方向

- 接入更多平台适配器（如 `collectors/bilibili.py`、`collectors/taptap.py`）并在 `collectors/manager.py` 的 `COLLECTOR_REGISTRY` 中注册。
- 在 `app.py` 补充定时轮询任务（如每 30 分钟自动同步）或 Webhook / 桌面推送通知。
- 基于大模型对长篇版本更新公告自动生成要点摘要。
