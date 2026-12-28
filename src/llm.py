"""구조화 출력용 공통 호출: 지정한 도구를 반드시 호출하게 만든다.

일부 모델은 tool_choice {"type": "tool"} / {"type": "any"} 강제를 지원하지 않는다(400).
그럴 땐 tool_choice auto + 명시적 지시로 다시 요청하고, 그래도 글로만 답하면 한 번 더 요구한다.
한 번 400을 받으면 이후 호출은 처음부터 auto로 보낸다.
"""

from __future__ import annotations

_FORCE_UNSUPPORTED = False


def _is_force_unsupported(exc: Exception) -> bool:
    return getattr(exc, "status_code", None) == 400 and "tool_choice" in str(exc)


def _find(msg, name: str):
    return next((b.input for b in msg.content if getattr(b, "type", "") == "tool_use"
                 and getattr(b, "name", "") == name), None)


def call_tool(client, *, model: str, system: str, tools: list, tool_name: str,
              messages: list, max_tokens: int) -> dict | None:
    """tool_name 도구의 입력(dict)을 돌려준다. 끝내 호출하지 않으면 None."""
    global _FORCE_UNSUPPORTED
    nudge = f"\n\n반드시 {tool_name} 도구를 호출해서 결과를 제출하라. 일반 텍스트로 답하지 말 것."

    if not _FORCE_UNSUPPORTED:
        try:
            msg = client.messages.create(model=model, max_tokens=max_tokens, system=system, tools=tools,
                                         tool_choice={"type": "tool", "name": tool_name}, messages=messages)
            return _find(msg, tool_name)
        except Exception as exc:  # noqa: BLE001
            if not _is_force_unsupported(exc):
                raise
            _FORCE_UNSUPPORTED = True
            print("tool_choice 강제 미지원 모델 → auto 모드로 전환")

    msgs = list(messages)
    for _ in range(2):
        msg = client.messages.create(model=model, max_tokens=max_tokens, system=system + nudge, tools=tools,
                                     tool_choice={"type": "auto"}, messages=msgs)
        out = _find(msg, tool_name)
        if out is not None:
            return out
        msgs = msgs + [{"role": "assistant", "content": msg.content},
                       {"role": "user", "content": f"{tool_name} 도구를 호출해서 지금 결과를 제출하라."}]
    return None
