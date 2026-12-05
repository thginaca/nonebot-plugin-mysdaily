# -*- coding: utf-8 -*-
"""QQ 指令处理器。

权限：任何人可触发所有指令。
所有指令自动按发送者 QQ 号筛选账号，用户只能操作自己绑定的账号。
一个 QQ 号可绑定多个米游社账号，通过别名或序号区分。

指令支持中文口语说法（前缀默认 `myq`，可通过 .env 的 MYSDAILY_COMMAND 修改）：
    /myq                      显示帮助
    /myq 签到 [账号|游戏]      执行签到（不填则我的全部账号）
    /myq 我的账号             查看账号状态（同 status）
    /myq 绑定 [别名]          扫码登录绑定米游社（同 login）
    /myq 删除 [序号|别名]      解绑账号（会二次确认；不带参数则列出账号供选择）
    /myq 开启/关闭 游戏|云游戏|米游币
    /myq 重载                 重载配置与定时任务
    /myq 全体签到             [Bot主] 一键执行全体签到
    /myq 全体状态 [QQ号]      [Bot主] 查看所有人/指定QQ账号状态
    /myq 全体删除 <序号|QQ号|UID> [Bot主] 删除任意账号
"""

from __future__ import annotations

import asyncio
import base64
import difflib
import hashlib
import io
import re
import time
from typing import Any, Optional

import qrcode
from nonebot import on_command, on_message
from nonebot.permission import SUPERUSER
from nonebot.adapters.onebot.v11 import (
    Bot,
    Message,
    MessageEvent,
    MessageSegment,
)
from nonebot.log import logger
from nonebot.params import CommandArg

from .auth.login import QRLogin
from .core import cookies
from .core.config import (
    delete_account,
    find_user_account,
    load_config,
    save_config,
    upsert_account,
)
from .core.http import ApiClient
from .tasks.games import GameCheckin

from .runner import get_runtime
from .scheduler import reload_daily_job


# ---------------------------------------------------------------------------
# 权限：任何人可触发
# ---------------------------------------------------------------------------
ANYONE = None


# ---------------------------------------------------------------------------
# 子命令 / 游戏别名
# ---------------------------------------------------------------------------
SUBCOMMAND_ALIASES: dict[str, str] = {
    # 签到
    "run": "run", "执行": "run", "签到": "run", "打卡": "run",
    "执行签到": "run", "帮我签到": "run",
    # 状态
    "status": "status", "st": "status", "状态": "status",
    "我的账号": "status", "我的帐号": "status", "账号": "status",
    "帐号": "status", "账号状态": "status", "查看账号": "status",
    # 登录
    "login": "login", "登录": "login", "扫码": "login",
    "绑定": "login", "绑定账号": "login", "添加账号": "login",
    # 删除
    "delete": "delete", "del": "delete", "删除": "delete",
    "删除账号": "delete", "删号": "delete", "解绑": "delete",
    # 开关
    "toggle": "toggle", "开关": "toggle", "设置": "toggle",
    # 重载
    "reload": "reload", "重载": "reload", "刷新": "reload",
    # 帮助
    "help": "help", "帮助": "help", "?": "help", "？": "help", "说明": "help",
    # Bot 主
    "runall": "runall", "全体签到": "runall", "全部签到": "runall",
    "所有人签到": "runall",
    "statusall": "statusall", "全体状态": "statusall", "所有人状态": "statusall",
    "deleteall": "deleteall", "全体删除": "deleteall",
}

GAME_ALIASES: dict[str, str] = {
    "原神": "genshin", "genshin": "genshin",
    "星铁": "starrail", "崩铁": "starrail", "星穹铁道": "starrail",
    "崩坏星穹铁道": "starrail", "starrail": "starrail",
    "绝区零": "zzz", "zzz": "zzz",
    "崩坏3": "honkai3", "崩3": "honkai3", "honkai3": "honkai3",
    "未定": "tears", "未定事件簿": "tears", "tears": "tears",
    "崩坏2": "honkai2", "崩2": "honkai2", "崩坏学园2": "honkai2",
    "honkai2": "honkai2",
}

GAME_NAMES = "原神 / 星铁 / 绝区零 / 崩坏3 / 未定 / 崩坏2"
ALL_WORDS = {"全部", "所有", "全体", "all", "*"}

RUN_ONLY_GAMES = {"--games", "--games-only", "-g", "仅游戏", "只看游戏", "只签到游戏"}
RUN_ONLY_BBS = {"--bbs", "--bbs-only", "-b", "仅米游币", "只做米游币", "只要米游币", "社区任务"}
RUN_GAME_FLAGS = {"--game", "--游戏", "-game"}

# 危险操作的二次确认状态：(QQ, 会话) -> {action, stage, name, uid, ts}
_PENDING: dict[str, dict[str, Any]] = {}
PENDING_TTL = 120

# 签到状态查询缓存：账号指纹 -> (查询时间, 结果)，避免反复查看触发风控
_STATUS_CACHE: dict[str, tuple[float, tuple[dict[str, Any], str]]] = {}
STATUS_CACHE_TTL = 60

# 手动签到冷却：QQ -> 上次开始时间
_LAST_RUN: dict[str, float] = {}
RUN_COOLDOWN = 60

