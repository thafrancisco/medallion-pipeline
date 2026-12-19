"""Alerta opcional via webhook. Sem variaveis de ambiente configuradas, so escreve no log."""
import logging
import os

import requests

log = logging.getLogger("medallion")


def send_alert(text: str) -> None:
    url = os.getenv("ALERT_WEBHOOK_URL")  # Slack / Discord / Teams (incoming webhook)
    token, chat = os.getenv("TELEGRAM_BOT_TOKEN"), os.getenv("TELEGRAM_CHAT_ID")
    msg = f"Pipeline Medallion FALHOU\n{text}"[:1800]
    sent = False
    try:
        if url:
            requests.post(url, json={"text": msg, "content": msg}, timeout=10).raise_for_status()
            sent = True
        if token and chat:
            requests.post(
                f"https://api.telegram.org/bot{token}/sendMessage",
                json={"chat_id": chat, "text": msg}, timeout=10,
            ).raise_for_status()
            sent = True
    except Exception as e:  # alerta nunca pode derrubar o pipeline
        log.error("nao consegui enviar alerta: %s", e)
    if not sent:
        log.info("nenhum webhook configurado; alerta apenas no log")
