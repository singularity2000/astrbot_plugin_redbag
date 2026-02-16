"""
AstrBot QQ 抢红包插件

说明：
- 插件会监听消息事件并尝试识别红包消息。
- 识别后按配置调用 OneBot Action 进行抢红包。
- 由于不同协议端 Action 名称/参数可能不同，插件支持配置多个 Action 名并自动回退重试。
- 红包识别兼容多种载荷结构：
  · OneBot 标准消息段 type=redbag/qqwallet/wallet
  · QQNT 内部 elementType=9（walletElement）
  · 红包关键字段递归搜索（billNo/pcBody/wishing/redChannel/stringIndex 等）
  · 纯文本"红包"关键词兜底
"""

from __future__ import annotations

import asyncio
import json
import random
import sys
from collections import deque
from dataclasses import dataclass
from typing import Any

from astrbot.api import logger
from astrbot.api.all import AstrBotConfig, EventMessageType
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, register


@dataclass
class GrabAttemptResult:
    success: bool
    action: str = ""
    reason: str = ""
    raw: Any = None


@register(
    "astrbot_plugin_redbag",
    "singularity2000",
    "QQ 自动抢红包插件，兼容多种协议端红包消息结构",
    "0.1.0",
    "https://github.com/singularity2000",
)
class QQRedBagPlugin(Star):
    def __init__(self, context: Context, config: AstrBotConfig):
        super().__init__(context)
        self.config = config
        self._seen_ids: deque[str] = deque(maxlen=2000)
        self._seen_set: set[str] = set()

    @filter.event_message_type(EventMessageType.ALL, priority=sys.maxsize)
    async def on_message(self, event: AstrMessageEvent, *args, **kwargs):
        """监听消息并自动抢红包（按配置生效）。"""
        basic = self.config.get("basic", {})
        if not basic.get("enabled", True):
            return
        if basic.get("only_admin", False) and not self._is_admin(event):
            return

        try:
            if not self._allow_event_type(event):
                return

            redbag_ctx = self._extract_redbag_context(event)
            if not redbag_ctx:
                if self._debug_log_unmatched() and self._scope_pass(event, None):
                    self._debug_info("未识别为红包消息，跳过")
                return

            self._debug_info(
                f"识别到红包: bill_no={redbag_ctx.get('bill_no')} "
                f"msg_seq={redbag_ctx.get('msg_seq')} index={redbag_ctx.get('index')} "
                f"peer_uid={redbag_ctx.get('peer_uid')} chat_type={redbag_ctx.get('chat_type')} "
                f"red_channel={redbag_ctx.get('red_channel')}"
            )
            if self._debug_log_raw_event():
                self._debug_info(
                    f"原始事件载荷: {self._to_log_str(redbag_ctx.get('raw', {}))}"
                )

            if not self._scope_pass(event, redbag_ctx):
                self._debug_info("未通过作用范围过滤，跳过")
                return
            if not self._keyword_pass(redbag_ctx):
                self._debug_info("未通过关键词过滤，跳过")
                return

            redbag_id = redbag_ctx.get("bill_no") or redbag_ctx.get("msg_id")
            if redbag_id and self._already_seen(str(redbag_id)):
                self._debug_info(f"红包已处理过，跳过: {redbag_id}")
                return

            await self._sleep_if_needed(self.config.get("delay", {}))
            result = await self._try_grab(event, redbag_ctx)

            self._debug_info(
                f"抢红包执行结束: success={result.success} action={result.action} reason={result.reason}"
            )

            if redbag_id:
                self._mark_seen(str(redbag_id))

            await self._notify(event, redbag_ctx, result)
        except Exception as exc:
            logger.warning(f"[astrbot_plugin_redbag] 处理消息异常: {exc}")

    @filter.command("redbag-status")
    async def redbag_status(self, event: AstrMessageEvent):
        """查看抢红包插件运行状态与核心配置摘要。"""
        if not self._is_admin(event):
            yield event.plain_result("权限不足。")
            return

        basic = self.config.get("basic", {})
        scope = self.config.get("scope", {})
        grab = self.config.get("grab", {})
        notice = self.config.get("notice", {})

        msg = (
            "[RedBag] 当前状态\n"
            f"- enabled: {basic.get('enabled', True)}\n"
            f"- only_admin: {basic.get('only_admin', False)}\n"
            f"- scope_mode: {scope.get('mode', 'global')}\n"
            f"- action_names: {grab.get('action_names', [])}\n"
            f"- notify_mode: {notice.get('mode', 'log_only')}"
        )
        yield event.plain_result(msg)

    def _is_admin(self, event: AstrMessageEvent) -> bool:
        sender_id = str(event.get_sender_id())
        admins = self.context.get_config().get("admins_id", [])
        return sender_id in admins or "astrbot" in admins

    def _allow_event_type(self, event: AstrMessageEvent) -> bool:
        basic = self.config.get("basic", {})
        group_id = str(getattr(event.message_obj, "group_id", "") or "")
        is_group = bool(group_id)
        if is_group and not basic.get("listen_group", True):
            return False
        if (not is_group) and not basic.get("listen_private", False):
            return False
        return True

    def _scope_pass(
        self, event: AstrMessageEvent, redbag_ctx: dict[str, Any] | None
    ) -> bool:
        scope = self.config.get("scope", {})
        mode = str(scope.get("mode", "global"))
        groups = {str(x) for x in scope.get("group_ids", [])}
        users = {str(x) for x in scope.get("user_ids", [])}
        sessions = {str(x) for x in scope.get("session_ids", [])}

        group_id = str(
            getattr(event.message_obj, "group_id", "")
            or ((redbag_ctx or {}).get("group_id"))
            or ""
        )
        sender_id = str(event.get_sender_id())
        session_id = str(getattr(event.message_obj, "session_id", "") or "")
        hit = (
            (group_id and group_id in groups)
            or (sender_id in users)
            or (session_id and session_id in sessions)
        )

        if mode == "global":
            return True
        if mode == "whitelist":
            return hit
        if mode == "blacklist":
            return not hit
        return True

    def _keyword_pass(self, redbag_ctx: dict[str, Any]) -> bool:
        flt = self.config.get("filter", {})
        title = str(redbag_ctx.get("title", ""))
        include_words = [
            str(x) for x in flt.get("include_keywords", []) if str(x).strip()
        ]
        exclude_words = [
            str(x) for x in flt.get("exclude_keywords", []) if str(x).strip()
        ]
        if include_words and not any(w in title for w in include_words):
            return False
        if exclude_words and any(w in title for w in exclude_words):
            return False
        return True

    def _extract_redbag_context(self, event: AstrMessageEvent) -> dict[str, Any] | None:
        msg_obj = getattr(event, "message_obj", None)
        raw_dict = self._collect_event_payload(event)
        message_str = str(getattr(event, "message_str", "") or "")

        if self._contains_redbag_segment(raw_dict) or self._contains_wallet_payload(
            raw_dict
        ):
            return self._build_context(event, raw_dict, message_str)
        if self._contains_redbag_keys(raw_dict):
            return self._build_context(event, raw_dict, message_str)
        if "红包" in message_str:
            return self._build_context(event, raw_dict, message_str)
        return None

    def _collect_event_payload(self, event: AstrMessageEvent) -> dict[str, Any]:
        """汇总可用于识别红包的原始载荷。

        说明：某些适配器中 raw_message 可能为空字符串，需要回退到 message_obj 字段。
        """
        msg_obj = getattr(event, "message_obj", None)
        merged: dict[str, Any] = {}

        raw = getattr(msg_obj, "raw_message", None)
        raw_dict = self._to_dict(raw)
        if raw_dict:
            merged.update(raw_dict)

        msg_obj_dict = self._to_dict(msg_obj)
        if msg_obj_dict:
            merged.update(msg_obj_dict)

        # 兜底补齐常用字段
        merged.setdefault("group_id", getattr(msg_obj, "group_id", ""))
        merged.setdefault("message_id", getattr(msg_obj, "message_id", ""))
        merged.setdefault("self_id", getattr(msg_obj, "self_id", ""))
        merged.setdefault("message", getattr(msg_obj, "message", []))
        return merged

    def _build_context(
        self, event: AstrMessageEvent, raw_dict: dict[str, Any], message_str: str
    ) -> dict[str, Any]:
        group_id = str(getattr(event.message_obj, "group_id", "") or "")
        sender_obj = getattr(event.message_obj, "sender", None)
        sender_id = str(getattr(sender_obj, "user_id", "") or event.get_sender_id())
        self_id = str(getattr(event.message_obj, "self_id", "") or "")
        msg_id = str(getattr(event.message_obj, "message_id", "") or "")

        bill_no = self._first_value(raw_dict, ["billNo", "bill_no"])
        pc_body = self._first_value(raw_dict, ["pcBody", "pc_body"])
        wishing = self._first_value(raw_dict, ["wishing", "title", "receiver_title"])
        msg_seq = self._first_value(raw_dict, ["msgSeq", "msg_seq", "message_seq"])
        index = self._first_value(raw_dict, ["stringIndex", "string_index", "index"])
        red_channel = self._first_value(raw_dict, ["redChannel", "red_channel"])
        peer_uid = (
            self._first_value(
                raw_dict, ["peerUid", "peer_uid", "peerUin", "peer_uin", "group_id"]
            )
            or group_id
        )
        chat_type = self._first_value(raw_dict, ["chatType", "chat_type"])

        return {
            "group_id": group_id,
            "sender_id": sender_id,
            "self_id": self_id,
            "msg_id": msg_id,
            "bill_no": str(bill_no) if bill_no is not None else "",
            "pc_body": pc_body,
            "wishing": wishing,
            "msg_seq": msg_seq,
            "index": index,
            "red_channel": red_channel,
            "peer_uid": str(peer_uid) if peer_uid is not None else "",
            "chat_type": self._normalize_chat_type(chat_type, group_id),
            "title": str(wishing or message_str or ""),
            "raw": raw_dict,
        }

    def _contains_redbag_segment(self, raw_dict: dict[str, Any]) -> bool:
        for segment in self._iter_message_segments(raw_dict):
            seg_type = str(segment.get("type", "")).lower()
            # OneBot 标准段类型
            if seg_type in {"redbag", "qqwallet", "wallet"}:
                return True
            # QQNT 内部结构：elementType=9 代表红包（参考 LiteLoader 实现）
            element_type = segment.get("elementType") or segment.get("element_type")
            if element_type is not None:
                try:
                    if int(element_type) == 9:
                        return True
                except (ValueError, TypeError):
                    pass
            # 嵌套 data 段中匹配文本 "红包"
            data = segment.get("data", {})
            if isinstance(data, dict):
                text = str(
                    data.get("content") or data.get("text") or data.get("json") or ""
                )
                if "红包" in text:
                    return True
        return False

    def _contains_wallet_payload(self, raw_dict: dict[str, Any]) -> bool:
        return (
            self._has_key(raw_dict, "walletElement")
            or self._has_key(raw_dict, "billNo")
            or self._has_key(raw_dict, "bill_no")
        )

    def _contains_redbag_keys(self, raw_dict: dict[str, Any]) -> bool:
        return any(
            self._has_key(raw_dict, key)
            for key in [
                "billNo",
                "bill_no",
                "pcBody",
                "pc_body",
                "wishing",
                "redChannel",
                "red_channel",
                "walletElement",
                "wallet_element",
                "stringIndex",
                "string_index",
            ]
        )

    async def _try_grab(
        self, event: AstrMessageEvent, redbag_ctx: dict[str, Any]
    ) -> GrabAttemptResult:
        grab_cfg = self.config.get("grab", {})
        action_names = [
            str(x) for x in grab_cfg.get("action_names", []) if str(x).strip()
        ]
        timeout_s = float(grab_cfg.get("timeout_seconds", 6.0) or 6.0)
        max_retry = int(grab_cfg.get("max_retry", 1) or 1)

        if not action_names:
            return GrabAttemptResult(False, reason="未配置 action_names")

        payloads = self._build_payload_candidates(redbag_ctx)
        if not payloads:
            return GrabAttemptResult(False, reason="无法构建可用 payload")

        for _ in range(max_retry):
            for action in action_names:
                for payload in payloads:
                    self._debug_info(
                        f"尝试 action={action} payload={payload} timeout={timeout_s}"
                    )
                    ret = await self._call_onebot_action(
                        event, action, payload, timeout_s
                    )
                    if ret.success:
                        return ret

        return GrabAttemptResult(False, reason="所有 action/payload 尝试失败")

    def _build_payload_candidates(
        self, redbag_ctx: dict[str, Any]
    ) -> list[dict[str, Any]]:
        recv_uin = redbag_ctx.get("self_id")
        peer_uid = redbag_ctx.get("peer_uid")
        recv_type = redbag_ctx.get("chat_type")
        msg_seq = redbag_ctx.get("msg_seq")
        index = redbag_ctx.get("index")
        pc_body = redbag_ctx.get("pc_body")
        wishing = redbag_ctx.get("wishing")

        base_req = {
            "recvUin": recv_uin if recv_type == 1 else peer_uid,
            "recvType": recv_type,
            "peerUid": peer_uid,
            "name": "astrbot",
            "pcBody": pc_body,
            "wishing": wishing,
            "msgSeq": msg_seq,
            "index": index,
        }

        candidates = [
            {
                "grabRedBagReq": {
                    k: v for k, v in base_req.items() if v not in (None, "")
                }
            },
            {k: v for k, v in base_req.items() if v not in (None, "")},
            {
                "bill_no": redbag_ctx.get("bill_no"),
                "peer_uid": peer_uid,
                "msg_seq": msg_seq,
                "index": index,
                "pc_body": pc_body,
            },
            {
                "billNo": redbag_ctx.get("bill_no"),
                "peerUid": peer_uid,
                "msgSeq": msg_seq,
                "index": index,
                "pcBody": pc_body,
            },
        ]

        normalized: list[dict[str, Any]] = []
        for c in candidates:
            filtered = {k: v for k, v in c.items() if v not in (None, "")}
            if filtered:
                normalized.append(filtered)
        return normalized

    async def _call_onebot_action(
        self,
        event: AstrMessageEvent,
        action: str,
        payload: dict[str, Any],
        timeout_s: float,
    ) -> GrabAttemptResult:
        bot = getattr(event, "bot", None)
        if not bot or not hasattr(bot, "api"):
            self._debug_info("event.bot.api 不可用，无法调用 action")
            return GrabAttemptResult(
                False, action=action, reason="event.bot.api 不可用"
            )

        try:
            ret = await asyncio.wait_for(
                bot.api.call_action(action, **payload), timeout=timeout_s
            )
        except TypeError:
            try:
                ret = await asyncio.wait_for(
                    bot.api.call_action(action, payload), timeout=timeout_s
                )
            except Exception as exc:
                self._debug_info(
                    f"action 调用异常(位置参数): action={action} err={exc}"
                )
                return GrabAttemptResult(
                    False, action=action, reason=f"调用异常: {exc}"
                )
        except Exception as exc:
            self._debug_info(f"action 调用异常(关键字参数): action={action} err={exc}")
            return GrabAttemptResult(False, action=action, reason=f"调用异常: {exc}")

        self._debug_info(f"action 返回: action={action} ret={ret}")

        if self._is_action_success(ret):
            logger.info(f"[astrbot_plugin_redbag] 抢红包成功 action={action}")
            return GrabAttemptResult(True, action=action, raw=ret)
        return GrabAttemptResult(False, action=action, reason="返回值判定失败", raw=ret)

    def _is_action_success(self, ret: Any) -> bool:
        if not isinstance(ret, dict):
            return False
        if ret.get("status") == "ok":
            return True
        if ret.get("retcode") == 0:
            return True
        if ret.get("result") == 0:
            return True
        data = ret.get("data")
        return isinstance(data, dict) and data.get("success") is True

    async def _notify(
        self,
        event: AstrMessageEvent,
        redbag_ctx: dict[str, Any],
        result: GrabAttemptResult,
    ) -> None:
        notice = self.config.get("notice", {})
        mode = str(notice.get("mode", "log_only"))
        ok_enable = bool(notice.get("notify_on_success", False))
        fail_enable = bool(notice.get("notify_on_fail", False))

        if result.success and not ok_enable:
            return
        if (not result.success) and not fail_enable:
            if mode == "log_only":
                logger.info(
                    f"[astrbot_plugin_redbag] 抢红包失败(仅日志): {result.reason} action={result.action}"
                )
            return

        if result.success:
            text = f"[RedBag] 抢红包成功 ✅\naction={result.action}\ngroup={redbag_ctx.get('group_id', '')} sender={redbag_ctx.get('sender_id', '')}"
        else:
            text = f"[RedBag] 抢红包失败 ❌\nreason={result.reason}\naction={result.action}\ngroup={redbag_ctx.get('group_id', '')} sender={redbag_ctx.get('sender_id', '')}"

        if mode == "group":
            await self._safe_send_group_echo(event, text)
            return
        if mode == "private_admin":
            await self._safe_notify_admins(event, text)
            return
        logger.info(f"[astrbot_plugin_redbag] {text}")

    async def _safe_send_group_echo(self, event: AstrMessageEvent, text: str) -> None:
        try:
            group_id = str(getattr(event.message_obj, "group_id", "") or "")
            if not group_id:
                return
            bot = getattr(event, "bot", None)
            if not bot or not hasattr(bot, "api"):
                return
            await bot.api.call_action(
                "send_group_msg", group_id=int(group_id), message=text
            )
        except Exception as exc:
            logger.warning(f"[astrbot_plugin_redbag] 群通知发送失败: {exc}")

    async def _safe_notify_admins(self, event: AstrMessageEvent, text: str) -> None:
        admins = self.context.get_config().get("admins_id", [])
        bot = getattr(event, "bot", None)
        if not bot or not hasattr(bot, "api"):
            return
        for admin in admins:
            if admin == "astrbot":
                continue
            try:
                await bot.api.call_action(
                    "send_private_msg", user_id=int(admin), message=text
                )
            except Exception as exc:
                logger.warning(
                    f"[astrbot_plugin_redbag] 私聊管理员失败 user={admin}: {exc}"
                )

    async def _sleep_if_needed(self, delay_cfg: dict[str, Any]) -> None:
        if not delay_cfg.get("enabled", False):
            return
        lo = max(0, int(delay_cfg.get("min_ms", 0) or 0))
        hi = max(lo, int(delay_cfg.get("max_ms", 0) or 0))
        if hi <= 0:
            return
        await asyncio.sleep(random.randint(lo, hi) / 1000)

    def _already_seen(self, redbag_id: str) -> bool:
        return redbag_id in self._seen_set

    def _mark_seen(self, redbag_id: str) -> None:
        if redbag_id in self._seen_set:
            return
        if len(self._seen_ids) >= self._seen_ids.maxlen:
            old = self._seen_ids.popleft()
            self._seen_set.discard(old)
        self._seen_ids.append(redbag_id)
        self._seen_set.add(redbag_id)

    def _to_log_str(self, obj: Any) -> str:
        text = str(obj)
        max_chars = self._debug_raw_max_chars()
        if len(text) > max_chars:
            return text[:max_chars] + "...(truncated)"
        return text

    def _to_dict(self, raw: Any) -> dict[str, Any]:
        if raw is None:
            return {}
        if isinstance(raw, dict):
            return raw
        if hasattr(raw, "__dict__") and isinstance(raw.__dict__, dict):
            return raw.__dict__
        return {}

    def _iter_message_segments(self, raw_dict: dict[str, Any]):
        # OneBot 标准: message / messages / msg
        for key in ("message", "messages", "msg"):
            segs = raw_dict.get(key)
            if isinstance(segs, list):
                for seg in segs:
                    if isinstance(seg, dict):
                        yield seg
        # QQNT 内部结构: msgList[].elements[]（LiteLoader 插件使用的结构）
        msg_list = raw_dict.get("msgList")
        if isinstance(msg_list, list):
            for msg in msg_list:
                if isinstance(msg, dict):
                    elements = msg.get("elements")
                    if isinstance(elements, list):
                        for el in elements:
                            if isinstance(el, dict):
                                yield el
        # 单层 elements 兜底
        elements = raw_dict.get("elements")
        if isinstance(elements, list):
            for el in elements:
                if isinstance(el, dict):
                    yield el

    def _has_key(self, obj: Any, target_key: str) -> bool:
        if isinstance(obj, dict):
            if target_key in obj:
                return True
            return any(self._has_key(v, target_key) for v in obj.values())
        if isinstance(obj, list):
            return any(self._has_key(v, target_key) for v in obj)
        return False

    def _first_value(self, obj: Any, keys: list[str]) -> Any:
        key_set = set(keys)
        queue: deque[Any] = deque([obj])
        while queue:
            cur = queue.popleft()
            if isinstance(cur, dict):
                for k, v in cur.items():
                    if k in key_set:
                        return v
                    if isinstance(v, (dict, list)):
                        queue.append(v)
            elif isinstance(cur, list):
                for item in cur:
                    if isinstance(item, (dict, list)):
                        queue.append(item)
        return None

    def _normalize_chat_type(self, chat_type: Any, group_id: str) -> int:
        if isinstance(chat_type, int):
            return chat_type
        if isinstance(chat_type, str) and chat_type.isdigit():
            return int(chat_type)
        return 2 if group_id else 1

    def _debug_enabled(self) -> bool:
        debug_cfg = self.config.get("debug", {})
        return bool(debug_cfg.get("enable_debug_log", False))

    def _debug_log_raw_event(self) -> bool:
        debug_cfg = self.config.get("debug", {})
        return bool(debug_cfg.get("log_raw_event", True))

    def _debug_log_unmatched(self) -> bool:
        debug_cfg = self.config.get("debug", {})
        return bool(debug_cfg.get("log_unmatched_message", False))

    def _debug_raw_max_chars(self) -> int:
        debug_cfg = self.config.get("debug", {})
        value = debug_cfg.get("raw_log_max_chars", 4000)
        try:
            n = int(value)
            return n if n > 0 else 4000
        except Exception:
            return 4000

    def _debug_info(self, message: str) -> None:
        if self._debug_enabled():
            logger.info(f"[astrbot_plugin_redbag][debug] {message}")

    async def terminate(self):
        self._seen_ids.clear()
        self._seen_set.clear()
        logger.info("[astrbot_plugin_redbag] 插件已终止")
