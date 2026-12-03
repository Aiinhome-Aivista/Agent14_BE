# """
# services/llm_service.py  — Mistral API wrapper.
# """
# import os
# from utils.logger import get_logger

# log = get_logger("llm_service")
# _API_KEY = os.getenv("MISTRAL_API_KEY", "http://122.163.121.176:3038/api/tags")
# _MODEL   = os.getenv("MISTRAL_MODEL", "mistral-small-latest")


# def chat(messages: list, temperature: float = 0.3, max_tokens: int = 1000) -> str:
#     try:
#         from mistralai import Mistral
#         client = Mistral(api_key=_API_KEY)
#         resp = client.chat.complete(
#             model=_MODEL,
#             messages=messages,
#             temperature=temperature,
#             max_tokens=max_tokens,
#         )
#         return resp.choices[0].message.content
#     except Exception as e:
#         log.error("llm_service error: %s", e)
#         return f"[LLM error: {e}]"

import os
import requests

MISTRAL_API_KEY = os.getenv("MISTRAL_API_KEY")
MISTRAL_MODEL = os.getenv("MISTRAL_MODEL", "mistral-small-latest")

def chat(messages: list, temperature: float = 0.3, max_tokens: int = 1000) -> str:
    if not MISTRAL_API_KEY:
        raise Exception("MISTRAL_API_KEY is not set in the environment.")

    url = "https://api.mistral.ai/v1/chat/completions"
    headers = {
        "Authorization": f"Bearer {MISTRAL_API_KEY}",
        "Content-Type": "application/json",
        "Accept": "application/json"
    }
    
    payload = {
        "model": MISTRAL_MODEL,
        "messages": messages,
        "temperature": temperature,
        "max_tokens": max_tokens,
        "response_format": {"type": "json_object"}
    }

    try:
        response = requests.post(url, headers=headers, json=payload, timeout=180)
        response.raise_for_status()
    except requests.exceptions.RequestException as e:
        error_msg = str(e)
        if hasattr(e, 'response') and e.response is not None:
            error_msg += f" Response: {e.response.text}"
        raise Exception(f"Mistral API error: {error_msg}")

    result = response.json()
    choices = result.get("choices", [])
    if not choices:
        raise Exception("Mistral API returned no choices.")
        
    return choices[0].get("message", {}).get("content", "").strip()