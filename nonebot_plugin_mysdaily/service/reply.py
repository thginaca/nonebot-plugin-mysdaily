# -*- coding: utf-8 -*-
"""把任务原始输出整理成 QQ 友好的签到结果回复。

任务层输出的原始行是给日志和推送模板用的（`[原神] 旅行者(100000001) 签到成功 …`、
`== 云游戏签到 ==` 这类），直接回发到 QQ 又长又乱。这里按账号 → 模块重新归位：

    ⚠️ 签到完成 · 共 2 个账号
    🕐 12-02 09:20

    👤 main（QQ 2816679028）
    🎮 游戏签到　成功 2 · 跳过 1
    　✅ 原神 · 旅行者 「原石」x20
    　✅ 崩坏：星穹铁道 · 开拓者 「星琼」x20（今日已签）
    　⏭️ 绝区零 · 铃 首次绑定，请先手动签到一次
    ☁️ 云游戏　成功 1
    　✅ 云原神 +15 分钟
    　· 云原神 免费时长 1小时15分钟 · 米云币 3
    💰 米游币　今日 150/150（+30）

    👤 alt（QQ 2816679028）
    🔑 凭据失效：stoken 不是 V2 版本
    　→ 重新扫码：/myq login alt
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime
from typing import Iterable

ACCOUNT_HEADER = re.compile(r"^#\s*账号\s*\d+\s*/\s*\d+\s*[:：]\s*(?P<who>.+?)\s*$")
ROLE_LINE = re.compile(r"^\[(?P<game>[^\]]+)\]\s*(?P<body>.+)$")
# 昵称里不含括号；括号内只认 6 位以上纯数字，避免把错误码 (10001) 当成 uid
ROLE_BODY = re.compile(r"^(?P<nick>[^（(]+?)\s*\((?P<uid>\d{6,})\)\s*(?P<message>.*)$")

CREDENTIAL_PREFIX = "⚠️ 凭据失效："
GAME_COUNT_PREFIXES = ("游戏签到：", "游戏签到汇总：", "游戏社区签到汇总：")
CLOUD_COUNT_PREFIX = "云游戏签到汇总："
BBS_COUNT_PREFIX = "米游币任务汇总："

# 纯噪声：模块分隔线、进行中的提示、与进度行重复的“已完成”文案、汇总项（详情行已单独展示）
NOISE_PREFIXES = ("==", "正在", "今日任务已完成")
NOISE_SUFFIXES = ("已完成，跳过",)
NOISE_ITEM_PREFIXES = ("云游戏成功项：", "云游戏失败项：", "米游币成功项：", "米游币失败项：")

CLOUD_GAIN = re.compile(r"^(?P<name>\S+) 签到成功，获得 (?P<minutes>\d+) 分钟免费时长$")
CLOUD_DONE = re.compile(r"^(?P<name>\S+) 今日已签到或免费时长已达上限$")
CLOUD_FAIL = re.compile(r"^(?P<name>\S+) 签到失败: (?P<reason>.+)$")
CLOUD_WALLET = re.compile(
    r"^(?P<name>\S+) 当前免费时长 (?P<free>[^，]+)，畅玩卡状态 (?P<card>[^，]+)，"
    r"拥有(?P<coin_name>\S+) (?P<coin>\d+) 枚$"
)
BBS_PROGRESS = re.compile(
    r"^米游币今日进度：已获得 (?P<got>\d+)，还可获得 (?P<left>\d+)，预计总共可获得 (?P<total>\d+)$"
)
BBS_SIGNED = re.compile(r"^(?P<forum>\S+) 社区签到成功$")
BBS_SIGN_CAPTCHA = re.compile(r"^(?P<forum>\S+) 社区签到触发验证码，已跳过$")
COUNTS = re.compile(r"(成功|失败|跳过)\s*(\d+)")

FOOTER_HINT = "…（内容过长已截断，完整记录见 logs/mysdaily.log）"


@dataclass
class _Block:
    """一个账号的渲染素材，按模块分桶。"""

    label: str = ""
    credential: list[str] = field(default_factory=list)
    game_counts: str = ""
    game: list[str] = field(default_factory=list)
    cloud_counts: str = ""
    cloud: list[str] = field(default_factory=list)
    bbs_progress: str = ""
    bbs_counts: str = ""
    bbs: list[str] = field(default_factory=list)
    other: list[str] = field(default_factory=list)


def build_reply(
    lines: Iterable[str],
    success: bool,
    command: str = "myq",
    limit: int = 3500,
    now: datetime | None = None,
) -> str:
    """把任务输出整理成一条 QQ 回复文本。"""
    blocks = _parse(list(lines))
    stamp = (now or datetime.now()).strftime("%m-%d %H:%M")
    icon = "✅" if success else "⚠️"
    accounts = sum(1 for block in blocks if block.label)
    head = f"{icon} 签到完成" + (f" · 共 {accounts} 个账号" if accounts > 1 else "")
    parts = [f"{head}\n🕐 {stamp}"]
    parts.extend(_render_block(block, command) for block in blocks)
    text = _fit([part for part in parts if part], limit)
    return text or head


def _parse(lines: list[str]) -> list[_Block]:
    blocks: list[_Block] = [_Block()]
    for raw in lines:
        line = raw.strip()
        if not line:
            continue
        header = ACCOUNT_HEADER.match(line)
        if header:
            if blocks[-1].label or _has_content(blocks[-1]):
                blocks.append(_Block())
            blocks[-1].label = header.group("who").strip()
            continue
        block = blocks[-1]
        if line.startswith(CREDENTIAL_PREFIX):
            block.credential.append(line.removeprefix(CREDENTIAL_PREFIX).strip())
        elif line.startswith(GAME_COUNT_PREFIXES):
            block.game_counts = _counts(line, GAME_COUNT_PREFIXES)
        elif line.startswith(CLOUD_COUNT_PREFIX):
            block.cloud_counts = _counts(line, (CLOUD_COUNT_PREFIX,))
        elif line.startswith(BBS_COUNT_PREFIX):
            block.bbs_progress = _bbs_progress(line)
            # 只保留失败数：正常日子里“已完成跳过的任务”只是噪声
            block.bbs_counts = _counts(line, (BBS_COUNT_PREFIX,), keys=("失败",))
        elif line.startswith(NOISE_ITEM_PREFIXES) or line.startswith(NOISE_PREFIXES):
            continue
        elif line.endswith(NOISE_SUFFIXES):
            continue
        elif ROLE_LINE.match(line):
            block.game.append(_render_role(line))
        elif (cloud := _render_cloud(line)) is not None:
            block.cloud.append(cloud)
        elif (bbs := _render_bbs(line)) is not None:
            block.bbs.append(bbs)
        elif BBS_PROGRESS.match(line):
            block.bbs_progress = block.bbs_progress or _bbs_progress(line)
        else:
            block.other.append(line)
    return [block for block in blocks if block.label or _has_content(block)]


def _has_content(block: _Block) -> bool:
    return any(
        (
            block.credential,
            block.game_counts,
            block.game,
            block.cloud_counts,
            block.cloud,
            block.bbs_progress,
            block.bbs_counts,
            block.bbs,
            block.other,
        )
    )


def _render_block(block: _Block, command: str) -> str:
    lines: list[str] = []
    if block.label:
        lines.append(_title(block.label))
    lines.extend(_render_credential(reason, block.label, command) for reason in block.credential)
    if block.game or block.game_counts:
        lines.append(_module("🎮 游戏签到", block.game_counts))
        lines.extend(block.game)
    if block.cloud or block.cloud_counts:
        lines.append(_module("☁️ 云游戏", block.cloud_counts))
        lines.extend(block.cloud)
    if block.bbs or block.bbs_progress or block.bbs_counts:
        lines.append(_module("💰 米游币", block.bbs_counts, block.bbs_progress))
        lines.extend(block.bbs)
    for item in block.other:
        lines.append(_render_other(item, indent=bool(block.label)))
    return "\n".join(lines)


def _title(label: str) -> str:
    if "/" in label:
        qq, name = label.split("/", 1)
        return f"👤 {name.strip()}（QQ {qq.strip()}）"
    return f"👤 {label}"


def _module(title: str, *details: str) -> str:
    extras = [detail for detail in details if detail]
    return f"{title}　" + " ｜ ".join(extras) if extras else title


def _counts(line: str, prefixes: tuple[str, ...], keys: tuple[str, ...] = ("成功", "失败", "跳过")) -> str:
    body = _strip_prefix(line, prefixes)
    found = {name: int(value) for name, value in COUNTS.findall(body)}
    parts = [f"{name} {found[name]}" for name in keys if found.get(name)]
    return " · ".join(parts)


def _bbs_progress(line: str) -> str:
    got = re.search(r"实际已获得\s*(\d+)", line) or re.search(r"已获得\s*(\d+)", line)
    total = re.search(r"今日总共可获得\s*(\d+)", line) or re.search(r"预计总共可获得\s*(\d+)", line)
    if not got or not total:
        return ""
    text = f"今日 {got.group(1)}/{total.group(1)}"
    gained = re.search(r"本次新增\s*(\d+)", line)
    if gained and int(gained.group(1)) > 0:
        text += f"（+{gained.group(1)}）"
    return text


def _render_role(line: str) -> str:
    outer = ROLE_LINE.match(line)
    if not outer:
        return f"　{line}"
    game = outer.group("game").strip()
    body = outer.group("body").strip()
    inner = ROLE_BODY.match(body)
    if inner:
        who = f"{game} · {inner.group('nick').strip()}"
        message = inner.group("message").strip()
    else:
        who = game
        message = body
    icon, text = _role_state(message)
    return f"　{icon} {who} {text}".rstrip()


def _role_state(message: str) -> tuple[str, str]:
    if message.startswith("签到成功"):
        return "✅", message.removeprefix("签到成功").strip()
    if message.startswith("已签到"):
        return "✅", f"{message.removeprefix('已签到').strip()}（今日已签）"
    if message.startswith("签到失败"):
        return "❌", message.removeprefix("签到失败").lstrip(":： ").strip()
    if message.startswith("首次绑定"):
        return "⏭️", message
    if message.startswith("触发验证码"):
        return "⚠️", message
    if "凭据失效" in message:
        return "🔑", message
    if "异常" in message or "失败" in message:
        return "❌", message
    return "·", message


def _render_cloud(line: str) -> str | None:
    if match := CLOUD_GAIN.match(line):
        return f"　✅ {match.group('name')} +{match.group('minutes')} 分钟"
    if match := CLOUD_DONE.match(line):
        return f"　✅ {match.group('name')} 今日已签到"
    if match := CLOUD_FAIL.match(line):
        return f"　❌ {match.group('name')} {match.group('reason')}"
    if match := CLOUD_WALLET.match(line):
        details = [f"免费时长 {match.group('free')}", f"{match.group('coin_name')} {match.group('coin')}"]
        if match.group("card") not in {"未开通", "未拥有", ""}:
            details.insert(1, f"畅玩卡 {match.group('card')}")
        return f"　· {match.group('name')} " + " · ".join(details)
    return None


def _render_bbs(line: str) -> str | None:
    if match := BBS_SIGNED.match(line):
        return f"　✅ {match.group('forum')} 社区签到"
    if match := BBS_SIGN_CAPTCHA.match(line):
        return f"　⚠️ {match.group('forum')} 社区签到需验证码"
    return None


def _render_credential(reason: str, label: str, command: str) -> str:
    # 任务层可能已经在原因后面拼了“请重新扫码登录（/myq login）”，这里统一去掉再重新给提示
    reason = re.sub(r"[，,]?请重新扫码登录（?/[^）]*）?$", "", reason).strip()
    alias = label.rsplit("/", 1)[-1].strip() if "/" in label else label.strip()
    hint = f"/{command} login {alias}" if alias else f"/{command} login"
    return f"🔑 凭据失效：{reason}\n　→ 重新扫码：{hint}"


def _render_other(line: str, indent: bool = True) -> str:
    text = line if not indent else f"　{line}"
    if "异常" in line or "失败" in line:
        return f"　❌ {line}"
    return text


def _strip_prefix(line: str, prefixes: tuple[str, ...]) -> str:
    for prefix in prefixes:
        if line.startswith(prefix):
            return line[len(prefix):]
    return line


def _fit(blocks: list[str], limit: int) -> str:
    """按整块累加，超出长度时整块丢弃，避免把某个账号截成半截。"""
    budget = limit - len(FOOTER_HINT) - 1
    kept: list[str] = []
    used = 0
    for block in blocks:
        extra = len(block) + (2 if kept else 0)
        if kept and used + extra > budget:
            break
        kept.append(block)
        used += extra
    text = "\n\n".join(kept).strip()
    if len(kept) < len(blocks):
        text += "\n" + FOOTER_HINT
    if len(text) > limit:
        text = text[: max(budget, 0)].rstrip() + "\n" + FOOTER_HINT
    return text
