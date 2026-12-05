# MysDaily — NoneBot2 插件

<div align="center">
  <h1 align="center">
    MysDaily
  </h1>
  <p>米游社签到、云游戏签到、米游币任务、商品兑换 —— 作为 NoneBot2 插件运行，QQ 指令触发，每日自动执行</p>
  <p>
    <img alt="Python" src="https://img.shields.io/badge/Python-3.9%2B-3776AB?logo=python&style=flat-square">
    <img alt="NoneBot2" src="https://img.shields.io/badge/NoneBot2-2.x-7C3AED?logo=nonebot&style=flat-square">
    <img alt="Platform" src="https://img.shields.io/badge/platform-Windows%20%7C%20Linux%20%7C%20macOS-1E9BFA?style=flat-square">
    <img alt="Encoding" src="https://img.shields.io/badge/encoding-UTF--8-2EA44F?style=flat-square">
  </p>
</div>

---

## 简介

MysDaily 是一款基于 NoneBot2 的米游社自动签到插件。你只需要在 QQ 里给机器人发一条指令，就能完成扫码登录、立即签到、查看状态等所有操作；配合 `nonebot-plugin-apscheduler`，插件会在后台每天定时执行签到任务，结果通过配置的推送渠道发送。

> **原作者**: [marchen-orz](https://github.com/marchen-orz/MiyoQian)
>
> 本项目基于原作者的 [MiyoQian](https://github.com/marchen-orz/MiyoQian) 项目改造，适配为 NoneBot2 插件。原项目的版权归原作者所有。

### 请勿在其他平台宣传本项目，请不要大范围传播本项目！！！

## 功能

- 米游社 APP 扫码登录（QQ 私聊扫码，无需浏览器）
- 多账号管理
- 游戏社区签到
- 云游戏签到（云原神、云绝区零）
- 米游币社区任务
- 米游社商品兑换
- QQ 指令交互（run / status / login / toggle / reload）
- 每日自动定时执行（APScheduler，随机波动）
- 执行结果推送（pushplus / Telegram / 钉钉 / 飞书 / 邮箱 / QQ）
- 自动过验证码（打码狗）

## 支持的游戏

| 游戏 | 配置名 |
| --- | --- |
| 原神 | `genshin` |
| 崩坏：星穹铁道 | `starrail` |
| 绝区零 | `zzz` |
| 崩坏3 | `honkai3rd` |
| 未定事件簿 | `tears` |
| 崩坏学园2 | `honkai2` |

默认启用原神、崩坏：星穹铁道、绝区零。其他游戏可以通过 QQ 指令或编辑 `config.yaml` 开启。

---

## 快速开始

### 1. 安装 NoneBot2

如果还没有 NoneBot2 项目，先按 [NoneBot2 官方文档](https://nonebot.dev/docs/) 初始化一个空 bot 项目。

### 2. 安装插件

```bash
pip install -e .
# 或
uv pip install -e .
```

项目会自动安装 `nonebot2`、`nonebot-adapter-onebot`、`nonebot-plugin-apscheduler` 等依赖。

### 3. 配置 .env

复制示例配置并填写：

```bash
copy .env.example .env
```

编辑 `.env`，至少需要填写：

```env
# 超级用户（你的 QQ 号，用于触发指令）
SUPERUSERS=["你的QQ号"]
```

### 4. 加载插件（二选一，不能同时用）

**方式 A：通过 `bot.py` 中的 `require()` 加载（推荐）**

在你的 `bot.py` 中添加：

```python
import nonebot
from nonebot.adapters.onebot.v11 import Adapter as OneBotV11Adapter

nonebot.init()
driver = nonebot.get_driver()
driver.register_adapter(OneBotV11Adapter)

# 加载本插件
nonebot.require("nonebot_plugin_mysdaily")

nonebot.run()
```

使用这种方式时，**不要**在 `.env` 的 `PLUGINS` 中再写 `nonebot_plugin_mysdaily`。

**方式 B：通过 `pyproject.toml` 加载**

在 `pyproject.toml` 中添加：

```toml
[tool.nonebot]
plugins = ["nonebot_plugin_mysdaily"]
```

使用这种方式时，**不要**在 `bot.py` 中再调用 `require("nonebot_plugin_mysdaily")`，也不要在 `.env` 的 `PLUGINS` 中重复配置。

### 5. 启动机器人

```bash
python bot.py
```

启动成功后，NoneBot 会自动加载插件。首次运行时，插件会从 `config.example.yaml` 复制一份到 `nonebot_plugin_mysdaily/config.yaml` 作为初始配置。

### 5. 在 QQ 中登录账号

打开 QQ，私聊或群聊你的机器人，发送：

```
/myq login
```

机器人会回复一张二维码图片，用米游社 APP 扫码：

```
米游社 APP → 我的 → 左上角扫一扫
```

扫码成功后，机器人会回复登录结果。一个 QQ 号可以绑定多个米游社账号，通过**别名**区分：第一个账号别名默认 `main`，之后每次绑定都必须显式指定别名（不带别名时会提示你先设置别名，不会生成二维码）。

```
/myq login          # 首次绑定，别名默认 main
/myq login main     # 再次登录同一个账号，更新凭证
/myq login 小号1     # 绑定第二个米游社账号，别名为「小号1」
/myq login alt       # 再绑一个，别名为「alt」
```

别名规则：不能是纯数字（会和账号序号混淆）、不能以 `qq_` 开头（旧版命名冲突）、最多 20 个字符。

用 `/myq status` 可查看你绑定的所有账号及序号。

### 6. 立即测试一次签到

```
/myq run
```

机器人会回复签到结果。如果提示"今日已签到"，说明配置正确。也可以只签到指定账号：

```
/myq run 1          # 按序号签到第 1 个账号
/myq run alt        # 按子账号名签到
```

### 5. 配置每日自动签到

定时签到默认已开启，每天 00:00 执行。如需修改时间或关闭：

编辑 `nonebot_plugin_mysdaily/config.yaml`：

```yaml
schedule:
  enable: true       # 设为 false 可关闭
  time: "00:00"      # 每日执行时间
  jitter_minutes: 30  # 随机波动范围（分钟）
```

重启机器人后生效。每天 00:00 ~ 00:30 之间会自动执行签到。

---

## QQ 指令一览

指令前缀默认 `myq`，配合 NoneBot 的 `COMMAND_START`（默认 `/`）即为 `/myq`。
所有指令自动按发送者 QQ 号筛选账号，你只能操作自己绑定的账号。

| 指令 | 说明 |
| --- | --- |
| `/myq` | 显示全部指令 |
| `/myq login [别名]` | 扫码登录绑定米游社（首个账号默认 main，再绑需指定别名） |
| `/myq status [QQ号]` / `/myq st` | 查看账号、今日实时签到状态、任务开关和定时任务；Bot 主自动显示全体账号 |
| `/myq run [序号\|别名\|UID\|all]` | 执行我的签到（不填则我的全部账号） |
| `/myq run --games` | 仅执行游戏社区/云游戏签到 |
| `/myq run --bbs` | 仅执行米游币社区任务 |
| `/myq run --game genshin` | 仅执行指定游戏（`genshin / starrail / zzz / honkai3 / tears / honkai2`） |
| `/myq delete [序号\|QQ号\|UID\|别名]` / `/myq del` | 解绑账号：Bot 主自动显示全体账号；不带参数列出账号供选择，删除前需二次确认 |
| `/myq toggle <game\|cloud\|bbs> <on\|off>` | 开关对应任务 |
| `/myq reload` | 重载配置并重新注册定时任务 |
| `/myq runall` | [Bot 主] 一键执行全体签到 |

> 指令写错时会提示相近用法；`status` 首次查询为实时结果，60 秒内重复查看使用缓存。

### 权限

所有指令对任何人开放，无需特殊权限。`runall` 仅限 Bot 超级用户；`status` / `delete` 对 Bot 主自动扩展到全体账号。

### 环境变量覆盖

以下 `.env` 配置可覆盖 `config.yaml` 中的对应项：

| 环境变量 | 说明 |
| --- | --- |
| `MYSDAILY_COMMAND` | 指令前缀，默认 `myq` |
| `MYSDAILY_CONFIG_PATH` | `config.yaml` 路径，留空使用插件目录 |
| `MYSDAILY_SCHEDULE_ENABLE` | 是否启用定时签到（true/false） |
| `MYSDAILY_SCHEDULE_TIME` | 每日执行时间，如 `09:00` |
| `MYSDAILY_SCHEDULE_JITTER` | 随机波动分钟数 |
| `MYSDAILY_REPLY_ON_RUN` | 手动执行后是否回发结果，默认 true |
| `MYSDAILY_LOGIN_TIMEOUT` | 扫码登录超时秒数，默认 120 |

---

## 云游戏签到

云游戏签到默认关闭，当前支持：

| 云游戏 | 配置名 | 状态 |
| --- | --- | --- |
| 云原神 | `genshin` | 支持 |
| 云绝区零 | `zzz` | 支持 |
| 云星穹铁道 | `starrail` | 不可选，云星穹铁道是版本更新赠送 600 分钟，不需要每日签到获取时长 |

云游戏 Token 获取方法：

1. 在浏览器打开对应云游戏网页并登录账号，[云原神](https://ys.mihoyo.com/cloud/#/)，[云绝区零](https://zzz.mihoyo.com/cloud-feat/#/)。
2. 打开开发者工具，切到 `Network` / `网络`。
3. 刷新页面或进入钱包/时长页面，过滤 `wallet/wallet/get`。
4. 点开返回成功的请求，在请求头里复制 `X-Rpc-Combo_token` 的值。
5. 把 Token 填入 `data/credentials.yaml` 对应账号的 `cloud_games.tokens` 字段。

配置示例：

```yaml
# config.yaml
features:
  cloud_game_checkin: true

cloud_games:
  enabled:
    - genshin
    - zzz

# data/credentials.yaml
accounts:
  - name: main
    cloud_games:
      tokens:
        genshin: "云原神 x-rpc-combo_token"
        zzz: "云绝区零 x-rpc-combo_token"
```

---

## 米游币任务

米游币任务默认关闭，需要时手动开启。可执行的任务包括：

- 社区签到
- 看帖
- 点赞
- 分享
- 点赞后自动取消点赞

米游币任务比游戏社区签到更容易遇到验证码或风控。第一次使用建议先只开启游戏社区签到，确认稳定后再开启米游币任务。

配置示例：

```yaml
features:
  bbs_tasks: true

bbs:
  forums:
    - 5
    - 2
  checkin: true
  read: true
  like: true
  share: true
  cancel_like: true
  delay_seconds:
    - 1
    - 3
```

社区 ID：

| ID | 社区 |
| --- | --- |
| `1` | 崩坏3 |
| `2` | 原神 |
| `3` | 崩坏2 |
| `4` | 未定事件簿 |
| `5` | 大别野 |
| `6` | 崩坏：星穹铁道 |
| `8` | 绝区零 |

---

## 米游社商品兑换

米游社商品兑换功能支持使用米游币自动兑换商品，包括定时兑换和实时兑换两种模式。

### 功能特点

- **商品浏览**：支持按游戏分区浏览可兑换商品列表
- **实时状态**：显示商品库存、兑换时间、限购情况等实时信息
- **定时兑换**：支持设置兑换计划，到点自动兑换
- **重试机制**：支持配置重试时长和间隔，提高兑换成功率
- **多账号支持**：每个账号可配置独立的兑换计划

### 配置说明

在 `config.yaml` 中配置商品兑换功能：

```yaml
shop_exchange:
  enable: true
  retry_seconds: 20
  retry_interval: 0.4
  plans: []
```

### 兑换计划配置

| 字段 | 说明 | 示例 |
| --- | --- | --- |
| `goods_id` | 商品 ID | "12345" |
| `goods_name` | 商品名称（可选） | "原神礼包" |
| `account` | 执行兑换的账号名称 | "main" |
| `address_id` | 收货地址 ID（实物商品必需） | "67890" |
| `uid` | 游戏 UID（游戏内商品必需） | "100000001" |
| `region` | 游戏区服（游戏内商品必需） | "cn_gf01" |
| `game_biz` | 游戏业务标识（游戏内商品必需） | "hk4e_cn" |
| `exchange_at` | 兑换时间戳（秒） | 1700000000 |
| `enable` | 是否启用该计划 | true |
| `auto` | 是否自动执行 | true |

完整示例：

```yaml
shop_exchange:
  enable: true
  retry_seconds: 20
  retry_interval: 0.4
  plans:
    - goods_id: "12345"
      goods_name: "原神礼包"
      account: "main"
      uid: "100000001"
      region: "cn_gf01"
      game_biz: "hk4e_cn"
      exchange_at: 1700000000
      enable: true
      auto: true
```

兑换结果会通过配置的推送渠道通知。

---

## 定时签到配置

定时签到默认已开启。编辑 `config.yaml`：

```yaml
schedule:
  enable: true       # 默认已开启，设为 false 关闭
  time: "00:00"      # 每日执行时间
  jitter_minutes: 30  # 随机波动分钟数
```

| 设置 | 说明 |
| --- | --- |
| `enable` | 是否开启每日自动执行（默认 true） |
| `time` | 每天的基准执行时间 |
| `jitter_minutes` | 随机延后分钟数，用于分散请求 |

**APScheduler 说明**：插件使用 `nonebot-plugin-apscheduler` 管理定时任务，注册的是 APScheduler cron job。如果重启机器人，任务会按当前时间重新计算下次执行时间。

通过 `.env` 覆盖（优先级更高）：

```env
MYSDAILY_SCHEDULE_ENABLE=true
MYSDAILY_SCHEDULE_TIME=00:00
MYSDAILY_SCHEDULE_JITTER=30
```

修改后发送 `/myq reload` 即可重载配置。

---

## 推送设置

签到完成后可以通过多种渠道发送结果通知。如果只想失败时通知：

```yaml
push:
  error_only: true
```

### pushplus

```yaml
push:
  channels:
    - provider: pushplus
      enable: true
      token: "你的 token"
      topic: ""
```

### Telegram

```yaml
push:
  channels:
    - provider: telegram
      enable: true
      token: "bot token"
      chat_id: "chat id"
```

### 钉钉机器人

```yaml
push:
  channels:
    - provider: dingrobot
      enable: true
      webhook: "https://oapi.dingtalk.com/robot/send?access_token=..."
      secret: "SEC..."
```

### 飞书机器人

```yaml
push:
  channels:
    - provider: feishubot
      enable: true
      webhook: "https://open.feishu.cn/open-apis/bot/v2/hook/..."
```

### 邮箱

```yaml
push:
  channels:
    - provider: email
      enable: true
      smtp_host: "smtp.example.com"
      smtp_port: 465
      smtp_user: "name@example.com"
      smtp_password: "邮箱授权码"
      mail_from: "name@example.com"
      mail_to: "target@example.com"
      smtp_ssl: true
```

### QQ（OneBot HTTP）

如果你配置了 OneBot HTTP 访问，可以通过 `qq` 渠道推送：

```yaml
push:
  channels:
    - provider: qq
      enable: true
      base_url: "http://127.0.0.1:5700"
      access_token: ""
      target_type: "private"
      target_id: "123456789"
```

> 注意：手动触发签到时，结果会直接回发给触发者的 QQ 会话，无需配置推送渠道。推送渠道主要用于定时任务的结果通知。

---

## 验证码识别

项目默认不会自动处理验证码。验证码识别按渠道配置，当前只适配打码狗：

```yaml
captcha:
  max_retries: 3
  channels:
    - provider: damagou
      enable: false
      userkey: ""
      timeout: 60
```

| 设置 | 说明 |
| --- | --- |
| `max_retries` | 每次触发验证码后最多重新获取并识别的次数 |
| `channels[].provider` | 打码渠道，目前支持 `damagou` |
| `channels[].enable` | 是否启用该渠道 |
| `channels[].userkey` | 打码狗用户 `userkey` |
| `channels[].timeout` | 调用打码接口的超时时间，单位秒 |

识别、校验或提交失败时，会重新获取验证码并重试，最多执行 `max_retries` 次。

---

## 配置文件结构

默认放在插件目录：

```
nonebot_plugin_mysdaily/
├── config.yaml              # 账号、任务开关、调度、推送等配置（不含凭证）
├── data/
│   └── credentials.yaml    # 登录凭证（敏感，权限 600，勿提交仓库）
└── logs/
    └── mysdaily.log        # 运行日志
```

推荐把配置和凭证统一放到插件目录外，迁移时只需拷贝一个目录：

```
<bot目录>/data/mysdaily/
├── config.yaml
├── data/credentials.yaml
└── logs/mysdaily.log
```

在 `.env` 中指定：

```ini
MYSDAILY_CONFIG_PATH=/home/ubuntu/mybot/my_bot/data/mysdaily/config.yaml
```

- `config.yaml` 首次启动时自动从 `config.example.yaml` 复制生成
- `data/credentials.yaml` 存储登录凭证和云游戏 Token，权限自动收紧到 600
- `config.yaml` 只保存公开配置，**不包含** cookie/stoken 等凭证
- `logs/mysdaily.log` 记录每次签到的详细输出

## 常用设置

### 游戏社区签到

```yaml
games:
  enabled:
    - genshin
    - starrail
    - zzz
  black_list:
    genshin:
      - "100000001"
```

### 每日调度

```yaml
schedule:
  enable: true
  time: "00:00"
  jitter_minutes: 30
```

### 网络访问

如果需要从局域网或外网访问 OneBot 适配器，确保 `.env` 中的 `HOST` 设为 `0.0.0.0`。

---

## FAQ

### 扫码登录后凭证保存在哪里？

保存在配置文件同级的 `data/credentials.yaml`，文件权限为 600；`config.yaml` 只保存普通设置。

### 为什么 `config.yaml` 里看不到 cookie？

登录凭证会单独保存到 `data/credentials.yaml`，避免日常编辑或分享 `config.yaml` 时泄露账号。

### 怎么备份/迁移？

如果使用推荐的外部目录布局，直接拷贝 `<bot目录>/data/mysdaily/` 整个目录即可，里面同时包含配置、凭证和日志。

### 扫码登录没收到二维码？

扫码登录支持在私聊和群聊中使用。

### 定时签到没有执行？

请检查：

1. `config.yaml` 中 `schedule.enable` 是否为 `true`（默认已开启）
2. 当前时间是否已经过了今天的执行窗口
3. 机器人是否在运行
4. 发送 `/myq status` 查看调度状态
5. 查看 `logs/mysdaily.log` 确认调度日志

### 签到提示首次绑定怎么办？

部分游戏第一次绑定签到活动时，需要先在米游社或活动页面手动签到一次。手动完成后，后续再交给 MysDaily 执行。

### 遇到验证码怎么办？

默认不会自动处理验证码。遇到验证码时会跳过该项并写入日志。可以稍后手动签到，或降低米游币任务使用频率。

如果你有打码狗 `userkey`，可以在 `config.yaml` 中开启验证码识别。

### 米游币任务失败，但游戏社区签到正常？

这是可能的。米游币任务更容易受到验证码、风控和任务状态影响。建议先确保游戏社区签到稳定，再开启米游币任务。

### 可以添加多个账号吗？

可以。每个账号都需要分别扫码登录。不要重复添加同一个 UID。

### 修改配置后需要重启吗？

不一定。修改 `.env` 中的环境变量需要重启。修改 `config.yaml` 后，发送 `/myq reload` 即可重载配置和重新注册定时任务。

---

## 致谢

本项目的部分功能思路参考：

- [Womsxd/MihoyoBBSTools](https://github.com/Womsxd/MihoyoBBSTools)
- [jiarui666/mihoyo_qr_login](https://github.com/jiarui666/mihoyo_qr_login)

## Star History

<a href="https://www.star-history.com/?repos=marchen-orz%2FMiyoQian&type=date&legend=top-left">
 <picture>
   <source media="(prefers-color-scheme: dark)" srcset="https://api.star-history.com/chart?repos=marchen-orz/MiyoQian&type=date&theme=dark&legend=top-left&sealed_token=vhjwsuuACDb_LXawTSesqGkBuPYIJlyRBfjCPheEATOVtk6XKQgfA354iSfjKh8YZ4QCdB3axWHYABMpO0J401QGujQHvpHahsp6thneSwwrO-KLnOefX-uozkYik3m7fNZK3QSjokXuwKwg2V8dBT9puj0uGGplCs-ydFHzG8Mrx7YBoGYhfMUtKUYU" />
   <source media="(prefers-color-scheme: light)" srcset="https://api.star-history.com/chart?repos=marchen-orz/MiyoQian&type=date&legend=top-left&sealed_token=vhjwsuuACDb_LXawTSesqGkBuPYIJlyRBfjCPheEATOVtk6XKQgfA354iSfjKh8YZ4QCdB3axWHYABMpO0J401QGujQHvpHahsp6thneSwwrO-KLnOefX-uozkYik3m7fNZK3QSjokXuwKwg2V8dBT9puj0uGGplCs-ydFHzG8Mrx7YBoGYhfMUtKUYU" />
   <img alt="Star History Chart" src="https://api.star-history.com/chart?repos=marchen-orz/MiyoQian&type=date&legend=top-left&sealed_token=vhjwsuuACDb_LXawTSesqGkBuPYIJlyRBfjCPheEATOVtk6XKQgfA354iSfjKh8YZ4QCdB3axWHYABMpO0J401QGujQHvpHahsp6thneSwwrO-KLnOefX-uozkYik3m7fNZK3QSjokXuwKwg2V8dBT9puj0uGGplCs-ydFHzG8Mrx7YBoGYhfMUtKUYU" />
 </picture>
</a>

## 免责声明

本项目仅供学习和个人使用，请勿用于商业用途或违反米哈游、米游社相关用户协议的场景。

使用本项目产生的账号风险、数据丢失、任务失败、风控限制或其他后果均由使用者自行承担。请妥善保管账号凭证，不要将配置文件、日志文件或二维码图片公开分享。

如果你不同意以上内容，请不要使用本项目。

## 友链

- [linux.do](https://linux.do/) 学AI来L站~
