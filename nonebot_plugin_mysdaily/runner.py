# -*- coding: utf-8 -*-
"""任务执行异步包装与结果回发。

原 `nonebot_plugin_mysdaily.service.runner.run_tasks` 是同步阻塞调用（内部使用 httpx.Client），
在 NoneBot 异步事件循环中必须通过 `run_in_executor` 放到线程池执行。

执行完成后：
1. 仍然调用原 `notifier.send_push`，走配置中已有的推送渠道（pushplus / telegram / 钉钉 / 飞书 / 邮箱 / qq-HTTP）；
2. 若提供了触发会话（OneBot `Event`），额外用 `bot.call_api` 把结果文本回发给该会话，
   这样在 QQ 里手动触发时无需配置额外推送渠道即可收到结果。
"""

from __future__ import annotations

import asyncio
import pathlib
import threading
from typing import Any, Optional

from nonebot.adapters.onebot.v11 import Bot, Event, MessageSegment
from nonebot.log import logger

from .core.config import load_config, log_path
from .core.logs import append_log, configure_logger, format_line
from .service.notifier import is_task_success, send_push
from .service.reply import build_reply
from .service.runner import CredentialIssue, run_tasks


class MysdailyRuntime:
    """mysdaily 运行时单例：持有配置路径、当前运行状态，提供执行入口。"""

    def __init__(self, config_path: pathlib.Path, command: str = "myq") -> None:
        self.config_path = config_path
        self.command = (command or "myq").strip() or "myq"
        self._lock = threading.RLock()
        self._running = False

    @property
    def running(self) -> bool:
        with self._lock:
            return self._running

    def load_config(self) -> dict[str, Any]:
        """读取最新配置（每次执行前调用，便于热加载 Web 修改）。"""
        return load_config(self.config_path)

    def log_file(self, config: dict[str, Any]) -> pathlib.Path:
        return log_path(self.config_path, config)

    async def run_and_notify(
        self,
        bot: Optional[Bot],
        reply_event: Optional[Event],
        *,
        account: Optional[str] = None,
        games_only: bool = False,
        bbs_only: bool = False,
        only_games: Optional[list[str]] = None,
        reply: bool = True,
        qq_user_id: Optional[str] = None,
        wait_timeout: float = 0,
    ) -> list[str]:
        """执行签到任务并推送结果。

        :param bot: OneBot Bot 实例，用于回发结果；定时任务可传 None
        :param reply_event: 触发会话，若 reply=True 且非空则回发该会话
        :param account: 指定账号（UID 或子账号名），None 时按 qq_user_id 筛选
        :param qq_user_id: 发送者 QQ 号，account 为 None 时只执行该用户账号
        :param reply: 是否回发触发会话
        :param wait_timeout: 已有任务在执行时最多等待多少秒（定时任务用，避免漏签）
        """
        loop = asyncio.get_running_loop()
        if self.running:
            if wait_timeout <= 0:
                message = "已有签到任务正在执行，请稍后再试"
                if reply and reply_event is not None and bot is not None:
                    await _safe_send(bot, reply_event, message)
                return [message]

            logger.info(f"已有签到任务执行中，本次任务最多等待 {wait_timeout:.0f} 秒")
            deadline = loop.time() + wait_timeout
            while self.running and loop.time() < deadline:
                await asyncio.sleep(5)
            if self.running:
                message = "等待超时：已有签到任务长时间执行，本次任务已取消"
                logger.warning(message)
                config = self.load_config()
                log_file = self.log_file(config)
                append_log(log_file, format_line(message, "nonebot"), component="nonebot")
                push_result = send_push(
                    config, "mysdaily 任务失败", message, success=False
                )
                if push_result:
                    append_log(log_file, format_line(push_result, "push"), component="push")
                if reply and reply_event is not None and bot is not None:
                    await _safe_send(bot, reply_event, message)
                return [message]

        with self._lock:
            self._running = True

        config = self.load_config()
        log_file = self.log_file(config)
        configure_logger(log_file)

        collected: list[tuple[str, str]] = []
        credential_issues: list[CredentialIssue] = []

        def emit_component(message: str, component: str) -> None:
            collected.append((component, message))
            append_log(log_file, format_line(message, component), component=component)

        append_log(log_file, format_line("收到执行请求", "nonebot"), component="nonebot")

        def sync_run() -> list[str]:
            return run_tasks(
                config,
                str(self.config_path),
                account,
                games_only,
                bbs_only,
                only_games,
                emit_component=emit_component,
                qq_user_id=qq_user_id,
                credential_issues=credential_issues,
                login_command=self.command,
            )

        try:
            lines = await loop.run_in_executor(None, sync_run)
        except Exception as exc:
            logger.opt(exception=True).error("mysdaily 任务执行失败")
            append_log(log_file, format_line(f"任务执行异常: {exc}", "nonebot"), component="nonebot")
            push_result = send_push(config, "mysdaily 任务失败", str(exc), success=False)
            if push_result:
                append_log(log_file, format_line(push_result, "push"), component="push")
            if reply and reply_event is not None and bot is not None:
                await _safe_send(bot, reply_event, f"mysdaily 任务执行失败：{exc}")
            return [f"任务执行失败：{exc}"]
        finally:
            with self._lock:
                self._running = False

        append_log(log_file, format_line("签到任务执行完成", "nonebot"), component="nonebot")
        success = is_task_success(lines) and not credential_issues
        push_result = send_push(
            config,
            "mysdaily 任务完成",
            "\n".join(lines),
            success=success,
        )
        if push_result:
            append_log(log_file, format_line(push_result, "push"), component="push")

        if reply and reply_event is not None and bot is not None:
            text = _format_reply(lines, success, self.command)
            await _safe_send(bot, reply_event, text)

        # 凭证失效：除了回复触发者，还要私聊账号主人提醒重新扫码
        skip_qq = str(getattr(reply_event, "user_id", "")) if (reply and reply_event is not None) else ""
        await notify_credential_issues(bot, credential_issues, self.command, skip_qq=skip_qq)
        return lines