# 登录串行锁：QQ -> 是否正在扫码
_LOGIN_BUSY: dict[str, bool] = {}


def _normalize(token: str) -> str:
    """去掉首尾空白和常见标点并转小写，方便口语化匹配。"""
    return token.strip().strip("，,。.!！?？、～~").lower()


def _user_accounts(config: dict[str, Any], qq_user_id: str) -> list[dict[str, Any]]:
    return [
        acc for acc in config.get("accounts", [])
        if str(acc.get("qq_user_id") or "") == str(qq_user_id)
    ]


def _account_label(account: dict[str, Any]) -> str:
    name = str(account.get("name") or "main")
    uid = str(account.get("stuid") or "")
    return f"{name}（UID {uid}）" if uid else name


def _account_menu(accounts: list[dict[str, Any]]) -> str:
    return "\n".join(
        f"{index}. {_account_label(account)}"
        for index, account in enumerate(accounts, start=1)
    )


def _match_game(token: str, config: dict[str, Any], qq_user_id: str) -> Optional[str]:
    """把口语化的游戏名转成配置里的 key；用户有同名账号时优先当账号处理。"""
    key = GAME_ALIASES.get(_normalize(token))
    if not key:
        return None
    if any(str(acc.get("name") or "") == token.strip() for acc in _user_accounts(config, qq_user_id)):
        return None
    return key


def _resolve_account(config: dict[str, Any], qq_user_id: str, key: str) -> Optional[dict[str, Any]]:
    """按序号 / 别名 / UID 定位账号；返回 None 表示用户指定了「全部」。"""
    text = key.strip()
    match = re.fullmatch(r"第?(\d+)[个号]?", text)
    if match:
        text = match.group(1)
    if _normalize(text) in ALL_WORDS:
        return None
    return find_user_account(config, qq_user_id, text)


def _session_key(event: MessageEvent) -> str:
    try:
        return str(event.get_session_id())
    except Exception:
        return str(event.user_id)


def _set_pending(event: MessageEvent, **state: Any) -> None:
    _PENDING[_session_key(event)] = {**state, "ts": time.monotonic()}


def _clear_pending(event: MessageEvent) -> None:
    _PENDING.pop(_session_key(event), None)


def _take_pending(event: MessageEvent) -> Optional[dict[str, Any]]:
    key = _session_key(event)
    state = _PENDING.get(key)
    if state is None:
        return None
    if time.monotonic() - float(state.get("ts") or 0) > PENDING_TTL:
        _PENDING.pop(key, None)
        return None
    return state


def _cooldown_remaining(event: MessageEvent) -> int:
    """距离上次手动签到还需要等待多少秒，0 表示可以执行。"""
    last = _LAST_RUN.get(str(event.user_id))
    if last is None:
        return 0
    remain = RUN_COOLDOWN - (time.monotonic() - last)
    return max(int(remain) + 1, 0) if remain > 0 else 0


def _mark_run(event: MessageEvent) -> None:
    _LAST_RUN[str(event.user_id)] = time.monotonic()


def _status_cache_key(account: dict[str, Any]) -> str:
    """账号标识 + cookie 指纹，凭证变化时自动失效。"""
    cookie = str(account.get("cookie") or "")
    return "|".join(
        (
            str(account.get("stuid") or ""),
            str(account.get("qq_user_id") or ""),
            str(account.get("name") or ""),
            hashlib.md5(cookie.encode("utf-8")).hexdigest(),
        )
    )



# ---------------------------------------------------------------------------
# 子命令处理
# ---------------------------------------------------------------------------
def _help_text(command: str) -> str:
    return (
        f"mysdaily 帮助（前缀 /{command}）\n"
        "\n【常用】\n"
        f"  /{command} 签到               给我的全部账号签到\n"
        f"  /{command} 签到 小号          只签某个账号（也可用序号：/{command} 签到 2）\n"
        f"  /{command} 签到 原神          只签某个游戏\n"
        f"  /{command} 我的账号           查看账号、今日签到状态和任务开关\n"
        f"  /{command} 绑定 [别名]        扫码绑定米游社账号\n"
        f"  /{command} 删除 [序号|别名]    解绑账号（不带参数会列出账号让你选）\n"
        f"  /{command} 开启 游戏|云游戏|米游币\n"
        f"  /{command} 关闭 游戏|云游戏|米游币\n"
        "\n【签到可选参数】\n"
        "  --games / 仅游戏        只跑游戏社区签到\n"
        "  --bbs / 仅米游币        只跑米游币任务\n"
        f"  --game 游戏名           指定游戏（{GAME_NAMES}）\n"
        "\n【Bot 主】\n"
        f"  /{command} 我的账号 [QQ号]     自动查看全体账号（同全体状态）\n"
        f"  /{command} 全体签到\n"
        f"  /{command} 全体状态 [QQ号]\n"
        f"  /{command} 全体删除 <序号|QQ号|UID>\n"
        f"  /{command} 重载\n"
        "\n英文指令（run/status/login/delete/toggle/reload）同样可用。"
    )


