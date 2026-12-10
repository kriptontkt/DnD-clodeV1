"""Тесты никогда не ходят в настоящий Claude Haiku (лимит подписки): помощник — только локальный/заглушки."""
import os

os.environ["DND_HELPER_LLM"] = "local"
