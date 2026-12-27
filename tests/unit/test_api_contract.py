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


def _normalize_extracted_path(raw_path: str, tail: str, *, require_api_prefix: bool) -> str:
    path_only = raw_path.split("?", 1)[0]
    path_only = re.sub(r"(?<!/)\$\{[^}]+\}$", "", path_only)
    path_only = re.sub(r"\$\{[^}]+\}", "PLACEHOLDER", path_only)
    if path_only.endswith("/") and tail.lstrip().startswith("+"):
        path_only += "PLACEHOLDER"
    if require_api_prefix:
        return path_only
    return path_only if path_only.startswith("/api/") else f"/api{path_only}"


def _extract_js_api_calls() -> list[tuple[str, str, str]]:
    """Return list of (rel_file, method, full_api_path) found across js/."""
    calls: list[tuple[str, str, str]] = []
    # Capture file-local string bindings such as `const endpoint = '/ghost/kites'`
    # or `const ENDPOINT = '/ghost/press/photo'` or `let url = '/ghost/list_characters'`.
    var_binding_re = re.compile(
        r"\b(?:const|let|var)\s+(?P<name>[A-Za-z_$][A-Za-z0-9_$]*)\s*=\s*(?P<q>['\"`])(?P<path>/(?:api/|ghost/)[^'\"`]+?)(?P=q)"
    )
    # Match apiCall('/ghost/...', ...), apiCall(endpoint + '?...', ...), apiCall(ENDPOINT, { method: 'POST' })
    api_call_lit_re = re.compile(
        r"\b(?P<fn>apiCall|streamApiCall|downloadAuthenticatedFile)\(\s*(?P<q>['\"`])(?P<path>/[^'\"`]+?)(?P=q)(?P<tail>[^;]{0,220})",
        re.DOTALL,
    )
    api_call_var_re = re.compile(
        r"\b(?P<fn>apiCall|streamApiCall|downloadAuthenticatedFile)\(\s*(?P<var>[A-Za-z_$][A-Za-z0-9_$]*)(?P<tail>[^;]{0,220})",
        re.DOTALL,
    )
    api_call_tpl_var_re = re.compile(
        r"\b(?P<fn>apiCall|streamApiCall|downloadAuthenticatedFile)\(\s*`\$\{(?P<var>[A-Za-z_$][A-Za-z0-9_$]*)\}(?P<rest>[^`]*)`(?P<tail>[^;]{0,220})",
        re.DOTALL,
    )
    fetch_lit_re = re.compile(
        r"\bfetch\(\s*(?P<q>['\"`])(?P<path>/api/[^'\"`]+?)(?P=q)(?P<tail>[^;]{0,220})",
        re.DOTALL,
    )
    fetch_var_re = re.compile(
        r"\bfetch\(\s*(?P<var>[A-Za-z_$][A-Za-z0-9_$]*)(?P<tail>[^;]{0,220})",
        re.DOTALL,
    )
    method_re = re.compile(r"method\s*:\s*['\"]([A-Z]+)['\"]")

    def resolve_method(fn: str, tail: str) -> str:
        if fn == "streamApiCall":
            return "POST"
        if fn == "downloadAuthenticatedFile":
            return "GET"
        m = method_re.search(tail)
        return m.group(1) if m else "GET"

    for js_file in sorted(JS_DIR.rglob("*.js")):
        if "vendor" in js_file.parts:
            continue
        text = js_file.read_text(encoding="utf-8")
        rel = js_file.relative_to(REPO_ROOT).as_posix()
        bindings = {m.group("name"): m.group("path") for m in var_binding_re.finditer(text)}

        for match in api_call_lit_re.finditer(text):
            fn = match.group("fn")
            raw_path = match.group("path")
            tail = match.group("tail")
            if raw_path == "/ghost/${entry.kind}":
                # Dynamic pending-turn replay dispatches to environment_interact / npc_dialogue
                calls.append((rel, "POST", "/api/ghost/environment_interact"))
                calls.append((rel, "POST", "/api/ghost/npc_dialogue"))
                continue
            full_path = _normalize_extracted_path(raw_path, tail, require_api_prefix=False)
            calls.append((rel, resolve_method(fn, tail), full_path))

        for match in api_call_var_re.finditer(text):
            var_name = match.group("var")
            if var_name not in bindings:
                continue
            fn = match.group("fn")
            tail = match.group("tail")
            raw_path = bindings[var_name]
            full_path = _normalize_extracted_path(raw_path, tail, require_api_prefix=False)
            calls.append((rel, resolve_method(fn, tail), full_path))

        for match in api_call_tpl_var_re.finditer(text):
            var_name = match.group("var")
            if var_name not in bindings:
                continue
            fn = match.group("fn")
            tail = match.group("tail")
            raw_path = bindings[var_name] + match.group("rest")
            full_path = _normalize_extracted_path(raw_path, tail, require_api_prefix=False)
            calls.append((rel, resolve_method(fn, tail), full_path))

        for match in fetch_lit_re.finditer(text):
            raw_path = match.group("path")
            tail = match.group("tail")
            full_path = _normalize_extracted_path(raw_path, tail, require_api_prefix=True)
            m = method_re.search(tail)
            method = m.group(1) if m else "GET"
            calls.append((rel, method, full_path))

        for match in fetch_var_re.finditer(text):
            var_name = match.group("var")
            raw_path = bindings.get(var_name, "")
            if not raw_path.startswith("/api/"):
                continue
            tail = match.group("tail")
            full_path = _normalize_extracted_path(raw_path, tail, require_api_prefix=True)
            m = method_re.search(tail)
            method = m.group(1) if m else "GET"
            calls.append((rel, method, full_path))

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

        discovered = {(method, path) for _, method, path in calls}
        for expected in (
            ("GET", "/api/ghost/kites"),
            ("POST", "/api/ghost/kites"),
            ("GET", "/api/ghost/waymarks"),
            ("GET", "/api/ghost/waymarks/parallel"),
            ("POST", "/api/ghost/waymarks"),
            ("GET", "/api/ghost/press/photo"),
            ("POST", "/api/ghost/press/photo"),
            ("GET", "/api/ghost/list_characters"),
            ("GET", "/api/ghost/outings"),
            ("POST", "/api/ghost/outings"),
            ("GET", "/api/ghost/soundwalk"),
            ("POST", "/api/ghost/soundwalk"),
            ("GET", "/api/ghost/lantern"),
            ("POST", "/api/ghost/lantern"),
            ("GET", "/api/ghost/press"),
            ("POST", "/api/ghost/press"),
        ):
            self.assertIn(expected, discovered, f"Variable-bound or offline API call not discovered: {expected}")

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
