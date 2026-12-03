"""Exercise workspace workflows through authenticated HTTP routes and real Office files."""

import re
from io import BytesIO
from zipfile import ZipFile

from openpyxl import Workbook
from test_api import register, session, upload, wait_status

pytest_plugins = ["test_api"]


def workbook(values):
    book = Workbook()
    for value in values:
        book.active.append([value])
    stream = BytesIO()
    book.save(stream)
    book.close()
    return stream.getvalue()


def with_sheet_dimensions(original, declared):
    modified = BytesIO()
    with ZipFile(BytesIO(original)) as src, ZipFile(modified, "w") as dst:
        for entry in src.infolist():
            data = src.read(entry)
            if entry.filename == "xl/worksheets/sheet1.xml":
                data, count = re.subn(rb'<dimension ref="[^"]+"', f'<dimension ref="{declared}"'.encode(), data)
                assert count == 1
            dst.writestr(entry, data)
    return modified.getvalue()


def test_long_named_workbooks_can_be_previewed_and_managed_independently(client):
    register(client)
    first, second = session(client), session(client)
    name = "华东-" + "production-" * 17 + "核对.xlsx"
    files = []
    for sid, value in [(first, 135), (second, 246)]:
        source = workbook(["产量", value])
        item = upload(client, sid, name, source)
        preview = client.get(f"/api/files/{item['id']}/preview")
        assert preview.status_code == 200, (item["name"], preview.text)
        assert preview.json()["sheets"][0]["rows"] == [["产量"], [value]]
        assert item["name"].endswith(".xlsx")
        assert item["mime_type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        assert client.get(item["url"] + "?download=true").content == source
        files.append(item)

    assert {f["id"] for f in client.get("/api/files").json()} == {f["id"] for f in files}
    assert client.delete(f"/api/sessions/{first}").status_code == 200
    assert client.get(files[0]["url"]).status_code == 404
    assert client.get(f"/api/sessions/{second}").json()["files"] == [files[1]]
    assert client.get("/api/files").json() == [files[1]]


def test_understated_workbook_dimensions_only_report_an_observed_lower_bound(client):
    original = workbook(range(1, 1031))
    register(client)
    sid = session(client)
    for name, data, expected_total, known in [
        ("原始.xlsx", original, 1030, True),
        ("维度不足.xlsx", with_sheet_dimensions(original, "A1:A1"), 1001, False),
        ("维度与截断点重合.xlsx", with_sheet_dimensions(original, "A1:A1001"), 1001, False),
    ]:
        item = upload(client, sid, name, data)
        preview = client.get(f"/api/files/{item['id']}/preview")
        assert preview.status_code == 200, preview.text
        sheet = preview.json()["sheets"][0]
        assert sheet["rows"] == [[i] for i in range(1, 1001)]
        assert sheet["truncated"] is True
        assert sheet["total_rows"] == expected_total
        assert sheet["total_rows_known"] is known
        assert client.get(item["url"] + "?download=true").content == data


def test_complete_workbook_uses_actual_extent_even_when_declared_dimensions_are_larger(client):
    register(client)
    sid = session(client)
    original = workbook([11, 22])
    for extent in ["A1:A100", "A1:CV100"]:
        data = with_sheet_dimensions(original, extent)
        item = upload(client, sid, f"工单-{extent.split(':')[-1]}.xlsx", data)
        preview = client.get(f"/api/files/{item['id']}/preview")
        assert preview.status_code == 200, preview.text
        result = preview.json()
        sheet = result["sheets"][0]
        assert sheet["rows"] == [[11], [22]]
        assert sheet["total_rows_known"] is True
        assert (sheet["total_rows"], sheet["total_columns"]) == (2, 1)
        assert sheet["truncated"] is False
        assert result["truncated"] is False
        assert client.get(item["url"] + "?download=true").content == data


def test_parallel_approvals_cancel_retry_and_replay_stay_in_their_own_session(client, app, monkeypatch):
    from app import runtime_worker

    async def worker(*, request_approval, **kwargs):
        allowed = await request_approval("review_report", {"report": "月度核对"})
        return "已通过" if allowed else "已拒绝"

    monkeypatch.setattr(runtime_worker, "run_agent_in_worker", worker)
    app.state.settings.api_key = "local-worker-fixture"
    register(client)
    first, second = session(client), session(client)
    prompt = {"client_request_id": "monthly-review", "content": "复核月度报告"}

    def start_review(sid, payload):
        response = client.post(f"/api/sessions/{sid}/runs", json=payload)
        assert response.status_code == 201, response.text
        rid = response.json()["id"]
        wait_status(client, rid, {"awaiting_approval"})
        events = client.get(f"/api/runs/{rid}/timeline").json()["events"]
        [approval] = [e for e in events if e["type"] == "approval.required"]
        return rid, {"approval_id": approval["data"]["id"], "approved": True}

    one, approve_one = start_review(first, prompt)
    two, approve_two = start_review(second, prompt)
    assert one != two
    assert client.post(f"/api/runs/{one}/approve", json=approve_two).status_code == 404
    assert client.post(f"/api/runs/{two}/cancel").json()["status"] == "cancelled"
    assert client.post(f"/api/runs/{two}/approve", json=approve_two).status_code == 409
    replay_request = client.post(f"/api/sessions/{second}/runs", json=prompt).json()
    assert (replay_request["id"], replay_request["status"]) == (two, "cancelled")

    assert client.post(f"/api/runs/{one}/approve", json=approve_one).status_code == 200
    wait_status(client, one, {"completed"})
    assert client.post(f"/api/runs/{one}/approve", json=approve_one).status_code == 409
    followup, decision = start_review(second, {**prompt, "client_request_id": "monthly-review-retry"})
    assert client.post(f"/api/runs/{followup}/approve", json={**decision, "approved": False}).status_code == 200
    wait_status(client, followup, {"completed"})
    first_chat = client.get(f"/api/sessions/{first}").json()
    second_chat = client.get(f"/api/sessions/{second}").json()
    assert [m["content"] for m in first_chat["messages"]] == [prompt["content"], "已通过"]
    assert [m["content"] for m in second_chat["messages"]] == [prompt["content"], prompt["content"], "已拒绝"]
    assert [r["status"] for r in second_chat["runs"]] == ["cancelled", "completed"]

    page = client.get(f"/api/runs/{one}/timeline", params={"limit": 2}).json()
    assert page["has_more"]
    resumed = client.get(f"/api/runs/{one}/timeline", params={"after": page["next_cursor"]}).json()
    assert not resumed["has_more"]
    assert [e["type"] for e in resumed["events"]] == ["approval.resolved", "run.completed"]
    stream = client.get(f"/api/runs/{one}/events?after=0", headers={"Last-Event-ID": str(page["next_cursor"])})
    ids = [int(line[4:]) for line in stream.text.splitlines() if line.startswith("id: ")]
    assert ids == [e["sequence"] for e in resumed["events"]]
