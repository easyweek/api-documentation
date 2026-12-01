#!/usr/bin/env python3
"""Build the OpenAPI 3 file and the Postman collection from the endpoint pages of developers.easyweek.io.

Usage: python3 tools/build_openapi.py <path to docusaurus/docs/api-reference/endpoints>
"""
import json
import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent
BASE = "https://my.easyweek.io/api/public/v2"
DOCS_SITE = "https://developers.easyweek.io/docs/api-reference/endpoints"
TAG_ORDER = ["Health", "Config", "Availability", "Booking", "Customers", "Services", "Staff", "Goods", "POS Orders",
             "Voucher templates"]
TAG_DESCRIPTIONS = {
    "Health": "Check that the API key and the workspace work.",
    "Config": "Workspace, locations, staff and services: everything you need to prepare a booking.",
    "Availability": "Free time slots for one service or for a cart of several services.",
    "Booking": "Create bookings and manage them: status, time, staff member, services and notes.",
    "Customers": "Customer records: list, create, read and update.",
    "Services": "Create, read and update services.",
    "Staff": "Block time in the calendar of a staff member.",
    "Goods": "Products sold at the point of sale.",
    "POS Orders": "Point of sale orders: calculate, create, pay and refund.",
    "Voucher templates": "Gift voucher templates: list, create, read and update.",
}
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
DATETIME_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?(\.\d+)?(Z|[+-]\d{2}:?\d{2})$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
PARAM_RE = re.compile(r"^- \*\*(?P<name>[^*]+)\*\* \(<Params>(?P<type>[a-z]+)</Params>, <Mark[^>]*>(?P<req>required|optional)</Mark>\):\s*(?P<desc>.*)$")
TYPE_MAP = {"string": "string", "integer": "integer", "boolean": "boolean", "array": "array", "object": "object",
            "enum": "string"}

# Real status codes checked on e2e with tools/check_collection.py (Laravel answers 201 for a newly created model).
CREATED = {"createBooking", "createCustomer", "createGood", "createService", "createVoucherTemplate",
           "createOrder", "createBlockedSpot"}


def fail(msg):
    raise SystemExit(f"build_openapi: {msg}")


def camel(slug):
    head, *rest = slug.split("-")
    return head + "".join(p.capitalize() for p in rest)


def clean_text(s, cat):
    s = re.sub(r"<Mark[^>]*>([^<]*)</Mark>", r"\1", s)
    s = re.sub(r"<Params>([^<]*)</Params>", r"\1", s)
    s = re.sub(r"\]\(([a-z0-9-]+)\.md\)", lambda m: f"]({DOCS_SITE}/{cat}/{m.group(1)}/)", s)
    return s.replace("—", "-").replace("–", "-").strip()


def parse_json(block, where):
    text = re.sub(r"^\s*//.*$", "", block, flags=re.M)
    text = re.sub(r",(\s*[}\]])", r"\1", text)
    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        fail(f"{where}: example is not JSON ({e})")


def section(md, heading):
    m = re.search(rf"^#{{2,3}} {re.escape(heading)}\s*$(.*?)(?=^#{{1,3}} |\Z)", md, flags=re.M | re.S)
    return m.group(1) if m else None


def first_json(text):
    if text is None:
        return None
    m = re.search(r"```json\s*\n(.*?)```", text, flags=re.S)
    return m.group(1) if m else None


def params(text):
    out = []
    for line in (text or "").splitlines():
        m = PARAM_RE.match(line.strip())
        if m:
            out.append(m.groupdict())
    return out


def infer(value):
    if value is None:
        return {"nullable": True}
    if isinstance(value, bool):
        return {"type": "boolean"}
    if isinstance(value, int):
        return {"type": "integer"}
    if isinstance(value, float):
        return {"type": "number"}
    if isinstance(value, str):
        s = {"type": "string"}
        if UUID_RE.match(value):
            s["format"] = "uuid"
        elif DATETIME_RE.match(value):
            s["format"] = "date-time"
        elif DATE_RE.match(value):
            s["format"] = "date"
        return s
    if isinstance(value, list):
        items = merge_all([infer(v) for v in value]) if value else {}
        return {"type": "array", "items": items}
    if isinstance(value, dict):
        return {"type": "object", "properties": {k: infer(v) for k, v in value.items()}}
    fail(f"unknown JSON value {value!r}")


def merge_all(schemas):
    out = schemas[0]
    for s in schemas[1:]:
        out = merge(out, s)
    return out


