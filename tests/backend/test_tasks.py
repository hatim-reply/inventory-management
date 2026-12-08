"""
Tests for task API endpoints.
"""
import pytest

import main


@pytest.fixture(autouse=True)
def reset_tasks():
    """Start each test with no API tasks and a fresh ID counter."""
    saved_tasks, saved_next_id = list(main.tasks), main._next_task_id
    main.tasks.clear()
    main._next_task_id = 1
    yield
    main.tasks[:] = saved_tasks
    main._next_task_id = saved_next_id


def _create(client, title="Review Q4 stock", priority="high", due="2026-12-15"):
    return client.post("/api/tasks", json={"title": title, "priority": priority, "dueDate": due})


class TestTaskEndpoints:
    """Test suite for task-related endpoints."""

    def test_get_all_tasks_empty(self, client):
        """Test that the task list starts empty."""
        response = client.get("/api/tasks")
        assert response.status_code == 200
        assert response.json() == []

    def test_create_task(self, client):
        """Test creating a task."""
        response = _create(client)
        assert response.status_code == 201

        task = response.json()
        assert task == {
            "id": "task-1",
            "title": "Review Q4 stock",
            "priority": "high",
            "dueDate": "2026-12-15",
            "status": "pending",
        }

    def test_task_ids_are_strings(self, client):
        """Test IDs are strings so they never collide with numeric mock task IDs."""
        task = _create(client).json()
        assert isinstance(task["id"], str)

    def test_get_tasks_newest_first(self, client):
        """Test that tasks are listed newest first."""
        _create(client, title="First")
        _create(client, title="Second")

        titles = [t["title"] for t in client.get("/api/tasks").json()]
        assert titles == ["Second", "First"]

    def test_toggle_task(self, client):
        """Test toggling a task to completed and back to pending."""
        task_id = _create(client).json()["id"]

        response = client.patch(f"/api/tasks/{task_id}")
        assert response.status_code == 200
        assert response.json()["status"] == "completed"

        response = client.patch(f"/api/tasks/{task_id}")
        assert response.json()["status"] == "pending"

    def test_delete_task(self, client):
        """Test deleting a task."""
        task_id = _create(client).json()["id"]

        response = client.delete(f"/api/tasks/{task_id}")
        assert response.status_code == 204
        assert client.get("/api/tasks").json() == []

    def test_task_ids_not_reused_after_delete(self, client):
        """Test that deleting a task doesn't cause a later task to reuse its ID."""
        first = _create(client, title="A").json()
        second = _create(client, title="B").json()
        client.delete(f"/api/tasks/{first['id']}")

        third = _create(client, title="C").json()
        assert third["id"] not in {first["id"], second["id"]}

    @pytest.mark.parametrize("method", ["patch", "delete"])
    def test_nonexistent_task(self, client, method):
        """Test toggling or deleting a task that doesn't exist."""
        response = getattr(client, method)("/api/tasks/nonexistent-999")
        assert response.status_code == 404
        assert "not found" in response.json()["detail"].lower()

    @pytest.mark.parametrize("body", [
        {"title": "", "priority": "high", "dueDate": "2026-12-15"},
        {"title": "X", "priority": "urgent", "dueDate": "2026-12-15"},
        {"title": "X", "priority": "high", "dueDate": "tomorrow"},
        {"title": "X", "priority": "high"},
    ])
    def test_create_task_invalid_input(self, client, body):
        """Test that invalid task input is rejected."""
        response = client.post("/api/tasks", json=body)
        assert response.status_code == 422
