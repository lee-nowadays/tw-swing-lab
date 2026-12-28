"""晚上的鬧鐘也管美股更新：早上一開始看，GitHub 還沒跑才按。不連網。"""

from test_keep_awake import at, k, simulate


def us(gh):
    return [p for p in gh.pressed if p[1] == "us-daily.yml"]


def test_us_update_is_pressed_first_thing_when_it_has_not_run():
    gh, _, end = simulate("2026-12-26T08:00:00")  # 週六：美股週五的收盤
    assert us(gh) == [("08:00", "us-daily.yml", {})]
    assert us(simulate(end.isoformat()[:19], gh.runs)[0]) == []  # 下一棒不再按
    assert us(simulate("2026-12-29T08:00:00")[0]) == [("08:00", "us-daily.yml", {})]  # 週二


def test_us_update_is_not_pressed_when_it_ran():
    ran = [("us-daily.yml", at("2026-12-26T06:35:00"), "schedule", None)]
    assert us(simulate("2026-12-26T08:00:00", ran)[0]) == []


def test_us_update_has_no_monday_or_sunday():
    for day in ("2026-12-27", "2026-12-28"):
        assert us(simulate(f"{day}T08:00:00")[0]) == []


def test_taiwan_updates_stay_on_weekdays():
    assert {wf for _, wf, _ in k.due(at("2026-12-26T23:50:00"))} == {"us-daily.yml", "forward-us.yml"}  # 週六早上是美股週五的收盤
    assert k.due(at("2026-12-27T23:50:00")) == []