def _parse_run_args(
    args: list[str],
    config: dict[str, Any],
    qq_user_id: str,
) -> tuple[Optional[dict[str, Any]], str]:
    """解析签到参数，返回 (结果, 错误提示)。结果字段为 None 表示未指定。"""
    account_key: Optional[str] = None
    games_only = False
    bbs_only = False
    only_games: list[str] = []
    index = 0
    while index < len(args):
        token = args[index]
        low = _normalize(token)
        if low in RUN_ONLY_GAMES:
            games_only = True
        elif low in RUN_ONLY_BBS:
            bbs_only = True
        elif low in RUN_GAME_FLAGS:
            if index + 1 >= len(args):
                return None, "参数 --game 后面要跟游戏名，例如：--game 原神"
            name = args[index + 1]
            game = GAME_ALIASES.get(_normalize(name))
            if not game:
                return None, f"不认识的游戏「{name}」，可选：{GAME_NAMES}"
            only_games.append(game)
            index += 1
        elif token.startswith("-"):
            return None, (
                f"不认识的参数「{token}」\n"
                "可用：--games（仅游戏）、--bbs（仅米游币）、--game 原神"
            )
        else:
            game = _match_game(token, config, qq_user_id)
            if game:
                only_games.append(game)
            elif account_key is None:
                account_key = token
            else:
                return None, f"无法理解「{token}」：一次只能指定一个账号或一个游戏"
        index += 1

    if only_games:
        games_only = True
    if games_only and bbs_only:
        return None, "「仅游戏」和「仅米游币」不能同时使用"
    return {
        "account_key": account_key,
        "games_only": games_only,
        "bbs_only": bbs_only,
        "only_games": only_games,
    }, ""


async def _handle_run(bot: Bot, event: MessageEvent, args: list[str]) -> None:
    runtime = get_runtime()
    qq_user_id = str(event.user_id)
    config = runtime.load_config()
    user_accounts = _user_accounts(config, qq_user_id)
    if not user_accounts:
        await bot.send(event, f"你还没有绑定账号，先发送 /{plugin_config_command()} 绑定")
        return

    parsed, error = _parse_run_args(args, config, qq_user_id)
    if error:
        await bot.send(event, error)
        return
    assert parsed is not None

    account_key = parsed["account_key"]
    account = None
    target_desc = "全部账号"
    if account_key and _normalize(account_key) not in ALL_WORDS:
        try:
            acc = _resolve_account(config, qq_user_id, account_key)
        except ValueError as exc:
            await bot.send(event, f"{exc}\n你的账号：\n{_account_menu(user_accounts)}")
            return
        if acc is not None:
            account = acc.get("stuid") or acc.get("name")
            target_desc = _account_label(acc)

    game_names = {
        "genshin": "原神", "starrail": "星铁", "zzz": "绝区零",
        "honkai3": "崩坏3", "tears": "未定", "honkai2": "崩坏2",
    }
    if parsed["only_games"]:
        target_desc += " · " + "、".join(game_names.get(g, g) for g in parsed["only_games"])
    if parsed["bbs_only"]:
        target_desc += " · 仅米游币"

    remain = _cooldown_remaining(event)
    if remain > 0:
        await bot.send(event, f"刚执行过签到，请 {remain} 秒后再试")
        return

    await bot.send(event, f"⏳ 开始签到（{target_desc}），请稍候…")
    _mark_run(event)
    await runtime.run_and_notify(
        bot,
        event,
        account=account,
        games_only=parsed["games_only"],
        bbs_only=parsed["bbs_only"],
        only_games=parsed["only_games"] or None,
        reply=True,
        qq_user_id=qq_user_id,
    )


def _query_sign_status(
    config: dict[str, Any],
    accounts: list[dict[str, Any]],
) -> list[tuple[dict[str, Any], str]]:
    """同步查询多个账号的游戏签到状态（在 executor 中执行，带 60 秒缓存）。"""
    results: list[tuple[dict[str, Any], str]] = []
    now = time.monotonic()
    with ApiClient(timeout=15.0) as client:
        for account in accounts:
            if not account.get("cookie"):
                results.append(({}, "未绑定凭证，请先重新绑定"))
                continue
            cache_key = _status_cache_key(account)
            cached = _STATUS_CACHE.get(cache_key)
            if cached is not None and now - cached[0] < STATUS_CACHE_TTL:
                results.append(cached[1])
                continue
            try:
                result = GameCheckin(client, config, account).query_status()
            except Exception as exc:
                result = ({}, f"查询异常：{exc}")
            _STATUS_CACHE[cache_key] = (time.monotonic(), result)
            results.append(result)
    # 简单清理，避免缓存无限增长
    if len(_STATUS_CACHE) > 200:
        for key, (ts, _value) in list(_STATUS_CACHE.items()):
            if now - ts >= STATUS_CACHE_TTL:
                _STATUS_CACHE.pop(key, None)
    return results


