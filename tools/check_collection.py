#!/usr/bin/env python3
"""Run every request of the Postman collection against a real workspace, chaining ids from earlier answers.

Writes data into the workspace (a service, a customer, bookings, goods, an order): use a test workspace only.
Usage: EASYWEEK_API_BASE=... EASYWEEK_API_KEY=... EASYWEEK_WORKSPACE=... python3 tools/check_collection.py
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parent.parent
COLLECTION = ROOT / "postman/EasyWeek-Public-API.postman_collection.json"


def env(name):
    value = os.environ.get(name)
    if not value:
        raise SystemExit(f"check_collection: {name} is required")
    return value


BASE, KEY, WORKSPACE = env("EASYWEEK_API_BASE").rstrip("/"), env("EASYWEEK_API_KEY"), env("EASYWEEK_WORKSPACE")


def load_requests():
    by_slug = {}
    for folder in json.loads(COLLECTION.read_text())["item"]:
        for item in folder["item"]:
            slug = re.search(r"/([a-z-]+)/$", item["request"]["description"].strip().split("Docs: ")[-1]).group(1)
            by_slug["ping" if slug == "authentication" else slug] = item
    return by_slug


REQUESTS = load_requests()
VARS = {}
RESULTS = []


def deep_merge(base, override):
    if isinstance(base, dict) and isinstance(override, dict):
        out = dict(base)
        for k, v in override.items():
            if v is DROP:
                out.pop(k, None)
            else:
                out[k] = deep_merge(base.get(k), v)
        return out
    return override


DROP = object()


def call(slug, path_vars=None, query=None, body=None, expect=None):
    item = REQUESTS[slug]
    req = item["request"]
    path = "/".join(str({**VARS, **(path_vars or {})}[seg[1:]]) if seg.startswith(":") else seg
                    for seg in req["url"]["path"])
    url = f"{BASE}/{path}"
    if query:
        url += "?" + "&".join(f"{k}={urllib.request.quote(str(v))}" for k, v in query.items())
    payload = None
    if "body" in req:
        payload = deep_merge(json.loads(req["body"]["raw"]), body or {})
    headers = {"Authorization": f"Bearer {KEY}", "Workspace": WORKSPACE, "Accept": "application/json"}
    if payload is not None:
        headers["Content-Type"] = "application/json"
    r = urllib.request.Request(url, method=req["method"], headers=headers,
                               data=json.dumps(payload).encode() if payload is not None else None)
    try:
        with urllib.request.urlopen(r, timeout=60) as resp:
            code, raw = resp.status, resp.read().decode()
    except urllib.error.HTTPError as e:
        code, raw = e.code, e.read().decode()
    answer = json.loads(raw) if raw.strip().startswith(("{", "[")) else raw
    documented = item.get("response", [{}])[0].get("code") if item.get("response") else None
    expected = expect or documented or 200
    example = json.loads(item["response"][0]["body"]) if item.get("response") else None
    missing = sorted(set(example) - set(answer)) if isinstance(example, dict) and isinstance(answer, dict) else []
    RESULTS.append({"slug": slug, "method": req["method"], "path": path, "code": code, "expected": expected,
                    "missing_keys": missing, "error": None if code == expected else raw[:300]})
    print(f"{'OK ' if code == expected else 'ERR'} {code} {req['method']} /{path}"
          + (f"  missing keys: {missing}" if missing else "") + ("" if code == expected else f"  {raw[:300]}"))
    return answer


def data(answer):
    return answer["data"] if isinstance(answer, dict) and "data" in answer else answer


def main():
    call("ping")
    call("get-workspace")
    VARS["location_uuid"] = data(call("get-locations"))[0]["uuid"]
    VARS["staffer_uuid"] = data(call("get-staffers"))[0]["uuid"]
    call("get-staffer-categories")
    call("get-service-categories")
    service = {"category_uuid": DROP, "location_uuids": [VARS["location_uuid"]], "staffer_uuids": [VARS["staffer_uuid"]],
               "live_in_widget": True}
    VARS["service_uuid"] = data(call("create-service", body=service))["uuid"]
    second = data(call("create-service", body={**service, "name": "Beard trim", "price": 2500}))["uuid"]
    call("get-service")
    call("update-service")
    call("get-services")
    # Earlier runs leave bookings behind: take the first weekday where every start time used below is still free.
    needed = {"10:00", "11:00", "13:00", "15:00"}
    day = (datetime.now(timezone.utc) + timedelta(days=7)).date()
    for _ in range(120):
        if day.weekday() < 5:
            slots = call("get-available-time-slots",
                         query={"service_uuid": VARS["service_uuid"], "staffer_uuid": VARS["staffer_uuid"],
                                "range_start": day.isoformat(), "range_end": (day + timedelta(days=1)).isoformat(),
                                "timezone": "Europe/Berlin"})
            starts = {s["start"] for d in slots["dates"] if d["date"] == day.isoformat() for s in d["slots"]}
            if needed <= starts:
                break
            RESULTS.pop()
        day += timedelta(days=1)
    else:
        raise SystemExit("check_collection: no weekday with free slots in 120 days")
    call("get-next-available-slots", query={"service_uuid": VARS["service_uuid"], "staffer_uuid": VARS["staffer_uuid"],
                                            "timezone": "Europe/Berlin"})
    cart_services = [{"service_uuid": VARS["service_uuid"], "staffer_uuid": VARS["staffer_uuid"]}, {"service_uuid": second}]
    call("get-cart-time-slots", body={"range_start": day.isoformat(), "range_end": (day + timedelta(days=1)).isoformat(),
                                      "services": cart_services})
    call("get-cart-next-slots", body={"services": cart_services})
    accounts = data(call("get-accounts"))
    VARS["account_uuid"] = accounts[0]["uuid"]
    VARS["customer_uuid"] = data(call("create-customer", body={"phone": "+491701234567", "email": "api-check@example.com"}))["uuid"]
    call("list-customers")
    call("get-customer")
    call("update-customer")
    berlin = ZoneInfo("Europe/Berlin")
    at = lambda h: datetime(day.year, day.month, day.day, h, tzinfo=berlin).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    booking = {"location_uuid": VARS["location_uuid"], "service_uuid": VARS["service_uuid"],
               "staffer_uuid": VARS["staffer_uuid"], "customer_phone": "+491701234567", "reserved_on": at(10),
               "booking_google_meet_guest_emails": DROP}
    created = data(call("create-booking", body=booking))
    VARS["booking_uuid"] = created["uuid"]
    call("list-bookings")
    call("get-booking")
    call("get-booking-statuses")
    statuses = data(call("get-all-booking-statuses"))
    call("update-booking-notes")
    call("update-booking-status", body={"status_uuid": statuses[0]["uuid"]})
    call("change-booking-staffer", body={"staffer_uuid": VARS["staffer_uuid"],
                                        "service_uuid": created["ordered_services"][0]["uuid"]})
    call("replace-booking-service", body={"service_uuid": second})
    call("reschedule-booking", body={"reserved_on": at(11), "is_send_notification_on_reschedule": False})
    call("set-booking-complete", body={"account_uuid": VARS["account_uuid"], "paid_amount": 1500})
    VARS["booking_uuid"] = data(call("create-booking", body={**booking, "reserved_on": at(13)}))["uuid"]
    call("set-booking-cancel")
    call("create-cart-booking", body={"location_uuid": VARS["location_uuid"], "timezone": "Europe/Berlin",
                                      "customer_phone": "+491701234567",
                                      "items": [{"datetime_start": at(15), "services": cart_services}]})
    call("create-blocked-spot", body={"location_uuid": VARS["location_uuid"], "starts_at": at(17), "ends_at": at(18)})
    sku = f"SKU-{int(datetime.now().timestamp())}"
    VARS["good_uuid"] = data(call("create-good", body={"category_uuid": DROP, "article": sku,
                                                       "initial_stock": {"location_uuid": VARS["location_uuid"]}}))["uuid"]
    call("list-goods")
    call("get-good")
    call("update-good", body={"article": sku})
    VARS["template_uuid"] = data(call("create-voucher-template", body={"branch_uuids": [VARS["location_uuid"]]}))["uuid"]
    call("list-voucher-templates")
    call("get-voucher-template")
    call("update-voucher-template")
    goods = [{"good_uuid": VARS["good_uuid"], "price": 1500, "quantity": 1}]
    call("calculate-order", body={"location_uuid": VARS["location_uuid"], "goods": goods, "promocode": DROP,
                                  "discount_amount": 0})
    order = {"location_uuid": VARS["location_uuid"], "staffer_uuid": VARS["staffer_uuid"],
             "customer_uuid": VARS["customer_uuid"], "goods": goods, "services": [], "vouchers": []}
    VARS["order_uuid"] = data(call("create-order", body=order))["uuid"]
    call("list-orders")
    call("get-order")
    call("pay-order", body={"account_uuid": VARS["account_uuid"]})
    # A card or cash payment settles in the background; refund answers 409 until it has.
    for attempt in range(10):
        time.sleep(3)
        call("refund-order")
        if RESULTS[-1]["code"] != 409 or attempt == 9:
            break
        RESULTS.pop()
    done = {r["slug"] for r in RESULTS}
    skipped = sorted(set(REQUESTS) - done)
    failed = [r for r in RESULTS if r["code"] != r["expected"]]
    out = ROOT / "tools/check_collection.last.json"
    out.write_text(json.dumps({"base": BASE, "results": RESULTS, "skipped": skipped}, indent=2) + "\n")
    print(f"\n{len(RESULTS)} calls, {len(failed)} failed, not called: {skipped}")
    sys.exit(1 if failed or skipped else 0)


if __name__ == "__main__":
    main()
