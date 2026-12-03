"""Compatibility: modules written for shell 1.0–1.2 import app.mentions; the code lives in app/matrix/mentions.py."""
from .matrix.mentions import (  # noqa: F401
                              LAYOUT_AVATAR,
                              LAYOUT_SERVER,
                              MentionTarget,
                              avatar_message_content,
                              bind_token_notice_content,
                              game_chat_content,
                              layout_content,
                              multiline_text_content,
                              replace_matrix_mentions,
                              user_notice_content,
)