def _format_game_status(games: dict[str, Any], error: str) -> list[str]:
    """把单个账号的游戏签到状态整理成若干行。"""
    if error:
        return [f"⚠️ {error}"]
    if not games:
        return ["（未启用游戏签到）"]
    lines: list[str] = []
    for name, data in games.items():
        if data.get("error"):
            lines.append(f"{name}：⚠️ {data['error']}")
            continue
        roles = data.get("roles") or []
        if not roles:
            lines.append(f"{name}：未绑定角色")
            continue
        parts = []
        for role in roles:
            if role.get("error"):
                parts.append(f"{role.get('nickname', '')} ⚠️ {role['error']}")
            else:
                mark = "✅已签" if role.get("signed") else "❌未签"
                parts.append(f"{role.get('nickname', '')} {mark}")
        lines.append(f"{name}：" + "、".join(parts))
    return lines


async def _handle_status(bot: Bot, event: MessageEvent, args: list[str]) -> None:
    """查看账号与实时签到状态。

    Bot 主自动查看全体账号（等同于 statusall），普通用户只看自己的账号。
    """
    runtime = get_runtime()
    config = runtime.load_config()
    qq_user_id = str(event.user_id)
    command = plugin_config_command()
    is_superuser = await SUPERUSER(bot, event)

    show_qq = False
    if is_superuser:
        accounts = list(config.get("accounts", []))
        filter_qq = args[0].strip() if args else ""
        if filter_qq.lower().startswith("qq"):
            filter_qq = filter_qq[2:].strip()
        if filter_qq:
            if not filter_qq.isdigit():
                await bot.send(event, f"QQ 号应为纯数字，例如：/{command} 我的账号 123456")
                return
            accounts = [
                acc for acc in accounts
                if str(acc.get("qq_user_id") or "") == filter_qq
            ]
            if not accounts:
                await bot.send(event, f"QQ {filter_qq} 没有绑定账号")
                return
            header = f"【QQ {filter_qq} 的账号】共 {len(accounts)} 个"
        else:
            header = f"【全体账号】共 {len(accounts)} 个"
        show_qq = True
    else:
        accounts = _user_accounts(config, qq_user_id)
        header = f"👤 我的账号（{len(accounts)} 个）"
        if args:
            await bot.send(event, f"你是普通用户，只能查看自己的账号；发送 /{command} 我的账号 即可")
            return

    if not accounts:
        await bot.send(event, f"你还没有绑定账号，先发送 /{command} 绑定")
        return

    await bot.send(event, "⏳ 正在查询签到状态，请稍候…")
    loop = asyncio.get_running_loop()
    if config.get("features", {}).get("game_checkin", True):
        before = [str(acc.get("cookie") or "") for acc in accounts]
        results = await loop.run_in_executor(None, _query_sign_status, config, accounts)
        # 只有查询过程中真的续期了凭证才落盘，避免覆盖并发任务写入的新凭证
        after = [str(acc.get("cookie") or "") for acc in accounts]
        if before != after:
            save_config(runtime.config_path, config)
    else:
        results = [({}, "") for _ in accounts]

    lines = [header]
    for index, (account, (games, error)) in enumerate(zip(accounts, results), start=1):
        name = str(account.get("name") or "main")
        uid = str(account.get("stuid") or "")
        qq_id = str(account.get("qq_user_id") or "")
        display = f"{qq_id}/{name}" if show_qq and qq_id else name
        uid_text = f" · UID {uid}" if uid else ""
        lines.append(f"{index}. {display}{uid_text}")
        for status_line in _format_game_status(games, error):
            lines.append(f"   {status_line}")

    features = config.get("features", {})
    games_enabled = config.get("games", {}).get("enabled", [])
    cloud_games = config.get("cloud_games", {}).get("enabled", [])
    game_names = {
        "genshin": "原神", "starrail": "星铁", "zzz": "绝区零",
        "honkai3": "崩坏3", "tears": "未定", "honkai2": "崩坏2",
    }
    lines.append("\n🎮 任务开关")
    lines.append(
        f"游戏签到：{'开' if features.get('game_checkin') else '关'}"
        f"（{'、'.join(game_names.get(g, g) for g in games_enabled) or '未选择'}）"
    )
    lines.append(
        f"云游戏：{'开' if features.get('cloud_game_checkin') else '关'}"
        f"（{'、'.join(cloud_games) or '未选择'}）"
    )
    lines.append(f"米游币：{'开' if features.get('bbs_tasks') else '关'}")

    from .scheduler import resolve_schedule
    from . import plugin_config

    enable, time_str, jitter = resolve_schedule(config, plugin_config)
    if enable:
        jitter_text = f"，随机波动 ±{jitter} 分钟" if jitter > 0 else ""
        lines.append(f"\n⏰ 定时任务：每天 {time_str} 自动执行{jitter_text}")
    else:
        lines.append("\n⏰ 定时任务：未启用（可在 config.yaml 的 schedule.enable 打开）")

    if runtime.running:
        lines.append("\n⏳ 当前有任务正在执行")

    if not show_qq:
        lines.append(
            f"\n提示：/{command} 签到           全部账号\n"
            f"　　　/{command} 签到 2         只签第 2 个\n"
            f"　　　/{command} 签到 原神      只签原神"
        )
    await bot.send(event, "\n".join(lines))


async def _handle_statusall(bot: Bot, event: MessageEvent, args: list[str]) -> None:
    """Bot 主专用：与 status 等价（status 对 Bot 主也会显示全体账号）。"""
    await _handle_status(bot, event, args)