def _format_reply(lines: list[str], success: bool, command: str = "myq") -> str:
    """把任务输出整理成 QQ 友好的签到结果（排版逻辑见 service/reply.py）。"""
    if not lines:
        return "mysdaily 任务执行完成，但未产生输出"
    return build_reply(lines, success, command=command)


async def notify_credential_issues(
    bot: Optional[Bot],
    issues: list[CredentialIssue],
    command: str = "myq",
    skip_qq: str = "",
) -> None:
    """把凭证失效信息私聊给账号主人。

    定时任务没有触发会话（bot=None），此时从已连接的 Bot 里挑一个发送。
    同一 QQ 绑定了多个失效账号时合并成一条消息，避免刷屏。
    """
    if not issues:
        return
    candidates = _candidate_bots(bot)
    if not candidates:
        logger.warning("检测到凭证失效，但当前没有可用的 Bot 连接，无法私聊提醒")
        return
    grouped: dict[str, list[CredentialIssue]] = {}
    for issue in issues:
        qq = str(issue.qq_user_id or "").strip()
        if not qq.isdigit():
            continue
        if skip_qq and qq == skip_qq:
            continue
        grouped.setdefault(qq, []).append(issue)
    for qq, items in grouped.items():
        text = _credential_notice_text(items, command)
        for candidate in candidates:
            try:
                await candidate.send_private_msg(user_id=int(qq), message=text)
                break
            except Exception:
                logger.opt(exception=True).warning(f"凭证失效私聊提醒发送失败: QQ {qq}")
        else:
            logger.warning(f"凭证失效私聊提醒未能送达: QQ {qq}")


def _candidate_bots(bot: Optional[Bot]) -> list[Bot]:
    """优先用触发会话的 Bot，否则取已连接的 Bot 列表。"""
    candidates: list[Bot] = []
    if bot is not None:
        candidates.append(bot)
    try:
        from nonebot import get_bots

        for candidate in get_bots().values():
            if candidate not in candidates:
                candidates.append(candidate)  # type: ignore[arg-type]
    except Exception:
        pass
    return candidates


def _credential_notice_text(issues: list[CredentialIssue], command: str) -> str:
    lines = ["⚠️ MysDaily 凭据失效提醒", ""]
    for issue in issues:
        label = f"{issue.account}(UID {issue.uid})" if issue.uid else issue.account
        lines.append(f"账号：{label}")
        lines.append(f"原因：{issue.reason}")
    lines.extend(["", f"自动续期已失败，请发送 /{command} login 重新扫码绑定。"])
    return "\n".join(lines)


async def _safe_send(bot: Bot, event: Event, message: str) -> None:
    """发送消息，吞掉异常避免影响主流程。"""
    try:
        await bot.send(event, MessageSegment.text(message))
    except Exception:
        logger.opt(exception=True).warning("回发 mysdaily 结果失败")


# 全局运行时实例，由插件 __init__.py 在启动钩子里赋值
runtime: Optional[MysdailyRuntime] = None


def get_runtime() -> MysdailyRuntime:
    if runtime is None:
        raise RuntimeError("mysdaily 插件尚未初始化，请检查 on_startup 是否执行")
    return runtime


def set_runtime(value: MysdailyRuntime) -> None:
    global runtime
    runtime = value
