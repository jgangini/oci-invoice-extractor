import base64
import hashlib
import json
import logging
import os
import re
import time
import zipfile

import oci
import oracledb
from pypdf.errors import PyPdfError

from .documents import InputError, MAX_PDF, MAX_ZIP, pdf_members, read_archive
from .preview import preview
from .vision import VisionFallback, probe_gemini
from .worker import DocumentError, DocumentWorker

LOG = logging.getLogger(__name__)
ENGINE = "0.3.4"


def _pdf_receipt(relative_key):
    parts = relative_key.split("/")
    if (len(parts) >= 4 and all(parts[:-3]) and re.fullmatch(r"[0-9a-f]{32}", parts[-3])
            and parts[-2] == "original" and parts[-1].lower().endswith(".pdf")):
        return parts[-3]
    return None


def source_event(event, config):
    if event.get("eventType") != "com.oraclecloud.objectstorage.createobject":
        return None
    data = event.get("data") or {}
    details = data.get("additionalDetails") or {}
    key = data.get("resourceName")
    prefix = config["SOURCE_PREFIX"]
    if (details.get("bucketName") != config["BUCKET_NAME"]
            or details.get("namespace") != config["OBJECT_NAMESPACE"]
            or not isinstance(key, str) or not key.startswith(prefix)):
        return None
    relative = key[len(prefix):]
    parts = relative.split("/")
    if len(parts) >= 4 and parts[-2].lower() == "extracted":
        return None
    if not key.lower().endswith(".zip") and not _pdf_receipt(relative):
        return None
    return key, details.get("eTag") or details.get("etag"), details.get("versionId")


def _read_object(storage, ns, bucket, key, etag, params, max_size):
    response = storage.get_object(ns, bucket, key, if_match=etag, **params)
    try:
        return response.data.raw.read(max_size + 1)
    finally:
        response.data.close()


def _slug(filename):
    stem = filename.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    return re.sub(r"[^A-Za-z0-9_-]+", "-", stem)[:64].strip("-") or "document"


def _extracted_folder(prefix, original, etag, version):
    fingerprint = hashlib.sha256(json.dumps([original, version, etag]).encode()).hexdigest()[:32]
    parts = original[len(prefix):].split("/")
    if (len(parts) >= 4 and parts[-2] == "original" and re.fullmatch(r"[0-9a-f]{32}", parts[-3])
            and len(original.rsplit("/", 2)[0].encode()) <= 860):
        return original.rsplit("/", 2)[0] + "/extracted/" + fingerprint + "-"
    parent = original.rsplit("/", 1)[0] + "/"
    if len(parent.encode()) > 820:
        parent = f"{prefix}{parts[0]}/"
    return f"{parent}{_slug(original)}/{fingerprint}/extracted/"


def _store_member_pdf(storage, ns, bucket, folder, member, data):
    member_id = hashlib.sha256(member.encode()).hexdigest()[:24]
    key = f"{folder}{member_id}-{_slug(member)}.pdf"
    md5 = base64.b64encode(hashlib.md5(data, usedforsecurity=False).digest()).decode("ascii")
    try:
        storage.put_object(ns, bucket, key, data, if_none_match="*",
                           content_md5=md5, content_type="application/pdf")
    except oci.exceptions.ServiceError as exc:
        if exc.status not in (404, 412):
            raise
        # With create-only IAM a concurrent creator can surface as 404 or 412.
        existing = storage.head_object(ns, bucket, key).headers
        if existing.get("content-md5") != md5:
            raise DocumentError("extracted_object_conflict") from exc


class Store:
    def __init__(self, connection, signer=None):
        self.connection = connection
        self.cursor = connection.cursor()
        self.worker = DocumentWorker(vision=VisionFallback(connection, signer) if signer is not None else None)

    def call(self, name, *args):
        self.cursor.callproc("inv_data.inv_ingest." + name, list(args))

    def resume(self, batch_id, generation):
        args = [self.cursor.var(str, size=2048) for _ in range(3)]
        self.call("resume_batch", batch_id, generation, *args)
        return tuple(v.getvalue() for v in args)

    def open(self, key, etag, version):
        batch, gen = (self.cursor.var(int) for _ in range(2))
        payload = self.cursor.var(oracledb.DB_TYPE_CLOB)
        self.call("open_batch", key, etag, version, batch, gen, payload)
        self.connection.commit()
        if not batch.getvalue():
            return None
        return batch.getvalue(), gen.getvalue(), json.loads(payload.getvalue().read())

    def preview_original(self, receipt, revision, read):
        return preview(self.connection, self.worker, receipt, revision=revision, read_original=read)

    def member(self, batch, gen, archive, entry, template, preserve):
        run = self.cursor.var(int)
        self.call("start_member", batch, gen, entry.filename, ENGINE, run)
        if not run.getvalue():
            self.connection.rollback()
            return
        try:
            data = archive.read(entry)
            preserve(entry.filename, data)
            fields = self.worker.extract(data, template)
        except DocumentError as exc:
            self.call("fail_member", run.getvalue(), str(exc)[:80])
        except oci.exceptions.ServiceError:
            self.call("fail_member", run.getvalue(), "extracted_object_write_failed")
        except (ValueError, PyPdfError, RuntimeError, zipfile.BadZipFile) as exc:
            self.call("fail_member", run.getvalue(), type(exc).__name__)
        else:
            payload = self.cursor.var(oracledb.DB_TYPE_CLOB)
            payload.setvalue(0, json.dumps(fields, ensure_ascii=False))
            self.call("save_fields", run.getvalue(), payload)
        self.connection.commit()

    def index(self, batch, gen, members):
        names = self.cursor.var(oracledb.DB_TYPE_CLOB)
        names.setvalue(0, json.dumps([entry.filename for entry in members], ensure_ascii=False))
        completed = self.cursor.var(oracledb.DB_TYPE_CLOB)
        self.call("index_members", batch, gen, names, completed)
        self.connection.commit()
        result = completed.getvalue()
        return set(json.loads(result.read())) if result else set()

    def finish(self, batch, gen, count, code=None):
        self.call("finish_batch", batch, gen, count, code)
        self.connection.commit()