async def _handle_deleteall(bot: Bot, event: MessageEvent, args: list[str]) -> None:
    """Bot 主专用：删除任意账号（按全局序号 / QQ号 / UID / 子账号名）。"""
    if not args:
        await bot.send(event, "用法: deleteall <序号|QQ号|UID|子账号名>\n先用 statusall 查看全局序号")
        return
    runtime = get_runtime()
    config = runtime.load_config()
    accounts = config.get("accounts", [])
    if not accounts:
        await bot.send(event, "当前没有任何账号")
        return
    key = args[0].strip()
    target = None
    # 1. 全局序号（statusall 显示的序号）
    if key.isdigit():
        idx = int(key)
        if 1 <= idx <= len(accounts):
            target = accounts[idx - 1]
    # 2. UID
    if target is None:
        for acc in accounts:
            if str(acc.get("stuid") or "") == key:
                target = acc
                break
    # 3. QQ 号（删除该 QQ 的第一个账号，提示用序号精确删）
    if target is None:
        matched = [a for a in accounts if str(a.get("qq_user_id") or "") == key]
        if len(matched) == 1:
            target = matched[0]
        elif len(matched) > 1:
            qq_idx_start = accounts.index(matched[0]) + 1
            names = [m.get("name", "") for m in matched]
            await bot.send(
                event,
                f"QQ {key} 绑定了多个账号: {', '.join(names)}\n"
                f"请用全局序号精确删除（statusall 中第 {qq_idx_start}~{qq_idx_start + len(matched) - 1} 个）",
            )
            return
    # 4. 子账号名（全局唯一时直接删，多个同名时提示用序号）
    if target is None:
        matched = [a for a in accounts if a.get("name") == key]
        if len(matched) == 1:
            target = matched[0]
        elif len(matched) > 1:
            idxs = [accounts.index(m) + 1 for m in matched]
            qqs = [str(m.get("qq_user_id") or "") for m in matched]
            await bot.send(
                event,
                f"存在 {len(matched)} 个名为「{key}」的账号（分属 QQ: {', '.join(qqs)}）\n"
                f"请用全局序号精确删除: {idxs}",
            )
            return
    if target is None:
        await bot.send(event, f"未找到账号: {key}")
        return

    name = target.get("name", "")
    uid = target.get("stuid", "")
    qq = target.get("qq_user_id", "")
    _set_pending(
        event, action="deleteall", stage="confirm", name=name, uid=uid, qq=qq
    )
    await bot.send(
        event,
        f"确认删除账号「{name}」(UID: {uid}, QQ: {qq})？\n"
        "回复「确认」删除，回复「取消」退出",
    )


async def _handle_runall(bot: Bot, event: MessageEvent) -> None:
    """Bot 主专用：执行全体账号签到。"""
    runtime = get_runtime()
    config = runtime.load_config()
    if not config.get("accounts"):
        await bot.send(event, "当前没有任何账号")
        return

    remain = _cooldown_remaining(event)
    if remain > 0:
        await bot.send(event, f"刚执行过签到，请 {remain} 秒后再试")
        return

    await bot.send(event, "⏳ 开始执行全体签到任务，请稍候…")
    _mark_run(event)
    await runtime.run_and_notify(
        bot,
        event,
        account=None,
        reply=True,
    )


async def _handle_login(bot: Bot, event: MessageEvent, args: list[str]) -> None:
    """同一个 QQ 同时只允许一个扫码流程，避免重复挂起二维码和连接。"""
    qq_user_id = str(event.user_id)
    if _LOGIN_BUSY.get(qq_user_id):
        await bot.send(event, "你有一个扫码登录正在进行，请先完成或稍后再试")
        return
    _LOGIN_BUSY[qq_user_id] = True
    try:
        await _login_flow(bot, event, args)
    finally:
        _LOGIN_BUSY.pop(qq_user_id, None)


