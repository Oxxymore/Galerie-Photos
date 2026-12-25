import io
import json
import os
import re
from datetime import datetime
from pathlib import Path

from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.http import MediaIoBaseDownload

# --- Configuration ---
OUTPUT_DIR = Path("content/galeries")
FOLDER_ID = os.environ["GDRIVE_FOLDER_ID"]
SERVICE_ACCOUNT_INFO = json.loads(os.environ["GDRIVE_SERVICE_ACCOUNT"])

SCOPES = ["https://www.googleapis.com/auth/drive.readonly"]
creds = service_account.Credentials.from_service_account_info(
    SERVICE_ACCOUNT_INFO, scopes=SCOPES
)
service = build("drive", "v3", credentials=creds)


def list_children(parent_id):
    results = (
        service.files()
        .list(
            q=f"'{parent_id}' in parents and trashed = false",
            fields="files(id, name, mimeType)",
            pageSize=100,
        )
        .execute()
    )
    return results.get("files", [])


def export_gdoc_to_text(file_id):
    request = service.files().export_media(fileId=file_id, mimeType="text/plain")
    buf = io.BytesIO()
    downloader = MediaIoBaseDownload(buf, request)
    done = False
    while not done:
        _, done = downloader.next_chunk()
    return buf.getvalue().decode("utf-8-sig").strip()


def download_file(file_id, dest_path):
    request = service.files().get_media(fileId=file_id)
    with open(dest_path, "wb") as f:
        downloader = MediaIoBaseDownload(f, request)
        done = False
        while not done:
            _, done = downloader.next_chunk()


def parse_metadata(raw_text, series_id):
    meta = {
        "id": series_id,
        "nom": series_id,
        "description": "",
        "date": datetime.today().strftime("%Y-%m-%d"),
        "type": "",
        "materiel": "",
    }
    body_lines = []
    for line in raw_text.splitlines():
        line = line.strip()
        if not line:
            continue
        match = re.match(r"^(nom|description|date|type|materiel)\s*:\s*(.*)$", line, re.I)
        if match:
            key = match.group(1).lower()
            val = match.group(2).strip()
            if key == "date":
                # Convertit DD/MM/YYYY en YYYY-MM-DD pour Hugo
                try:
                    val = datetime.strptime(val, "%d/%m/%Y").strftime("%Y-%m-%d")
                except ValueError:
                    pass
            meta[key] = val
        else:
            body_lines.append(line)
    return meta, "\n".join(body_lines)


def write_markdown(dest_file, meta, images, body):
    images_yaml = "\n".join([f'  - "{img}"' for img in sorted(images)])
    cover = sorted(images)[0] if images else ""
    content = f"""---
title: "{meta['nom']}"
id: "{meta['id']}"
description: "{meta['description']}"
date: {meta['date']}
type: "{meta['type']}"
materiel: "{meta['materiel']}"
cover: "{cover}"
images:
{images_yaml}
---

{body}
"""
    dest_file.write_text(content, encoding="utf-8")


def sync():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    years = list_children(FOLDER_ID)

    for year in years:
        if year["mimeType"] != "application/vnd.google-apps.folder":
            continue
        year_name = year["name"]
        series_folders = list_children(year["id"])

        for series in series_folders:
            if series["mimeType"] != "application/vnd.google-apps.folder":
                continue
            series_name = series["name"]
            series_id = f"{year_name}-{series_name}"
            local_dir = OUTPUT_DIR / year_name / series_name
            local_dir.mkdir(parents=True, exist_ok=True)

            files = list_children(series["id"])
            images = []
            raw_meta = ""

            for f in files:
                fname = f["name"]
                fmime = f["mimeType"]

                if fmime == "application/vnd.google-apps.document":
                    raw_meta = export_gdoc_to_text(f["id"])
                elif fname.lower().endswith((".jpg", ".jpeg", ".png", ".webp")):
                    dest_img = local_dir / fname
                    download_file(f["id"], dest_img)
                    images.append(fname)

            meta, body = parse_metadata(raw_meta, series_id)
            write_markdown(local_dir / "index.md", meta, images, body)
            print(f"Synchronisé : {series_id} ({len(images)} photos)")


if __name__ == "__main__":
    sync()