def merge(a, b):
    if a.get("nullable") and "type" not in a:
        return {**b, "nullable": True}
    if b.get("nullable") and "type" not in b:
        return {**a, "nullable": True}
    if a.get("type") != b.get("type"):
        if {a.get("type"), b.get("type")} == {"integer", "number"}:
            return {"type": "number"}
        return {}
    out = dict(a)
    if a.get("format") != b.get("format"):
        out.pop("format", None)
    if a["type"] == "object":
        props = dict(a.get("properties", {}))
        for k, v in b.get("properties", {}).items():
            props[k] = merge(props[k], v) if k in props else v
        out["properties"] = props
    if a["type"] == "array":
        ia, ib = a.get("items", {}), b.get("items", {})
        out["items"] = merge(ia, ib) if ia and ib else (ia or ib)
    if b.get("nullable"):
        out["nullable"] = True
    return out


def body_schema(example, body_params, where, cat):
    schema = infer(example) if example is not None else {"type": "object", "properties": {}}
    if schema.get("type") != "object":
        fail(f"{where}: request body example is not an object")
    props = schema.setdefault("properties", {})
    required = []
    for p in body_params:
        name, typ = p["name"], TYPE_MAP.get(p["type"])
        if typ is None:
            fail(f"{where}: unknown parameter type {p['type']}")
        prop = props.get(name)
        if prop is None or ("type" not in prop):
            prop = {"type": typ, **({"items": {}} if typ == "array" else {}), **({"nullable": True} if prop else {})}
        prop["description"] = clean_text(p["desc"], cat)
        props[name] = prop
        if p["req"] == "required":
            required.append(name)
    if required:
        schema["required"] = required
    return schema


def operation(path, cat, label):
    md = path.read_text(encoding="utf-8").replace("\r\n", "\n")
    where = f"{cat}/{path.name}"
    method = re.search(r"^## Method `([A-Z]+)`", md, flags=re.M)
    url = re.search(r"https://my\.easyweek\.io/api/public/v2(/[^\s`?]*)", md)
    title = re.search(r"^# (.+)$", md, flags=re.M)
    if not (method and url and title):
        fail(f"{where}: method, URL or title missing")
    route = url.group(1)
    slug = path.stem
    desc = re.search(r"^\*\*Description:\*\*\s*(.+)$", md, flags=re.M)
    description = clean_text(desc.group(1), cat) if desc else ""
    op = {
        "tags": [label],
        "operationId": camel(slug),
        "summary": title.group(1).strip(),
        "description": description,
        "externalDocs": {"url": f"{DOCS_SITE}/{cat}/{slug}/"},
    }
    parameters = []
    path_params = {p["name"]: p for p in params(section(md, "Path Parameters"))}
    for name in re.findall(r"\{([a-z_]+)\}", route):
        p = path_params.get(name)
        parameters.append({
            "name": name, "in": "path", "required": True,
            "description": clean_text(p["desc"], cat) if p else f"The UUID of the {name.removesuffix('_uuid').replace('_', ' ')}.",
            "schema": {"type": "string", "format": "uuid"},
        })
    for p in params(section(md, "Query Parameters")):
        typ = TYPE_MAP.get(p["type"]) or fail(f"{where}: unknown query type {p['type']}")
        schema = {"type": typ}
        if typ == "array":
            schema["items"] = {"type": "string"}
        parameters.append({"name": p["name"], "in": "query", "required": p["req"] == "required",
                           "description": clean_text(p["desc"], cat), "schema": schema})
    if parameters:
        op["parameters"] = parameters
    body_text = first_json(section(md, "Request body"))
    body_params = params(section(md, "Body Parameters"))
    request_example = parse_json(body_text, where) if body_text else None
    if request_example is not None or body_params:
        content = {"schema": body_schema(request_example, body_params, where, cat)}
        if request_example is not None:
            content["example"] = request_example
        op["requestBody"] = {"required": True, "content": {"application/json": content}}
    resp_text = first_json(section(md, "Example Response"))
    response_example = parse_json(resp_text, where) if resp_text else None
    code = "201" if op["operationId"] in CREATED else "200"
    ok = {"description": "Successful response."}
    if response_example is not None:
        ok["content"] = {"application/json": {"schema": infer(response_example), "example": response_example}}
    op["responses"] = {code: ok, **{c: {"$ref": f"#/components/responses/{n}"} for c, n in ERRORS}}
    if method.group(1) in ("POST", "PUT"):
        op["responses"]["422"] = {"$ref": "#/components/responses/ValidationError"}
    return route, method.group(1).lower(), op, request_example