async def _login_flow(bot: Bot, event: MessageEvent, args: list[str]) -> None:
    """扫码登录：在执行器中跑同步 QRLogin，把二维码图片发给触发者。

    首个账号默认别名 main；已经绑定过账号时必须显式指定别名，
    避免默认 main 撞车、扫完码才被拒绝。
    一个 QQ 号可绑定多个米游社账号，通过不同别名区分。
    """
    runtime = get_runtime()
    config = runtime.load_config()
    device = config["device"]
    timeout = plugin_config_login_timeout()
    command = plugin_config_command()

    qq_user_id = str(event.user_id)
    my_accounts = [
        acc for acc in config.get("accounts", [])
        if str(acc.get("qq_user_id") or "") == qq_user_id
    ]
    alias = args[0].strip() if args else ""
    if not alias:
        if my_accounts:
            names = "、".join(str(acc.get("name") or "") for acc in my_accounts)
            first = str(my_accounts[0].get("name") or "")
            await bot.send(
                event,
                f"⚠️ 你已经绑定了 {len(my_accounts)} 个账号：{names}\n"
                "再次绑定新账号请先设置一个别名（用于区分多个账号），例如：\n"
                f"  /{command} login 小号\n\n"
                "如果要更新上面某个账号的凭证，请带上它的别名：\n"
                f"  /{command} login {first}",
            )
            return
        alias = "main"
    alias_error = validate_alias(alias)
    if alias_error:
        await bot.send(event, alias_error)
        return
    account_name = alias

    # 检查该 QQ 下是否已有同名子账号
    existing = next(
        (acc for acc in my_accounts if acc.get("name") == account_name), None
    )
    if existing:
        existing_uid = existing.get("stuid", "")
        await bot.send(
            event,
            f"⚠️ 你的账号「{account_name}」已存在 (UID: {existing_uid})\n"
            "扫码登录将更新此账号的凭证；如果要绑定新的米游社账号，请换一个别名。",
        )
    else:
        await bot.send(event, f"正在为账号「{account_name}」生成二维码，请稍候…")

    loop = asyncio.get_running_loop()
    holder: dict = {}

    # 步骤1：fetch 拿到 url + ticket，并保留 client/login 实例
    try:
        url = await loop.run_in_executor(None, _fetch_and_keep, holder, config, device)
    except Exception as exc:
        logger.opt(exception=True).error("生成二维码失败")
        await bot.send(event, f"生成二维码失败: {exc}")
        return

    # 异步发送二维码图片
    await bot.send(event, _make_qr_image(url))
    await bot.send(
        event,
        "请用米游社 APP 扫码：我的 -> 左上角扫一扫\n"
        f"等待超时 {timeout} 秒，扫码成功后自动保存凭证…",
    )

    # 步骤2：用同一个 login.wait(ticket) 阻塞等待确认
    try:
        account_data = await loop.run_in_executor(None, _wait_login, holder, timeout)
    except TimeoutError:
        await bot.send(event, "扫码登录超时，请重新执行 login 指令")
        return
    except Exception as exc:
        logger.opt(exception=True).error("扫码登录失败")
        await bot.send(event, f"扫码登录失败: {exc}")
        return

    # 重新加载最新配置并写入凭证
    config = runtime.load_config()
    # 绑定 QQ 号，便于区分不同用户
    account_data["qq_user_id"] = qq_user_id
    try:
        upsert_account(config, account_name, account_data)
    except ValueError as exc:
        await bot.send(event, f"❌ 绑定失败: {exc}")
        return
    save_config(runtime.config_path, config)
    # 统计该用户自己的账号数（非全局总数）
    my_count = sum(
        1 for a in config.get("accounts", [])
        if str(a.get("qq_user_id") or "") == qq_user_id
    )
    uid = account_data.get("stuid", "")
    msg = f"✅ 账号「{account_name}」登录成功 (UID: {uid})"
    msg += f"，你当前共绑定 {my_count} 个账号"
    if my_count > 1:
        msg += f"\n单独给这个账号签到：/{command} 签到 {account_name}"
    await bot.send(event, msg)


TOGGLE_TARGETS: dict[str, str] = {
    "game": "game_checkin", "games": "game_checkin", "游戏": "game_checkin",
    "游戏签到": "game_checkin", "游戏社区": "game_checkin",
    "cloud": "cloud_game_checkin", "云游戏": "cloud_game_checkin",
    "bbs": "bbs_tasks", "米游币": "bbs_tasks", "社区": "bbs_tasks",
    "社区任务": "bbs_tasks",
}

ON_WORDS = {"on", "1", "true", "开", "开启", "打开", "启用"}
OFF_WORDS = {"off", "0", "false", "关", "关闭", "禁用"}


async def _handle_toggle(bot: Bot, event: MessageEvent, args: list[str]) -> None:
    if len(args) < 2:
        await bot.send(event, "用法：/myq 开启|关闭 游戏|云游戏|米游币")
        return
    key = TOGGLE_TARGETS.get(_normalize(args[0]))
    if not key:
        await bot.send(event, f"未知任务「{args[0]}」，可选：游戏 / 云游戏 / 米游币")
        return
    value = _normalize(args[1])
    if value in ON_WORDS:
        enable = True
    elif value in OFF_WORDS:
        enable = False
    else:
        await bot.send(event, f"未知开关值「{args[1]}」，可选：开启 / 关闭")
        return

    runtime = get_runtime()
    config = runtime.load_config()
    config.setdefault("features", {})[key] = enable
    save_config(runtime.config_path, config)
    label = {"game_checkin": "游戏社区签到", "cloud_game_checkin": "云游戏签到", "bbs_tasks": "米游币任务"}[key]
    await bot.send(event, f"✅ 已{'开启' if enable else '关闭'} {label}")


async def _handle_reload(bot: Bot, event: MessageEvent) -> None:
    runtime = get_runtime()
    from . import plugin_config

    reload_daily_job(runtime, plugin_config)
    await bot.send(event, "✅ 配置已重载，定时任务已更新")


