"""Send Gogol EDS progress and outcomes using Telegram Bot API."""

import json
import logging
import os
from urllib.request import Request, urlopen
from urllib.error import HTTPError

LOGGER = logging.getLogger(__name__)
GROUP_TITLE = os.getenv("GOGOL_TELEGRAM_GROUP_TITLE", "gogol-eds-security")
IT_USERNAME = os.getenv("GOGOL_TELEGRAM_IT_USERNAME", "").casefold()


class TelegramAlerts:
    def __init__(self):
        self.token = os.getenv("GOGOL_TELEGRAM_BOT_TOKEN")
        self.group_id = os.getenv("GOGOL_TELEGRAM_GROUP_ID")
        self.recipients = {
            "Owner": os.getenv("GOGOL_TELEGRAM_OWNER_ID"),
            "IT": os.getenv("GOGOL_TELEGRAM_ALI_ID"),
        }

    def deliver(self, chat_id, message):
        """Detailed final-report transport; never return a user's read receipt."""
        if not self.token or not chat_id:
            return {'status': 'not_configured', 'reason': 'missing_token_or_destination'}
        try:
            request = Request(f'https://api.telegram.org/bot{self.token}/sendMessage',
                              data=json.dumps({'chat_id': chat_id, 'text': message}).encode(),
                              headers={'Content-Type': 'application/json'})
            try:
                with urlopen(request, timeout=3) as reply:
                    data = json.load(reply)
            except HTTPError as error:
                with error:
                    data = json.load(error)
            if isinstance(data, dict) and data.get('ok') is True:
                result = data.get('result')
                if isinstance(result, dict) and type(result.get('message_id')) is int:
                    return {'status': 'accepted', 'message_id': result['message_id']}
            if isinstance(data, dict) and data.get('ok') is False:
                code = data.get('error_code')
                if type(code) is int:
                    retry = (data.get('parameters') or {}).get('retry_after', 30)
                    retry = max(1, min(retry, 3600)) if type(retry) is int else 30
                    return {'status': 'retry' if code == 429 or code >= 500 else 'failed',
                            'error_code': code, 'retry_after': retry}
        except (OSError, ValueError, TypeError, AttributeError) as error:
            # The request may already have arrived. Do not repeat an ambiguous send.
            return {'status': 'uncertain', 'error_type': type(error).__name__}
        return {'status': 'uncertain', 'reason': 'invalid_telegram_response'}

    def call(self, method, payload):
        if not self.token:
            return None
        try:
            request = Request(
                f"https://api.telegram.org/bot{self.token}/{method}",
                data=json.dumps(payload).encode(),
                headers={"Content-Type": "application/json"},
            )
            with urlopen(request, timeout=10 if method in ("getUpdates", "getMe") else 3) as reply:
                data = json.load(reply)
            if data.get("ok") is True:
                return data.get("result")
        except (OSError, ValueError, TypeError) as error:
            # Exceptions can include the request URL. Log only the exception type.
            LOGGER.warning("Telegram %s failed: %s", method, type(error).__name__)
        return None

    def send(self, chat_id, message):
        return bool(chat_id) and self.call(
            "sendMessage", {"chat_id": chat_id, "text": message}
        ) is not None

    def group(self, message):
        return self.send(self.group_id, message)

    def finish(self, message, manual=False):
        private_message = message
        if manual:
            private_message += "\nIT action required: check the test desktop and complete the pending step manually."

        sent = [name for name, address in self.recipients.items()
                if self.send(address, private_message)]
        missing = [name for name in self.recipients if name not in sent]
        report = [message]
        if sent:
            report.append("Direct message sent to IT: " + ", ".join(sent) + ".")
        if missing:
            report.append("Direct message not delivered to: " + ", ".join(missing) + ".")
        if manual:
            report.append("Manual IT action is required.")
        self.group("\n".join(report))

    def discover(self):
        updates = self.call(
            "getUpdates", {"timeout": 0, "limit": 100, "allowed_updates": ["message", "my_chat_member"]}
        )
        if not isinstance(updates, list):
            return None

        bot_profile = self.call("getMe", {}) or {}
        memberships = [item["my_chat_member"] for item in updates if "my_chat_member" in item]
        matching_groups = {
            item["chat"]["id"]: item["from"]["id"]
            for item in memberships
            if item.get("chat", {}).get("title") == GROUP_TITLE
            and item.get("chat", {}).get("type") in ("group", "supergroup")
            and item.get("new_chat_member", {}).get("status") in ("member", "administrator")
        }
        for item in updates:
            message = item.get("message") or {}
            chat = message.get("chat") or {}
            author = message.get("from") or {}
            if (
                chat.get("title") == GROUP_TITLE
                and chat.get("type") in ("group", "supergroup")
                and message.get("text", "").casefold() == f"/gogol_setup@{bot_profile.get('username', '').casefold()}"
                and author.get("is_bot") is False
            ):
                matching_groups[chat["id"]] = author["id"]
        if len(matching_groups) > 1:
            return {"group_ambiguous": True}
        group_id, owner_id = next(iter(matching_groups.items()), (None, None))
        private_starts = [
            item["message"] for item in updates if "message" in item
            and item["message"].get("chat", {}).get("type") == "private"
            and item["message"].get("text", "").split(" ", 1)[0] == "/start"
        ]
        owner_chat = next(
            (m["chat"]["id"] for m in private_starts if m.get("from", {}).get("id") == owner_id), None
        )
        ali_chat = next(
            (m["chat"]["id"] for m in private_starts
             if IT_USERNAME and m.get("from", {}).get("username", "").casefold() == IT_USERNAME), None
        )
        return {"group_id": group_id, "owner_id": owner_chat or owner_id, "ali_id": ali_chat,
                "bot_username": bot_profile.get("username"), "update_count": len(updates)}
