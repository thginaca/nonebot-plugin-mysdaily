# -*- coding: utf-8 -*-
"""任务执行编排。"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from ..auth.login import CredentialRefresh, refresh_account_credentials
from ..core.config import find_account, save_config
from ..core.http import ApiClient
from ..tasks.bbs import BbsTasks
from ..tasks.cloud_games import CloudGameCheckin
from ..tasks.games import GameCheckin

EmitFn = Callable[[str], None]
ComponentEmitFn = Callable[[str, str], None]


@dataclass
class CredentialIssue:
    """某个账号的凭证失效信息，用于 Bot 私聊提醒重新登录。"""

    account: str
    uid: str
    qq_user_id: str
    reason: str


def run_tasks(
    config: dict[str, Any],
    config_path: str,
    account_name: str | None = None,
    games_only: bool = False,
    bbs_only: bool = False,
    only_games: list[str] | None = None,
    emit: EmitFn | None = None,
    emit_component: ComponentEmitFn | None = None,
    qq_user_id: str | None = None,
    credential_issues: list[CredentialIssue] | None = None,
    login_command: str = "myq",
) -> list[str]:
    output: list[str] = []

    def add(message: str, component: str = "task") -> None:
        output.append(message)
        if emit_component:
            emit_component(message, component)
        elif emit:
            emit(message)

    if games_only and bbs_only:
        raise ValueError("games_only 和 bbs_only 不能同时启用")
    if not config.get("enable", True):
        add("配置 enable=false，已跳过。")
        return output
    if account_name:
        accounts = [find_account(config, account_name)]
    elif qq_user_id:
        # 按发送者 QQ 号筛选账号（只执行该用户绑定的账号）
        accounts = [
            a for a in config.get("accounts", [])
            if str(a.get("qq_user_id") or "") == str(qq_user_id)
        ]
    else:
        accounts = list(config.get("accounts", []))
    if not accounts:
        add("没有配置账号，已跳过。")
        return output
    should_emit = bool(emit or emit_component)
    device = config.get("device") if isinstance(config.get("device"), dict) else None
    features = config.get("features", {})

    def run_task(
        label: str, component: str, task: Any, action: Callable[[], list[str]]
    ) -> str:
        """执行一个子任务，返回它上报的凭证失效原因。

        单个子任务异常只记一行，不影响同账号的其它任务和后续账号。
        """
        try:
            lines = action()
        except Exception as exc:
            add(f"{label}执行异常：{exc}", component)
            return ""
        if not should_emit:
            output.extend(lines)
        return str(getattr(task, "credential_error", "") or "")

    def run_account(client: ApiClient, index: int, account: dict[str, Any]) -> None:
        qq = str(account.get("qq_user_id") or "")
        sub = str(account.get("name") or "未命名")
        uid = str(account.get("stuid") or "")
        head = f"# 账号 {index}/{len(accounts)}: {qq}/{sub}" if qq else f"# 账号 {index}/{len(accounts)}: {sub}"
        add(head)

        # 每次执行前主动续期一次：cookie_token_v2 只有 48 小时有效期，
        # 等接口返回登录失效再刷新往往已经签到失败了
        try:
            preflight = refresh_account_credentials(client, account, device)
        except Exception as exc:
            add(f"凭证预刷新执行异常：{exc}", "auth")
            preflight = CredentialRefresh(ok=False, reason=f"预刷新异常：{exc}")
        # stoken 不是 V2 / 缺 stoken 这类是确定需要重新扫码的，直接上报，不用等接口报错
        credential_error = preflight.summary() if preflight.needs_relogin else ""

        if not bbs_only and features.get("game_checkin", True):
            game_task = GameCheckin(
                client,
                config,
                account,
                emit=(lambda message: add(message, "game")) if should_emit else None,
            )
            credential_error = credential_error or run_task(
                "游戏签到", "game", game_task, lambda: game_task.run(only_games=only_games)
            )
        if not bbs_only and features.get("cloud_game_checkin", False):
            cloud_task = CloudGameCheckin(
                client,
                config,
                account,
                emit=(lambda message: add(message, "cloud")) if should_emit else None,
            )
            run_task("云游戏签到", "cloud", cloud_task, cloud_task.run)
        if not games_only and features.get("bbs_tasks", False):
            bbs_task = BbsTasks(
                client,
                config,
                account,
                emit=(lambda message: add(message, "bbs")) if should_emit else None,
            )
            credential_error = credential_error or run_task(
                "米游币任务", "bbs", bbs_task, bbs_task.run
            )

        if credential_error:
            reason = credential_error
            if not preflight.ok and preflight.summary() not in credential_error:
                reason = f"{reason}；续期结果：{preflight.summary()}"
            add(
                f"⚠️ 凭据失效：{reason}，请重新扫码登录（/{login_command} login）",
                "auth",
            )
            if credential_issues is not None:
                credential_issues.append(
                    CredentialIssue(
                        account=sub,
                        uid=uid,
                        qq_user_id=qq,
                        reason=reason,
                    )
                )

    with ApiClient() as client:
        for index, account in enumerate(accounts, start=1):
            try:
                run_account(client, index, account)
            except Exception as exc:
                # 单个账号炸掉不能中断后面账号的签到
                add(f"账号 {index}/{len(accounts)} 执行异常：{exc}", "task")
    save_config(config_path, config)
    return output
