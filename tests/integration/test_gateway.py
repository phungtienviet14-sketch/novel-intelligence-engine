"""Every attempt of a model call is paid for on its own: what the provider may have billed is
recorded even when no answer came back."""

from __future__ import annotations

from decimal import Decimal

import httpx
import pytest
from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from nie_core.db.models import ModelInvocation, WritingProject
from nie_core.llm.artifacts import load_artifact
from nie_core.llm.budget import BudgetedLlm
from nie_core.llm.openai_compat import OpenAICompatClient
from nie_core.llm.types import LlmFatalError, LlmFormatError, LlmTransientError, LlmTruncated
from nie_core.services import rights

MSG = [{"role": "user", "content": "x" * 200}]
MAX_TOKENS = 1000
# test models cost 1 USD per 1M tokens: len//2 + 8 input tokens and every allowed output token
WORST = Decimal("0.001108")
ACTUAL = Decimal("0.000004")


def ok(text: str = "xong", *, finish: str | None = "stop", usage: bool = True) -> httpx.Response:
    body: dict = {"choices": [{"message": {"content": text}, "finish_reason": finish}]}
    if usage:
        body["usage"] = {"prompt_tokens": 3, "completion_tokens": 1}
    return httpx.Response(200, json=body)


@pytest.fixture
def setup(engine, api_settings):
    priced = api_settings.model_copy(
        update={"llm_provider": "openai_compat", "llm_model_writer": "mock-writer"}
    )
    sf = sessionmaker(engine, expire_on_commit=False)
    with sf() as s:
        project = WritingProject(slug="g1", title="G")
        s.add(project)
        s.commit()
        pid = project.id
        rights.grant(
            s,
            pid,
            basis="OWN_WORK",
            providers=["api.example.test"],
            attestation="Tôi là tác giả của truyện",
            created_by="t",
        )

    def build(*steps, attempts: int = 4):
        queue = list(steps)
        sent: list[int] = []
        waits: list[float] = []

        def handler(request):
            sent.append(1)
            step = queue.pop(0)
            if isinstance(step, Exception):
                raise step
            return step

        client = OpenAICompatClient(
            "https://api.example.test/v1",
            "k",
            http=httpx.Client(transport=httpx.MockTransport(handler)),
            sleep=waits.append,
            max_attempts=attempts,
        )
        llm = BudgetedLlm(client, sf, priced, pid, budget_usd=5.0)

        def call() -> str:
            return llm.complete(role="writer", messages=MSG, max_tokens=MAX_TOKENS)

        return call, sent, waits

    def charged() -> list[Decimal]:
        with sf() as s:
            rows = s.scalars(select(ModelInvocation).order_by(ModelInvocation.created_at)).all()
        assert all(row.status != "RESERVED" for row in rows)  # no hold is left behind
        return [row.cost_usd for row in rows if row.cost_usd]

    return build, charged


def test_a_read_timeout_is_charged_at_the_held_amount_and_retried(setup):
    build, charged = setup
    call, sent, waits = build(httpx.ReadTimeout("slow"), ok())
    assert call() == "xong"
    assert len(sent) == 2 and waits == [2]
    assert charged() == [WORST, ACTUAL]


@pytest.mark.parametrize(
    "failure",
    [
        httpx.ConnectError("no route"),
        httpx.ConnectTimeout("no route"),
        httpx.PoolTimeout("busy"),
        httpx.Response(429),
        httpx.Response(408),
    ],
)
def test_a_request_the_provider_never_took_costs_nothing(setup, failure):
    build, charged = setup
    call, sent, _ = build(failure, ok())
    assert call() == "xong"
    assert len(sent) == 2
    assert charged() == [ACTUAL]


def test_every_server_error_is_charged_and_the_last_one_surfaces(setup):
    build, charged = setup
    call, sent, waits = build(httpx.Response(500), httpx.Response(504), attempts=2)
    with pytest.raises(LlmTransientError) as info:
        call()
    assert len(sent) == 2 and waits == [2]
    assert "2 lần" in str(info.value)
    assert charged() == [WORST, WORST]


def test_an_unreadable_success_is_charged(setup):
    build, charged = setup
    call, _, _ = build(httpx.Response(200, json={"oops": 1}), ok())
    assert call() == "xong"
    assert charged() == [WORST, ACTUAL]


def test_a_success_without_usage_is_charged_at_the_held_amount(setup):
    build, charged = setup
    call, _, _ = build(ok(usage=False))
    assert call() == "xong"
    assert charged() == [WORST]


@pytest.mark.parametrize("finish", ["length", "content_filter"])
def test_a_cut_off_answer_is_billed_but_never_returned(setup, finish):
    build, charged = setup
    call, sent, _ = build(ok("dở dang", finish=finish))
    with pytest.raises(LlmTruncated) as info:
        call()
    assert isinstance(info.value, LlmFormatError)
    assert info.value.text == "dở dang" and info.value.finish_reason == finish
    assert len(sent) == 1
    assert charged() == [ACTUAL]


def test_an_interrupted_generation_is_retried(setup):
    build, charged = setup
    call, sent, _ = build(ok(finish="insufficient_system_resource"), ok())
    assert call() == "xong"
    assert len(sent) == 2
    assert charged() == [ACTUAL, ACTUAL]


def test_a_missing_finish_reason_counts_as_a_full_answer(setup):
    build, _ = setup
    call, _, _ = build(ok(finish=None))
    assert call() == "xong"


def test_a_refused_request_costs_nothing(setup):
    build, charged = setup
    call, sent, _ = build(httpx.Response(401))
    with pytest.raises(LlmFatalError):
        call()
    assert len(sent) == 1
    assert charged() == []


def test_each_attempt_is_traceable_to_what_was_sent_and_received(setup, engine, api_settings):
    build, _ = setup
    call, _, _ = build(httpx.ReadTimeout("slow"), ok("chữ trả về"))
    call()
    with sessionmaker(engine)() as s:
        first, second = s.scalars(
            select(ModelInvocation).order_by(ModelInvocation.attempt_no)
        ).all()
    assert (first.call_id, first.attempt_no, first.status) == (
        second.call_id,
        1,
        "OUTCOME_UNKNOWN",
    )
    assert second.attempt_no == 2 and second.status == "OK" and second.egress_event_id
    root = api_settings.data_root
    assert load_artifact(root, second.request_sha256)["messages"] == MSG
    assert load_artifact(root, second.response_sha256)["text"] == "chữ trả về"
    assert first.response_sha256 is None
