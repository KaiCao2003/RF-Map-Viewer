import hashlib

from httpx import Cookies
from io import BytesIO
from zipfile import ZipFile

from fastapi import FastAPI, Request
from fastapi.testclient import TestClient

from rfmapping_web.asgi_access_gate import install_access_gate
from rfmapping_web.config import Settings
from rfmapping_web.middleware import DirectAccessMiddleware
from rfmapping_web.release_addons import Addon
from rfmapping_web.utility_store import PROFILE_COOKIE, UtilityStore, register_store_routes


def test_opt_in_refresh_user_isolation_and_repair(tmp_path):
    archive = BytesIO()
    with ZipFile(archive, "w") as output:
        output.writestr("__init__.py", "test fixture")
    content = archive.getvalue()
    digest = hashlib.sha256(content).hexdigest()
    releases = []
    downloads = []

    def release():
        version = "1.1.0" if releases else "1.0.0"
        releases.append(version)
        return "addons-v" + version, {"ccg": Addon("ccg", "CCG", "Spike pairs", version, f"ccg-{version}.zip", digest)}

    config = Settings(tmp_path/"inputs", tmp_path/"cache", tmp_path/"exports", gate_db_path=tmp_path/"gate.sqlite")
    store = UtilityStore(config)
    store.catalog_source = release
    store.download = lambda url: downloads.append(url) or content
    app = FastAPI()
    install_access_gate(app, app_name="RF", base_path="/rfmapping", cookie_name="rfmapping_session",
                        csrf_cookie_name="rfmapping_csrf", session_db=config.gate_db_path)
    register_store_routes(app, store)

    @app.get("/api/test-installed")
    def check(request: Request):
        return store.require(request, "ccg").name

    def login(client):
        token, csrf = app.state.access_gate.issue_session()
        client.cookies.set("rfmapping_session", token)
        client.headers.update({"X-CSRF-Token": csrf, "Sec-Fetch-Site": "same-origin"})

    app.add_middleware(DirectAccessMiddleware, allowed_networks=("127.0.0.1/32",), prefix="/rfmapping")
    base = "/rfmapping/api/utilities"
    with TestClient(app, client=("127.0.0.1", 1234)) as alice:
        assert alice.get(base + "/catalog").status_code == 401
        login(alice)
        assert alice.get(base + "/catalog").json()["items"][0]["installedVersion"] is None
        browser = alice.cookies.get(PROFILE_COOKIE)
        assert browser and not downloads
        assert alice.post(base + "/ccg/install").status_code == 204
        assert alice.get("/rfmapping/api/test-installed").json() == "ccg-1.0.0.zip"
        login(alice)
        assert alice.get(base + "/catalog").json()["items"][0]["installedVersion"] == "1.0.0"
        alice_cookies = Cookies(alice.cookies)
        alice_csrf = alice.headers["X-CSRF-Token"]
        alice.cookies.clear()
        login(alice)
        assert alice.get(base + "/catalog", headers={"X-Forwarded-User": browser}).json()["items"][0]["installedVersion"] is None
        assert alice.get("/rfmapping/api/test-installed").status_code == 409
        alice.cookies = alice_cookies
        alice.headers["X-CSRF-Token"] = alice_csrf
        assert alice.get(base + "/catalog?refresh=true").json()["items"][0]["version"] == "1.1.0"
        store.download = lambda url: b"incomplete"
        assert alice.post(base + "/ccg/install").status_code == 502
        assert alice.get("/rfmapping/api/test-installed").json() == "ccg-1.0.0.zip"
        store.download = lambda url: content
        assert alice.post(base + "/ccg/install").status_code == 204
        assert alice.get("/rfmapping/api/test-installed").json() == "ccg-1.1.0.zip"
        next(store.root.glob("packages/*/ccg/ccg-1.1.0.zip")).write_bytes(b"damaged")
        assert alice.get("/rfmapping/api/test-installed").status_code == 409
        assert alice.post(base + "/ccg/install").status_code == 204
        assert alice.get("/rfmapping/api/test-installed").status_code == 200
        assert alice.delete(base + "/ccg").status_code == 204
        assert alice.get("/rfmapping/api/test-installed").status_code == 409
