import asyncio
import unittest

from fastapi import FastAPI
from fastapi.exceptions import RequestValidationError
from fastapi.testclient import TestClient
from starlette.requests import Request

from app.main import validation_error_handler
from app.routes.findings import get_db, router as findings_router


class RequestValidationHandlerTests(unittest.TestCase):
    def test_empty_assigned_owner_returns_safe_readable_422(self):
        app = FastAPI()
        app.add_exception_handler(RequestValidationError, validation_error_handler)
        app.include_router(findings_router)

        def no_database_access():
            yield None

        app.dependency_overrides[get_db] = no_database_access
        client = TestClient(app, raise_server_exceptions=False)

        response = client.post("/api/findings", json={
            "title": "Review account termination process",
            "description": "Confirm the current documented process.",
            "control_id": "A.5.18",
            "severity": "Medium",
            "assigned_owner": "",
        })

        self.assertEqual(response.status_code, 422)
        payload = response.json()
        self.assertEqual(payload["detail"], "Invalid request data.")
        assigned_owner_error = next(
            error for error in payload["errors"]
            if error["loc"] == ["body", "assigned_owner"]
        )
        self.assertIn("cannot be blank", assigned_owner_error["msg"])
        self.assertEqual(assigned_owner_error["type"], "value_error")
        self.assertNotIn("ctx", assigned_owner_error)
        self.assertNotIn("input", assigned_owner_error)

    def test_custom_value_error_details_and_input_are_not_exposed(self):
        request = Request({"type": "http", "headers": []})
        exception = RequestValidationError([{
            "loc": ("body", "field"),
            "msg": "Value error, confidential internal detail",
            "type": "value_error",
            "input": "confidential input",
            "ctx": {"error": ValueError("confidential internal detail")},
        }])

        response = asyncio.run(validation_error_handler(request, exception))
        body = response.body.decode("utf-8")

        self.assertEqual(response.status_code, 422)
        self.assertNotIn("confidential", body)
        self.assertIn("Invalid value.", body)


if __name__ == "__main__":
    unittest.main()
