"""Long tasks: asked-for hours become a time budget instead of the step limit; normal tasks keep the step limit."""
import time

from wonba.agent.budget import over, plan, requested_hours


class S(dict):
    def get(self, k, d=None):
        return super().get(k, d)


SETTINGS = S({"agent.max_steps": 40, "agent.long_hours": 8, "agent.max_hours": 72, "agent.long_max_steps": 5000})


def test_hours_in_the_request():
    assert requested_hours("اشتغل عليها 10 ساعات") == 10
    assert requested_hours("اشتغل عليها ١٢ ساعة") == 12
    assert requested_hours("رتب الملفات خلال ثمان ساعات") == 8
    assert requested_hours("اشتغل ساعتين") == 2
    assert requested_hours("work on this for 7 hours") == 7
    assert requested_hours("run 2.5h") == 2.5
    assert requested_hours("افتح المفكرة") is None
    assert requested_hours("كم الساعة الآن") is None


def test_normal_task_keeps_the_step_limit():
    p = plan("افتح المفكرة واكتب مرحبا", SETTINGS)
    assert p == {"long": False, "hours": 0.0, "max_steps": 40, "deadline": None}
    assert not over(p)


def test_long_task_runs_on_a_time_budget():
    p = plan("اشتغل على المشروع طول الليل", SETTINGS)               # no number: the default 8 hours
    assert p["long"] and p["hours"] == 8 and p["max_steps"] == 5000
    assert 7.9 * 3600 < p["deadline"] - time.time() <= 8 * 3600
    p = plan("work on it for 30 hours", SETTINGS)
    assert p["hours"] == 30
    p = plan("work on it for 500 hours", SETTINGS)                   # capped by agent.max_hours
    assert p["hours"] == 72
    assert over({"deadline": time.time() - 1}) and not over({"deadline": time.time() + 60})
