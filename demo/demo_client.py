#!/usr/bin/env python3
"""External-app demo client for POST /api/crm/deal/attachment.

Standard library only (no Pillow / requests needed on the client side).

  # run every scenario against a server
  python3 demo_client.py --url http://localhost:8069 --key <API_KEY> --lead-id 5

  # upload a real screenshot from disk
  python3 demo_client.py --url ... --key ... --lead-id 5 --image ~/Desktop/shot.png

  # (re)generate the sample JSON payloads in ./payloads
  python3 demo_client.py --write-payloads --lead-id 1
"""
import argparse
import base64
import json
import mimetypes
import os
import struct
import sys
import urllib.error
import urllib.request
import zlib

ENDPOINT = "/api/crm/deal/attachment"
HERE = os.path.dirname(os.path.abspath(__file__))


def make_png(width, height):
    """Build a 'screenshot-like' PNG (title bar + text-ish stripes) with zlib only."""
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    bar = b"\x00" + b"\x2b\x57\x9a" * width
    blank = b"\x00" + b"\xf5\xf5\xf5" * width
    text = b"\x00" + (b"\x33\x33\x33" * 5 + b"\xf5\xf5\xf5" * 3) * (width // 8) + b"\xf5\xf5\xf5" * (width % 8)
    rows = []
    for y in range(height):
        if y < max(1, height // 20):
            rows.append(bar)
        elif (y // 4) % 5 == 0 and y % 4 < 2:
            rows.append(text)
        else:
            rows.append(blank)
    ihdr = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr)
            + chunk(b"IDAT", zlib.compress(b"".join(rows), 9)) + chunk(b"IEND", b""))


def b64(raw):
    return base64.b64encode(raw).decode()


def scenarios(lead_id, image_path=None):
    small = make_png(800, 450)
    big = make_png(3840, 2160)
    yield ("Hợp lệ: PNG 800x450", 201, {
        "image_base64": b64(small), "filename": "Lỗi đăng nhập.png", "mimetype": "image/png", "lead_id": lead_id})
    yield ("Hợp lệ: PNG 4K -> tự resize 1920px", 201, {
        "image_base64": b64(big), "filename": "dashboard 4k.png", "mimetype": "image/png", "lead_id": lead_id})
    yield ("Hợp lệ: data URI prefix", 201, {
        "image_base64": "data:image/png;base64," + b64(small), "filename": "from-browser.png",
        "mimetype": "image/png", "lead_id": lead_id})
    if image_path:
        raw = open(os.path.expanduser(image_path), "rb").read()
        mime = mimetypes.guess_type(image_path)[0] or "application/octet-stream"
        yield ("Ảnh thật: %s" % os.path.basename(image_path), 201, {
            "image_base64": b64(raw), "filename": os.path.basename(image_path), "mimetype": mime, "lead_id": lead_id})
    yield ("Lỗi: base64 sai", 400, {
        "image_base64": "không-phải-base64!!", "filename": "x.png", "mimetype": "image/png", "lead_id": lead_id})
    yield ("Lỗi: MIME không cho phép (PDF)", 415, {
        "image_base64": b64(b"%PDF-1.7 fake"), "filename": "x.pdf", "mimetype": "application/pdf", "lead_id": lead_id})
    yield ("Lỗi: khai báo JPEG nhưng nội dung PNG", 415, {
        "image_base64": b64(small), "filename": "x.jpg", "mimetype": "image/jpeg", "lead_id": lead_id})
    yield ("Lỗi: Deal không tồn tại", 404, {
        "image_base64": b64(small), "filename": "x.png", "mimetype": "image/png", "lead_id": 99999999})
    yield ("Lỗi: thiếu lead_id", 400, {
        "image_base64": b64(small), "filename": "x.png", "mimetype": "image/png"})


def post(url, key, payload):
    req = urllib.request.Request(
        url.rstrip("/") + ENDPOINT,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", **({"Authorization": "Bearer " + key} if key else {})},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.status, json.loads(resp.read())
    except urllib.error.HTTPError as err:
        return err.code, json.loads(err.read() or b"{}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="http://localhost:8069")
    ap.add_argument("--key", help="Odoo API key (Preferences > Account Security > New API Key)")
    ap.add_argument("--lead-id", type=int, required=True)
    ap.add_argument("--image", help="optional path of a real image to upload")
    ap.add_argument("--write-payloads", action="store_true", help="write sample payloads to ./payloads and exit")
    args = ap.parse_args()

    if args.write_payloads:
        out = os.path.join(HERE, "payloads")
        os.makedirs(out, exist_ok=True)
        names = ["valid_png", "valid_png_4k_resize", "valid_data_uri", "invalid_base64",
                 "invalid_mimetype_pdf", "mimetype_mismatch", "deal_not_found", "missing_lead_id"]
        for name, (_label, _status, payload) in zip(names, scenarios(args.lead_id)):
            with open(os.path.join(out, name + ".json"), "w") as fh:
                json.dump(payload, fh, ensure_ascii=False)
            print("wrote payloads/%s.json (%d KB)" % (name, os.path.getsize(fh.name) // 1024))
        return 0

    if not args.key:
        ap.error("--key is required unless --write-payloads")

    failures = 0
    status, body = post(args.url, None, next(scenarios(args.lead_id))[2])
    rows = [("Lỗi: không có API key", 401, status, body)]
    for label, expected, payload in scenarios(args.lead_id, args.image):
        status, body = post(args.url, args.key, payload)
        rows.append((label, expected, status, body))

    for label, expected, status, body in rows:
        ok = status == expected
        failures += not ok
        if body.get("success"):
            d = body["data"]
            detail = "#%s %s  %dx%d  %s -> %s bytes%s" % (
                d["attachment_id"], d["name"], d["width"], d["height"], d["original_size"], d["file_size"],
                "  (resized từ %dx%d)" % (d["original_width"], d["original_height"]) if d["resized"] else "")
        else:
            err = body.get("error", {})
            detail = "%s: %s" % (err.get("code"), err.get("message"))
        print("%s %-40s HTTP %s  %s" % ("PASS" if ok else "FAIL", label, status, detail))
    print("\n%d/%d kịch bản đúng như mong đợi" % (len(rows) - failures, len(rows)))
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
