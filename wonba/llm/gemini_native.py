"""Google Gemini through its native API (``models/<model>:generateContent``).

Keys made in Google AI Studio since 2026 are "auth keys" that start with ``AQ.``. Google's
OpenAI-compatible endpoint rejects them when they are sent as ``Authorization: Bearer``;
the native API accepts them in the ``x-goog-api-key`` header (older ``AIza`` keys work the
same way). This module converts OpenAI-style chat messages and tools to the native request
and the native reply back, so the rest of WONBA keeps speaking the OpenAI format.
"""
from __future__ import annotations

import json
import re
import time
import urllib.parse

HOST = "generativelanguage.googleapis.com"
DEFAULT_BASE = "https://generativelanguage.googleapis.com/v1beta"
# Google documents this value for function calls that did not come from Gemini itself
# (for example a history replayed from another model, or one whose signature was not kept).
SKIP_SIGNATURE = "skip_thought_signature_validator"
ALIASES = {"strong": "gemini-pro-latest", "medium": "gemini-flash-latest", "light": "gemini-flash-lite-latest"}
FAMILY = {
    "strong": re.compile(r"^gemini-(\d+(?:\.\d+)?)-pro(-preview)?$"),
    "medium": re.compile(r"^gemini-(\d+(?:\.\d+)?)-flash(-preview)?$"),
    "light": re.compile(r"^gemini-(\d+(?:\.\d+)?)-flash-lite(-preview)?$"),
}


def is_gemini(base_url: str) -> bool:
    return (urllib.parse.urlsplit(base_url or "").hostname or "").lower() == HOST


def native_base(base_url: str) -> str:
    """The native API root for any Gemini URL, the OpenAI-compatible one included."""
    parts = urllib.parse.urlsplit(base_url or DEFAULT_BASE)
    version = next((p for p in parts.path.split("/") if re.fullmatch(r"v\d+(?:beta|alpha)?\d*", p)), "v1beta")
    return f"{parts.scheme or 'https'}://{parts.netloc or HOST}/{version}"


def family_of(model: str) -> str:
    m = (model or "").lower()
    return "light" if "lite" in m else "strong" if "-pro" in m else "medium"


def pick_model(tier: str, names: list) -> str | None:
    """The tier's ``-latest`` alias when offered, else the newest stable model of its family."""
    if ALIASES.get(tier) in names:
        return ALIASES[tier]
    best = None
    for name in names:
        m = FAMILY.get(tier, FAMILY["medium"]).match(name)
        if not m:
            continue
        key = (float(m.group(1)), m.group(2) is None)        # newer first, stable over preview
        if best is None or key > best[0]:
            best = (key, name)
    return best[1] if best else None


def model_names(listing: dict) -> list:
    return [m["name"].split("/", 1)[-1] for m in listing.get("models") or []
            if isinstance(m, dict) and m.get("name") and "generateContent" in (m.get("supportedGenerationMethods") or [])]


