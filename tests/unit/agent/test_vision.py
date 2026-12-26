# -*- coding: utf-8 -*-
"""An image in a tool result: how it is sent to FilterMate Cloud, and that it goes with its own request only."""
import json

import pytest

from core.agent.messages import (
    ROLE_ASSISTANT, ROLE_USER, Message, OpaquePart, TextPart, ToolCallPart, ToolResultPart,
)
from core.agent.providers import create_provider
from core.agent.providers.anthropic_messages import AnthropicProvider
from core.agent.providers.base import ProviderConfig
from core.agent.session import IMAGE_GONE, AgentSession
from core.agent.tool_catalog import MCP_ONLY, VIEW_MAP, ToolSpec, chat_tools
from core.agent.tool_executor import ToolExecutor, WithImages

pytestmark = pytest.mark.unit

IMAGE = ("image/jpeg", "AAAA")
LOOK = ToolSpec(name="look", description="Look", input_schema={"type": "object", "properties": {}}, read_only=True)


def conversation():
    return [Message(ROLE_USER, (TextPart("montre la carte"),)),
            Message(ROLE_ASSISTANT, (ToolCallPart("c1", "look", {}),)),
            Message(ROLE_USER, (ToolResultPart("c1", '{"width": 1024}', images=(IMAGE,)),))]


def body(messages):
    provider = create_provider(ProviderConfig("claude-haiku-5-5", api_key="the session"))
    return json.loads(provider.build_request("S", messages, [LOOK]).body)


def test_the_cloud_gets_the_image_in_the_tool_result():
    result = body(conversation())["messages"][-1]["content"][0]
    assert result["type"] == "tool_result" and result["content"] == [
        {"type": "text", "text": '{"width": 1024}'},
        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": "AAAA"}}]


def test_a_result_without_image_is_sent_as_before():
    plain = [Message(ROLE_USER, (TextPart("x"),)), Message(ROLE_ASSISTANT, (ToolCallPart("c1", "look", {}),)),
             Message(ROLE_USER, (ToolResultPart("c1", "{}"),))]
    assert body(plain)["messages"][-1]["content"][0]["content"] == "{}"


def test_a_handler_answers_with_an_image():
    executor = ToolExecutor([LOOK], {"look": lambda args: WithImages({"width": 512}, (IMAGE,))})
    result = executor.execute(ToolCallPart("c1", "look", {}))
    assert not result.is_error and json.loads(result.content) == {"width": 512} and result.images == (IMAGE,)


def test_an_image_goes_with_its_own_request_only():
    session = AgentSession(AnthropicProvider(ProviderConfig("m")), [LOOK], "S")
    session._messages.extend(conversation())
    first = json.loads(session.next_request().body)["messages"][-1]["content"][0]["content"]
    assert isinstance(first, list)  # sent while the request it belongs to goes on
    session.add_user_text("et maintenant ?")
    result = session.messages[2].parts[0]
    assert result.images == () and result.content.endswith(IMAGE_GONE)
    sent = session.next_request().body
    assert "AAAA" not in (sent.decode("utf-8") if isinstance(sent, bytes) else sent)


def _thought(rank):
    return OpaquePart("anthropic", {"type": "thinking", "thinking": "", "signature": f"signature {rank}"})


def test_an_image_left_out_takes_the_reasoning_that_followed_it():
    """The provider takes a block of its reasoning back only after the very messages it followed: one kept after a
    message that changed would have the whole request refused. What came before the image stays."""
    session = AgentSession(create_provider(ProviderConfig("claude-haiku-5-5", api_key="the session")), [LOOK], "S")
    session._messages.append(Message(ROLE_USER, (TextPart("compare"),)))
    for rank in range(4):
        session._messages += [
            Message(ROLE_ASSISTANT, (_thought(rank), ToolCallPart(f"c{rank}", "look", {}))),
            Message(ROLE_USER, (ToolResultPart(f"c{rank}", "{}", images=(("image/jpeg", str(rank) * 600_000),)),))]
    sent = json.loads(session.next_request().body)["messages"]
    assert session.images_left_out == 1
    assert [block["signature"] for message in sent for block in message["content"] if block["type"] == "thinking"] == [
        "signature 0"]
    assert [block["id"] for message in sent for block in message["content"] if block["type"] == "tool_use"] == [
        "c0", "c1", "c2", "c3"]


def test_view_map_belongs_to_the_chat_and_only_reads():
    tool = {item.name: item for item in chat_tools()}[VIEW_MAP]
    assert tool.chat_only and tool.read_only and not tool.requires_confirmation
    assert VIEW_MAP not in {item.name for item in MCP_ONLY}