async def _handle_delete(bot: Bot, event: MessageEvent, args: list[str]) -> None:
    """删除当前 QQ 绑定的账号：不带参数先列出来选，指定后要求二次确认。"""
    runtime = get_runtime()
    qq_user_id = str(event.user_id)
    config = runtime.load_config()
    accounts = _user_accounts(config, qq_user_id)
    if not accounts:
        await bot.send(event, f"你还没有绑定账号，先发送 /{plugin_config_command()} 绑定")
        return

    key = args[0].strip() if args else ""
    if _normalize(key) in ("取消", "cancel", "算了"):
        _clear_pending(event)
        await bot.send(event, "已取消")
        return

    if not key:
        _set_pending(event, action="delete", stage="select")
        await bot.send(
            event,
            "请选择要删除的账号（回复序号，回复「取消」退出）：\n"
            f"{_account_menu(accounts)}",
        )
        return

    try:
        account = _resolve_account(config, qq_user_id, key)
    except ValueError as exc:
        await bot.send(event, f"{exc}\n你的账号：\n{_account_menu(accounts)}")
        return
    if account is None:
        await bot.send(event, "删除需要指定具体账号，不能是「全部」")
        return

    _set_pending(
        event,
        action="delete",
        stage="confirm",
        name=str(account.get("name") or ""),
        uid=str(account.get("stuid") or ""),
    )
    await bot.send(
        event,
        f"确认删除账号「{_account_label(account)}」？\n"
        "回复「确认」删除，回复「取消」退出",
    )


async def _pending_handler(bot: Bot, event: MessageEvent) -> None:
    """处理危险操作的交互式选择/确认，只消费明确匹配的回复。"""
    state = _take_pending(event)
    if not state or state.get("action") not in ("delete", "deleteall"):
        return

    text = _normalize(event.get_plaintext())
    if text in ("取消", "cancel", "算了"):
        _clear_pending(event)
        await bot.send(event, "已取消")
        return

    runtime = get_runtime()
    qq_user_id = str(event.user_id)
    confirm_words = ("确认", "确定", "删除", "确认删除", "yes", "y", "ok")

    if state.get("action") == "deleteall":
        if state.get("stage") != "confirm" or text not in confirm_words:
            return
        _clear_pending(event)
        if not await SUPERUSER(bot, event):
            await bot.send(event, "⚠️ 该指令仅限 Bot 主人使用")
            return
        config = runtime.load_config()
        name = str(state.get("name") or "")
        uid = str(state.get("uid") or "")
        qq = str(state.get("qq") or "")
        target = next(
            (
                acc for acc in config.get("accounts", [])
                if (uid and str(acc.get("stuid") or "") == uid)
                or (not uid and str(acc.get("name") or "") == name
                    and str(acc.get("qq_user_id") or "") == qq)
            ),
            None,
        )
        if target is None:
            await bot.send(event, "账号已不存在，可能已被删除")
            return
        delete_account(config, target)
        save_config(runtime.config_path, config)
        await bot.send(event, f"✅ 已删除账号「{name}」(UID: {uid}, QQ: {qq})")
        return

    if state.get("stage") == "select":
        match = re.fullmatch(r"第?(\d+)[个号]?", text)
        if not match:
            return
        accounts = _user_accounts(runtime.load_config(), qq_user_id)
        index = int(match.group(1))
        if not 1 <= index <= len(accounts):
            await bot.send(event, f"序号超出范围，你共绑定 {len(accounts)} 个账号")
            return
        account = accounts[index - 1]
        _set_pending(
            event,
            action="delete",
            stage="confirm",
            name=str(account.get("name") or ""),
            uid=str(account.get("stuid") or ""),
        )
        await bot.send(
            event,
            f"确认删除账号「{_account_label(account)}」？\n"
            "回复「确认」删除，回复「取消」退出",
        )
        return

    if state.get("stage") == "confirm":
        if text not in ("确认", "确定", "删除", "确认删除", "yes", "y", "ok"):
            return
        config = runtime.load_config()
        name = str(state.get("name") or "")
        uid = str(state.get("uid") or "")
        target = next(
            (
                acc for acc in _user_accounts(config, qq_user_id)
                if str(acc.get("stuid") or "") == uid
                and str(acc.get("name") or "") == name
            ),
            None,
        )
        _clear_pending(event)
        if target is None:
            await bot.send(event, "账号已不存在，可能已被删除")
            return
        delete_account(config, target)
        save_config(runtime.config_path, config)
        await bot.send(event, f"✅ 已删除账号「{name}」(UID: {uid})")


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------
def _make_qr_image(text: str) -> MessageSegment:
    """生成二维码图片，返回 OneBot image 消息段（base64 前缀，兼容性最好）。"""
    image = qrcode.make(text)
    stream = io.BytesIO()
    image.save(stream, format="PNG")
    encoded = base64.b64encode(stream.getvalue()).decode("ascii")
    return MessageSegment.image(f"base64://{encoded}")


def _fetch_and_keep(holder: dict, config: dict, device: dict) -> str:
    """生成二维码，并把 ApiClient / QRLogin / ticket 保留在 holder 里供后续 wait 使用。"""
    client = ApiClient()
    login = QRLogin(
        client,
        str(device["id"]),
        str(device["fp"]),
        str(device.get("model") or "Mi 14"),
        str(device.get("name") or "Mihoyo Capture"),
    )
    url, ticket = login.fetch()
    holder["client"] = client
    holder["login"] = login
    holder["ticket"] = ticket
    return url


