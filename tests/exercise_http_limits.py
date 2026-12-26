"""Exercise request limits through the real API with a small test threshold."""
import tempfile
from tests.db_target import configure


def main():
    with tempfile.TemporaryDirectory(prefix="rx-limits-") as temp:
        configure(temp)
        from fastapi.testclient import TestClient
        from recon.api import app
        from recon import http_limits
        http_limits.JSON_LIMIT = 128
        http_limits.UPLOAD_LIMIT = 2048
        with TestClient(app) as client:
            # A declared oversized body is rejected before parsing.
            response = client.post("/api/runs", content=b"x" * 129)
            assert response.status_code == 413, response.text
            assert response.headers["cache-control"] == "no-store"
            # A stream without Content-Length is also counted.
            response = client.post("/api/runs", content=iter([b"x" * 80, b"x" * 80]))
            assert response.status_code == 413, response.text
            # Multipart is limited while the parser reads it.
            response = client.post("/api/inspect", files={"file": ("large.csv", b"x" * 3000)},
                                   data={"kind": "internal"})
            assert response.status_code == 413, response.text
            boundary = b"test-boundary"
            body = (b"--" + boundary + b'\r\nContent-Disposition: form-data; name="file"; filename="x.csv"'
                    b"\r\n\r\n" + b"x" * 3000 + b"\r\n--" + boundary + b"--\r\n")
            response = client.post("/api/inspect", content=iter([body[:500], body[500:]]),
                headers={"Content-Type": "multipart/form-data; boundary=test-boundary"})
            assert response.status_code == 413, response.text
            response = client.post("/api/runs", content=b"{}", headers={"Content-Type": "application/json"})
            assert response.status_code == 422, response.text
    print("PASS declared and streamed body limits, including multipart")


if __name__ == "__main__":
    main()
