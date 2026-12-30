import asyncio

import pytest

from decode.cli.approvals import ApprovalDenied, ApprovalGate, Decision


class FakeUser:
    """Answers from a script and remembers what it was asked."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.asked = []
        self.open_now = 0
        self.most_open = 0

    async def __call__(self, request):
        self.asked.append(request)
        self.open_now += 1
        self.most_open = max(self.most_open, self.open_now)
        await asyncio.sleep(0)
        self.open_now -= 1
        return self.answers.pop(0)


@pytest.fixture
def ran():
    return []


def tool(ran, name="tool"):
    async def execute():
        ran.append(name)
        return "ok"

    return execute


async def test_denied_command_never_runs(ran):
    gate = ApprovalGate(FakeUser(Decision.DENY))
    with pytest.raises(ApprovalDenied):
        await gate.run("bash", {"command": "rm x"}, tool(ran))
    assert ran == []


async def test_always_covers_only_the_same_command(ran):
    user = FakeUser(Decision.ALWAYS, Decision.ONCE)
    gate = ApprovalGate(user)
    for command in ["pytest", "pytest", "rm x"]:
        await gate.run("bash", {"command": command}, tool(ran))
    assert [r.preview for r in user.asked] == ["pytest", "rm x"]


async def test_only_one_question_is_open_at_a_time(ran):
    user = FakeUser(Decision.ONCE, Decision.ONCE)
    gate = ApprovalGate(user)
    await asyncio.gather(*(gate.run("bash", {"command": c}, tool(ran, c)) for c in ("a", "b")))
    assert user.most_open == 1 and ran == ["a", "b"]


async def test_reading_a_file_needs_no_approval(ran):
    user = FakeUser()
    await ApprovalGate(user).run("readFile", {"path": "a.py"}, tool(ran))
    assert user.asked == [] and ran == ["tool"]