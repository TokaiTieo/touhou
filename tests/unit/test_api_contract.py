"""Frontend-to-backend HTTP API contract parity test (E-P2-1).

Scans every API call in `js/` (`apiCall`, `streamApiCall`, `downloadAuthenticatedFile`,
`fetch('/api/...')`) and asserts that every single path + HTTP method matches a
registered route in FastAPI `app.routes`.
"""

from pathlib import Path
import re
import unittest

from fastapi.routing import APIRoute

from backend.api import app

REPO_ROOT = Path(__file__).resolve().parents[2]
JS_DIR = REPO_ROOT / "js"


def _compile_route_pattern(route_path: str) -> re.Pattern:
    # Convert FastAPI path templates like /api/ghost/npcs/by_scene/{scene_name}
    # and /avatars/{filename:path} to anchored regexes.
    escaped = re.escape(route_path)
    escaped = re.sub(r"\\\{[^}]+:path\\\}", r".+", escaped)
    escaped = re.sub(r"\\\{[^}]+\\\}", r"[^/]+", escaped)
    return re.compile(f"^{escaped}$")


def _extract_js_api_calls() -> list[tuple[str, str, str]]:
    """Return list of (rel_file, method, full_api_path) found across js/."""
    calls: list[tuple[str, str, str]] = []
    # Match apiCall('/ghost/...', { method: 'POST', ... }) or apiCall(`/ghost/...`)
    api_call_re = re.compile(
        r"\b(?P<fn>apiCall|streamApiCall|downloadAuthenticatedFile)\(\s*(?P<q>['\"`])(?P<path>/[^'\"`]+?)(?P=q)(?P<tail>[^;]{0,220})",
        re.DOTALL,
    )
    fetch_re = re.compile(
        r"\bfetch\(\s*(?P<q>['\"`])(?P<path>/api/[^'\"`]+?)(?P=q)(?P<tail>[^;]{0,220})",
        re.DOTALL,
    )
    method_re = re.compile(r"method\s*:\s*['\"]([A-Z]+)['\"]")

    for js_file in sorted(JS_DIR.rglob("*.js")):
        if "vendor" in js_file.parts:
            continue
        text = js_file.read_text(encoding="utf-8")
        rel = js_file.relative_to(REPO_ROOT).as_posix()

        for match in api_call_re.finditer(text):
            fn = match.group("fn")
            raw_path = match.group("path")
            tail = match.group("tail")
            if raw_path == "/ghost/${entry.kind}":
                # Dynamic pending-turn replay dispatches to environment_interact / npc_dialogue
                calls.append((rel, "POST", "/api/ghost/environment_interact"))
                calls.append((rel, "POST", "/api/ghost/npc_dialogue"))
                continue
            # Strip query string and trailing ${query} suffix
            path_only = raw_path.split("?", 1)[0]
            path_only = re.sub(r"(?<!/)\$\{[^}]+\}$", "", path_only)
            path_only = re.sub(r"\$\{[^}]+\}", "PLACEHOLDER", path_only)
            if path_only.endswith("/") and tail.lstrip().startswith("+"):
                path_only += "PLACEHOLDER"
            full_path = path_only if path_only.startswith("/api/") else f"/api{path_only}"
            if fn == "streamApiCall":
                method = "POST"
            elif fn == "downloadAuthenticatedFile":
                method = "GET"
            else:
                m = method_re.search(tail)
                method = m.group(1) if m else "GET"
            calls.append((rel, method, full_path))

        for match in fetch_re.finditer(text):
            raw_path = match.group("path")
            tail = match.group("tail")
            path_only = raw_path.split("?", 1)[0]
            path_only = re.sub(r"(?<!/)\$\{[^}]+\}$", "", path_only)
            path_only = re.sub(r"\$\{[^}]+\}", "PLACEHOLDER", path_only)
            if path_only.endswith("/") and tail.lstrip().startswith("+"):
                path_only += "PLACEHOLDER"
            m = method_re.search(tail)
            method = m.group(1) if m else "GET"
            calls.append((rel, method, path_only))

    return calls


class ApiContractParityTests(unittest.TestCase):
    def test_all_frontend_api_calls_match_registered_fastapi_routes(self):
        registered: list[tuple[set[str], re.Pattern, str]] = []
        for route in app.routes:
            if isinstance(route, APIRoute):
                methods = {m.upper() for m in (route.methods or set())}
                registered.append((methods, _compile_route_pattern(route.path), route.path))

        calls = _extract_js_api_calls()
        self.assertGreater(len(calls), 40, "Expected to extract >40 frontend API calls")

        missing = []
        for rel, method, path in calls:
            matched = any(
                method in methods and pattern.match(path)
                for methods, pattern, _ in registered
            )
            if not matched:
                missing.append(f"{rel}: {method} {path}")

        self.assertEqual(missing, [], "Frontend API calls missing matching backend routes:\n" + "\n".join(missing))


if __name__ == "__main__":
    unittest.main()