def _wait_login(holder: dict, timeout: int) -> dict[str, str]:
    """用同一个 login/ticket 阻塞等待扫码确认，完成后关闭 client。"""
    login: QRLogin = holder["login"]
    client = holder.get("client")
    try:
        scan = login.wait(holder["ticket"], timeout=timeout)
        account_data = {**scan, **login.get_additional_tokens(scan["stoken"], scan["mid"])}
        account_data["cookie"] = cookies.build_cookie(
            account_data["stuid"],
            account_data["mid"],
            account_data["ltoken"],
            account_data["cookie_token"],
        )
        return account_data
    finally:
        if client is not None:
            client.close()


def plugin_config_login_timeout() -> int:
    from . import plugin_config

    return plugin_config.mysdaily_login_timeout


def plugin_config_command() -> str:
    """当前生效的指令前缀（用于在提示里拼出可复制的命令）。"""
    from . import plugin_config

    return (plugin_config.mysdaily_command or "myq").strip() or "myq"


ALIAS_MAX_LENGTH = 20


def validate_alias(alias: str) -> str:
    """校验子账号别名，返回错误提示；合法时返回空字符串。"""
    text = alias.strip()
    if not text:
        return "别名不能为空"
    if text.isdigit():
        return "别名不能是纯数字（会和账号序号混淆），请换一个名字"
    if text.startswith("qq_"):
        return "别名不要以 qq_ 开头（会和旧版账号名冲突），请换一个名字"
    if len(text) > ALIAS_MAX_LENGTH:
        return f"别名最多 {ALIAS_MAX_LENGTH} 个字符，请换一个短一点的名字"
    return ""


# ---------------------------------------------------------------------------
# 主指令注册
# ---------------------------------------------------------------------------
_PENDING_MATCHER_REGISTERED = False


def register_matchers(command: str) -> None:
    """根据配置的指令前缀注册主命令与交互式回复处理器。"""
    global _PENDING_MATCHER_REGISTERED

    main = on_command(command, permission=ANYONE, priority=10, block=True)
    # 危险操作的序号选择/二次确认：只处理不带前缀的纯文本回复
    # 该 matcher 与指令前缀无关，只注册一次，避免重复回复
    if not _PENDING_MATCHER_REGISTERED:
        _PENDING_MATCHER_REGISTERED = True
        pending = on_message(priority=11, block=False)

        @pending.handle()
        async def _pending_reply(bot: Bot, event: MessageEvent):
            await _pending_handler(bot, event)

    @main.handle()
    async def _dispatch(bot: Bot, event: MessageEvent, args: Message = CommandArg()):
        raw = args.extract_plain_text().strip()
        if not raw:
            await bot.send(event, _help_text(command))
            return

        parts = raw.split()
        # 去掉「帮我 / 请 / 麻烦」这类口语前缀
        while parts and _normalize(parts[0]) in ("帮我", "请", "麻烦", "帮忙"):
            parts = parts[1:]
        if not parts:
            await bot.send(event, _help_text(command))
            return

        sub_raw = parts[0]
        sub = _normalize(sub_raw)
        rest = parts[1:]

        # 口语化的开关：开启游戏 / 关闭米游币 / 游戏 开启
        action_map = {
            "开启": "on", "打开": "on", "启用": "on",
            "关闭": "off", "关": "off", "禁用": "off",
        }
        if sub in action_map:
            if not rest:
                await bot.send(event, "用法：/myq 开启|关闭 游戏|云游戏|米游币")
                return
            await _handle_toggle(bot, event, [rest[0], action_map[sub]])
            return
        if rest and _normalize(rest[0]) in action_map and sub in TOGGLE_TARGETS:
            await _handle_toggle(bot, event, [sub, action_map[_normalize(rest[0])]])
            return

        cmd = SUBCOMMAND_ALIASES.get(sub)
        if cmd == "run":
            await _handle_run(bot, event, rest)
        elif cmd == "status":
            await _handle_status(bot, event, rest)
        elif cmd == "runall":
            if not await SUPERUSER(bot, event):
                await bot.send(event, "⚠️ 该指令仅限 Bot 主人使用")
                return
            await _handle_runall(bot, event)
        elif cmd == "statusall":
            if not await SUPERUSER(bot, event):
                await bot.send(event, "⚠️ 该指令仅限 Bot 主人使用")
                return
            await _handle_statusall(bot, event, rest)
        elif cmd == "deleteall":
            if not await SUPERUSER(bot, event):
                await bot.send(event, "⚠️ 该指令仅限 Bot 主人使用")
                return
            await _handle_deleteall(bot, event, rest)
        elif cmd == "login":
            await _handle_login(bot, event, rest)
        elif cmd == "delete":
            await _handle_delete(bot, event, rest)
        elif cmd == "toggle":
            await _handle_toggle(bot, event, rest)
        elif cmd == "reload":
            await _handle_reload(bot, event)
        elif cmd == "help":
            await bot.send(event, _help_text(command))
        else:
            suggestion = difflib.get_close_matches(
                sub, list(SUBCOMMAND_ALIASES), n=1, cutoff=0.4
            )
            hint = f"你是不是想用「{suggestion[0]}」？\n" if suggestion else ""
            await bot.send(
                event,
                f"没听懂「{sub_raw}」。\n{hint}"
                f"常用：/{command} 签到、/{command} 我的账号、"
                f"/{command} 绑定、/{command} 删除\n"
                f"发送 /{command} 帮助 查看完整说明",
            )