ERRORS = [("401", "Unauthorized"), ("403", "Forbidden"), ("404", "NotFound"), ("429", "TooManyRequests")]


def components():
    message = {"type": "object", "properties": {"message": {"type": "string"}}}
    return {
        "securitySchemes": {
            "bearerAuth": {"type": "http", "scheme": "bearer",
                           "description": "The API key from Settings, Developers, API keys in your EasyWeek account."},
            "workspace": {"type": "apiKey", "in": "header", "name": "Workspace",
                          "description": "The slug of your EasyWeek workspace."},
        },
        "responses": {
            "Unauthorized": {"description": "The API key is missing, invalid or expired.",
                             "content": {"application/json": {"schema": message}}},
            "Forbidden": {"description": "The API key is valid but has no access to this resource.",
                          "content": {"application/json": {"schema": message}}},
            "NotFound": {"description": "The resource does not exist.",
                         "content": {"application/json": {"schema": message}}},
            "TooManyRequests": {"description": "More than 60 requests per minute."},
            "ValidationError": {
                "description": "The request has invalid or missing parameters.",
                "content": {"application/json": {"schema": {
                    "type": "object",
                    "properties": {"message": {"type": "string"},
                                   "errors": {"type": "object",
                                              "additionalProperties": {"type": "array", "items": {"type": "string"}}}},
                }}},
            },
        },
    }


INFO_DESCRIPTION = """The EasyWeek Public API connects your systems to [EasyWeek](https://easyweek.io/business), online booking and business management software for service businesses: salons, barbershops, clinics, studios, schools and rentals.

Use it to read locations, services and staff, find free time slots, create and manage bookings, keep customers in sync, and run POS orders, goods and gift voucher templates.

**Authentication.** Create an API key in your EasyWeek account under Settings, Developers, API keys. Send it as `Authorization: Bearer <key>` together with the `Workspace: <your workspace slug>` header.

**Limits.** 60 requests per minute. List endpoints are paginated with `page` and `per_page`. Money amounts are integers in minor units (10000 is 100.00).

Full guides, webhooks and the booking widget: [developers.easyweek.io](https://developers.easyweek.io)."""


def ping():
    return {
        "tags": ["Health"], "operationId": "ping", "summary": "Check the connection",
        "description": "Answers `pong` when the API key and the workspace are valid.",
        "externalDocs": {"url": "https://developers.easyweek.io/docs/api-reference/authentication/"},
        "responses": {"200": {"description": "The key and the workspace are valid.",
                              "content": {"application/json": {
                                  "schema": {"type": "object", "properties": {"ping": {"type": "string"},
                                                                              "version": {"type": "string"}}},
                                  "example": {"ping": "pong", "version": "v12.363.4"}}}},
                      "401": {"$ref": "#/components/responses/Unauthorized"}},
    }


def position(md):
    m = re.search(r"^sidebar_position:\s*(\d+)", md.read_text(encoding="utf-8"), flags=re.M)
    if not m:
        fail(f"{md}: sidebar_position missing")
    return int(m.group(1)), md.name


def build(endpoints_dir):
    paths = {"/ping": {"get": ping()}}
    folders = {}
    for cat_dir in sorted(p for p in endpoints_dir.iterdir() if p.is_dir()):
        label = json.loads((cat_dir / "_category_.json").read_text())["label"]
        if label not in TAG_ORDER:
            fail(f"category {label} is not in TAG_ORDER")
        for md in sorted(cat_dir.glob("*.md"), key=position):
            route, method, op, req_example = operation(md, cat_dir.name, label)
            if method in paths.setdefault(route, {}):
                fail(f"{method.upper()} {route} is documented twice")
            paths[route][method] = op
            folders.setdefault(label, []).append((route, method, op, req_example))
    spec = {
        "openapi": "3.0.3",
        "info": {
            "title": "EasyWeek Public API",
            "version": "2.0",
            "description": INFO_DESCRIPTION,
            "termsOfService": "https://easyweek.io/terms",
            "contact": {"name": "EasyWeek", "url": "https://developers.easyweek.io"},
            "x-logo": {"url": "https://storage.easyweek.io/logos/202312/logo-hor-light.png", "altText": "EasyWeek"},
        },
        "externalDocs": {"description": "EasyWeek developer documentation", "url": "https://developers.easyweek.io"},
        "servers": [{"url": BASE}],
        "security": [{"bearerAuth": [], "workspace": []}],
        "tags": [{"name": t, "description": TAG_DESCRIPTIONS[t]} for t in TAG_ORDER],
        "paths": dict(sorted(paths.items())),
        "components": components(),
    }
    return spec, folders


