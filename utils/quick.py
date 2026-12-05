"""
Helpers for the simplified flow: plain text is a list of keywords,
subscriptions go to the default chats from config.
"""
import re

MAX_KEYWORD_LEN = 120


def is_regex_keyword(text):
  text = text.strip()
  if not re.fullmatch(r'/.+/[a-zA-Z]*', text, flags=re.S):
    return False
  try:
    query, _ = text[1:].rsplit('/', 1)
    re.compile(query)
    return bool(query)
  except Exception:
    return False


def split_keywords(text):
  """
  'xbox, геймпад\nбеговая дорожка' -> ['xbox', 'геймпад', 'беговая дорожка']
  A single /regex/flags is kept as one keyword.
  """
  text = (text or '').strip()
  if not text:
    return []
  if is_regex_keyword(text):
    return [text]

  result = []
  seen = set()
  for part in re.split(r'[,，;\n]+', text):
    word = re.sub(r'\s+', ' ', part).strip()
    if not word or len(word) > MAX_KEYWORD_LEN:
      continue
    key = word.lower()
    if key in seen:
      continue
    seen.add(key)
    result.append(word)
  return result


def normalize_channel(value):
  """
  '@baraholka_Monte', 'https://t.me/baraholka_Monte', 't.me/baraholka_Monte/' -> 'baraholka_Monte'
  """
  value = str(value).strip()
  value = re.sub(r'^(?:https?://)?(?:www\.)?t\.me/', '', value)
  return value.strip('/').lstrip('@')


def default_channels(config):
  return [c for c in (normalize_channel(i) for i in (config.get('default_channels') or [])) if c]