def process(event, config, store, storage, enqueue, budget=200, dispatch=False):
    continuation = "batch_id" in event and "generation" in event
    if continuation:
        try:
            key, etag, version = store.resume(int(event["batch_id"]), int(event["generation"]))
        except oracledb.DatabaseError as exc:
            if exc.args[0].code == 1403:
                return {"status": "superseded"}
            raise
    else:
        candidate = source_event(event, config)
        if candidate is None:
            return {"status": "ignored"}
        key, etag, version = candidate
    ns, bucket = config["OBJECT_NAMESPACE"], config["BUCKET_NAME"]
    params = {"version_id": version} if version else {}
    meta = storage.head_object(ns, bucket, key, **params).headers
    current = meta["etag"].strip('"')
    if etag and etag.strip('"') != current:
        return {"status": "superseded"}
    version = version or meta.get("version-id")
    if version:
        params["version_id"] = version
    receipt = _pdf_receipt(key[len(config["SOURCE_PREFIX"]):]) if not continuation else None
    if receipt:
        def read_pdf():
            if not 0 < int(meta["content-length"]) <= MAX_PDF:
                raise DocumentError("pdf_limit")
            try:
                return _read_object(storage, ns, bucket, key, meta["etag"], params, MAX_PDF)
            except oci.exceptions.ServiceError as exc:
                code = "source_changed" if exc.status == 412 else "source_unavailable"
                raise DocumentError(code) from exc

        return store.preview_original(receipt, (key, current, version), read_pdf)
    opened = store.open(key, current, version)
    if opened is None:
        return {"status": "ignored"}
    batch, gen, template = opened
    if continuation and gen != event["generation"]:
        return {"status": "superseded"}
    if int(meta["content-length"]) > MAX_ZIP:
        store.finish(batch, gen, 0, "archive_limit")
        return {"status": "invalid", "batch_id": batch}
    if dispatch and not continuation:
        enqueue(batch, gen)
        return {"status": "queued", "batch_id": batch}
    data = _read_object(storage, ns, bucket, key, meta["etag"], params, MAX_ZIP)
    folder = _extracted_folder(config["SOURCE_PREFIX"], key, current, version)

    def preserve(name, content):
        _store_member_pdf(storage, ns, bucket, folder, name, content)

    deadline = time.monotonic() + budget
    try:
        with read_archive(data) as archive:
            members = list(pdf_members(archive))
            if not members:
                raise InputError("no_pdf_members")
            completed = store.index(batch, gen, members)
            remaining = [entry for entry in members if entry.filename not in completed]
            for index, entry in enumerate(remaining, 1):
                store.member(batch, gen, archive, entry, template, preserve)
                if index < len(remaining) and time.monotonic() >= deadline:
                    enqueue(batch, gen)
                    return {"status": "continued", "batch_id": batch}
    except (InputError, zipfile.BadZipFile) as exc:
        store.finish(batch, gen, 0, str(exc) if isinstance(exc, InputError) else type(exc).__name__)
        return {"status": "invalid", "batch_id": batch}
    store.finish(batch, gen, len(members))
    return {"status": "processed", "batch_id": batch, "documents": len(members)}


def invoke(event, function_id):
    config = os.environ
    check_vision = event == {"operation": "check_gemini_access"}
    if not check_vision and "batch_id" not in event and "preview_id" not in event and source_event(event, config) is None:
        return {"status": "ignored"}
    signer = oci.auth.signers.get_resource_principals_signer()
    storage = oci.object_storage.ObjectStorageClient({}, signer=signer)
    secrets = oci.secrets.SecretsClient({}, signer=signer)
    secret = secrets.get_secret_bundle(config["DB_SECRET_OCID"]).data.secret_bundle_content.content

    def enqueue(batch, gen):
        management = oci.functions.FunctionsManagementClient({}, signer=signer)
        endpoint = management.get_function(function_id).data.invoke_endpoint
        client = oci.functions.FunctionsInvokeClient({}, signer=signer, service_endpoint=endpoint)
        payload = json.dumps({"batch_id": batch, "generation": gen}).encode("utf-8")
        accepted = client.invoke_function(function_id=function_id, invoke_function_body=payload, fn_invoke_type="detached")
        accepted.data.close()
        if accepted.status != 202:
            raise RuntimeError("Detached batch invocation was not accepted")

    with oracledb.connect(user=config["DB_USER"], password=base64.b64decode(secret).decode(),
                          dsn=config["DB_DSN"]) as conn:
        if check_vision:
            return {"status": probe_gemini(conn, signer)}
        store = Store(conn, signer=signer)
        try:
            if set(event) == {"preview_id"}:
                return preview(conn, store.worker, event["preview_id"])
            return process(event, config, store, storage, enqueue, dispatch=True)
        finally:
            store.worker.close()