def postman_request(route, method, op, req_example):
    segments = [s for s in route.strip("/").split("/")]
    path_vars = []
    url_path = []
    for s in segments:
        m = re.fullmatch(r"\{([a-z_]+)\}", s)
        if m:
            url_path.append(f":{m.group(1)}")
            path_vars.append({"key": m.group(1), "value": f"{{{{{m.group(1)}}}}}"})
        else:
            url_path.append(s)
    query = [{"key": p["name"], "value": "", "description": p["description"], "disabled": not p["required"]}
             for p in op.get("parameters", []) if p["in"] == "query"]
    raw = "{{baseUrl}}/" + "/".join(url_path)
    url = {"raw": raw + ("?" + "&".join(f"{q['key']}=" for q in query) if query else ""),
           "host": ["{{baseUrl}}"], "path": url_path}
    if path_vars:
        url["variable"] = path_vars
    if query:
        url["query"] = query
    headers = [{"key": "Workspace", "value": "{{workspace}}"}, {"key": "Accept", "value": "application/json"}]
    request = {"method": method.upper(), "header": headers, "url": url,
               "description": op["description"] + f"\n\nDocs: {op['externalDocs']['url']}"}
    if req_example is not None:
        headers.append({"key": "Content-Type", "value": "application/json"})
        request["body"] = {"mode": "raw", "raw": json.dumps(req_example, indent=2, ensure_ascii=False),
                           "options": {"raw": {"language": "json"}}}
    item = {"name": op["summary"], "request": request}
    ok_code = next(iter(op["responses"]))
    example = op["responses"][ok_code].get("content", {}).get("application/json", {}).get("example")
    if example is not None:
        item["response"] = [{"name": "Example", "originalRequest": request, "code": int(ok_code),
                             "status": "Created" if ok_code == "201" else "OK", "_postman_previewlanguage": "json",
                             "header": [{"key": "Content-Type", "value": "application/json"}],
                             "body": json.dumps(example, indent=2, ensure_ascii=False)}]
    return item


def collection(spec, folders):
    variables = {"baseUrl": BASE, "apiKey": "", "workspace": ""}
    items = [{"name": "Health", "item": [postman_request("/ping", "get", spec["paths"]["/ping"]["get"], None)]}]
    for label in TAG_ORDER[1:]:
        reqs = [postman_request(*f) for f in folders.get(label, [])]
        for route, *_ in folders.get(label, []):
            for name in re.findall(r"\{([a-z_]+)\}", route):
                variables.setdefault(name, "")
        if reqs:
            items.append({"name": label, "item": reqs})
    return {
        "info": {"name": "EasyWeek Public API", "description": INFO_DESCRIPTION,
                 "schema": "https://schema.getpostman.com/json/collection/v2.1.0/collection.json"},
        "auth": {"type": "bearer", "bearer": [{"key": "token", "value": "{{apiKey}}", "type": "string"}]},
        "variable": [{"key": k, "value": v} for k, v in variables.items()],
        "item": items,
    }


class NoAliasDumper(yaml.SafeDumper):
    def ignore_aliases(self, data):
        return True


def drop_untyped_nullable(node):
    # A field that is null in every docs example has no known type: OpenAPI 3.0 wants it as an untyped schema.
    if isinstance(node, dict):
        if node.get("nullable") and "type" not in node:
            del node["nullable"]
        for k, v in node.items():
            if k != "example":
                drop_untyped_nullable(v)
    elif isinstance(node, list):
        for v in node:
            drop_untyped_nullable(v)


def main():
    if len(sys.argv) != 2:
        fail("pass the path to docusaurus/docs/api-reference/endpoints")
    spec, folders = build(Path(sys.argv[1]))
    drop_untyped_nullable(spec["paths"])
    (ROOT / "openapi").mkdir(exist_ok=True)
    (ROOT / "postman").mkdir(exist_ok=True)
    (ROOT / "openapi/easyweek-public-api.yaml").write_text(
        yaml.dump(spec, Dumper=NoAliasDumper, sort_keys=False, allow_unicode=True, width=120), encoding="utf-8")
    (ROOT / "openapi/easyweek-public-api.json").write_text(json.dumps(spec, indent=2, ensure_ascii=False) + "\n",
                                                           encoding="utf-8")
    (ROOT / "postman/EasyWeek-Public-API.postman_collection.json").write_text(
        json.dumps(collection(spec, folders), indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    ops = sum(len(v) for v in spec["paths"].values())
    print(f"{ops} operations, {len(spec['paths'])} paths")


if __name__ == "__main__":
    main()