def _text_of(content) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "".join(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text")
    return ""


def _user_parts(content) -> list:
    parts = []
    if isinstance(content, list):
        for p in content:
            if not isinstance(p, dict):
                continue
            if p.get("type") == "text" and p.get("text"):
                parts.append({"text": p["text"]})
            elif p.get("type") == "image_url":
                url = p.get("image_url")
                url = url.get("url", "") if isinstance(url, dict) else str(url or "")
                m = re.match(r"^data:([^;,]+);base64,(.+)$", url, re.S)
                if m:
                    parts.append({"inlineData": {"mimeType": m.group(1), "data": m.group(2)}})
    else:
        text = _text_of(content)
        if text:
            parts.append({"text": text})
    return parts or [{"text": "."}]


def _as_object(raw, wrap: str) -> dict:
    if isinstance(raw, dict):
        return raw
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return {}
    try:
        value = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError:
        return {wrap: raw}
    return value if isinstance(value, dict) else {wrap: value}


def to_request(messages: list, tools: list | None = None, temperature: float | None = None,
               max_tokens: int | None = None, json_schema: dict | None = None, thinking: str = "") -> dict:
    system, contents, names = [], [], {}

    def push(role: str, parts: list):
        if contents and contents[-1]["role"] == role:
            contents[-1]["parts"].extend(parts)          # Gemini wants user and model turns to alternate
        else:
            contents.append({"role": role, "parts": list(parts)})

    for msg in messages or []:
        if not isinstance(msg, dict):
            continue
        role = msg.get("role")
        if role in ("system", "developer"):
            text = _text_of(msg.get("content"))
            if text:
                system.append(text)
        elif role == "user":
            push("user", _user_parts(msg.get("content")))
        elif role == "assistant":
            parts = []
            text = _text_of(msg.get("content"))
            if text:
                parts.append({"text": text})
            for i, call in enumerate(msg.get("tool_calls") or []):
                fn = call.get("function") or {}
                if call.get("id"):
                    names[call["id"]] = fn.get("name", "")
                part = {"functionCall": {"name": fn.get("name", ""), "args": _as_object(fn.get("arguments"), "raw")}}
                sig = ((call.get("extra_content") or {}).get("google") or {}).get("thought_signature")
                if sig or i == 0:
                    part["thoughtSignature"] = sig or SKIP_SIGNATURE
                parts.append(part)
            if parts:
                push("model", parts)
        elif role == "tool":
            name = names.get(msg.get("tool_call_id") or "") or msg.get("name") or "tool"
            push("user", [{"functionResponse": {"name": name,
                                                "response": _as_object(_text_of(msg.get("content")), "result")}}])
    if not contents or contents[0]["role"] != "user":
        contents.insert(0, {"role": "user", "parts": [{"text": "."}]})
    req = {"contents": contents}
    if system:
        req["systemInstruction"] = {"parts": [{"text": "\n\n".join(system)}]}
    decls = []
    for t in tools or []:
        fn = t.get("function", t) if isinstance(t, dict) else {}
        if fn.get("name"):
            decls.append({"name": fn["name"], "description": fn.get("description", ""),
                          "parametersJsonSchema": fn.get("parameters") or {"type": "object", "properties": {}}})
    if decls:
        req["tools"] = [{"functionDeclarations": decls}]
    cfg = {}
    if temperature is not None:
        cfg["temperature"] = temperature
    if max_tokens:
        cfg["maxOutputTokens"] = int(max_tokens)
    if json_schema:
        cfg["responseMimeType"] = "application/json"
        cfg["responseJsonSchema"] = json_schema
    if thinking:
        cfg["thinkingConfig"] = {"thinkingLevel": thinking}
    if cfg:
        req["generationConfig"] = cfg
    return req


_FINISH = {"MAX_TOKENS": "length", "SAFETY": "content_filter", "RECITATION": "content_filter",
           "BLOCKLIST": "content_filter", "PROHIBITED_CONTENT": "content_filter"}


def from_response(data: dict) -> dict:
    """{content, tool_calls:[{id,name,arguments,signature}], finish_reason, usage} in OpenAI terms."""
    cands = (data or {}).get("candidates") or []
    cand = cands[0] if cands else None
    text, calls, stamp = [], [], format(int(time.time() * 1000), "x")
    for part in ((cand or {}).get("content") or {}).get("parts") or []:
        if part.get("functionCall"):
            fc = part["functionCall"]
            calls.append({"id": f"call_{stamp}_{len(calls)}", "name": fc.get("name", ""),
                          "arguments": fc.get("args") if isinstance(fc.get("args"), dict) else {},
                          "signature": part.get("thoughtSignature", "")})
        elif isinstance(part.get("text"), str) and not part.get("thought"):
            text.append(part["text"])
    finish = "tool_calls" if calls else _FINISH.get((cand or {}).get("finishReason", ""), "stop")
    content = "".join(text)
    if cand is None:
        content, finish = "تعذّر الرد على هذا الطلب.", "content_filter"
    um = (data or {}).get("usageMetadata") or {}
    usage = {"prompt_tokens": um.get("promptTokenCount", 0),
             "completion_tokens": um.get("candidatesTokenCount", 0) + um.get("thoughtsTokenCount", 0),
             "total_tokens": um.get("totalTokenCount", 0)}
    return {"content": content, "tool_calls": calls, "finish_reason": finish, "usage": usage}
