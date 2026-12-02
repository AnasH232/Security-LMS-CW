import os
import re
import stat
from dataclasses import dataclass
from pathlib import Path
from secrets import token_hex

from flask import Blueprint, abort, current_app, send_file
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from werkzeug.utils import secure_filename

from .audit import record_event
from .config import MAX_PDF_BYTES
from .models import Course, CourseMaterial, Submission, db
from .permissions import (
    can_view_submission,
    current_user,
    deny_access,
    login_required,
    record_id,
    visible_courses,
)

files = Blueprint("files", __name__)


class InvalidPDF(ValueError):
    pass


@dataclass(frozen=True)
class StoredPDF:
    key: str
    filename: str
    size: int


def storage_directory():
    configured = current_app.config["UPLOAD_DIR"]
    if configured is None:
        abort(503, "Private upload storage is unavailable.")

    try:
        directory = Path(configured).resolve(strict=True)
        info = directory.stat()
    except (OSError, ValueError):
        abort(503, "Private upload storage is unavailable.")

    project = Path(current_app.root_path).resolve().parent
    if (
        directory.is_relative_to(project)
        or not stat.S_ISDIR(info.st_mode)
        or info.st_uid != os.geteuid()
        or info.st_mode & 0o077
    ):
        abort(503, "Private upload storage is unavailable.")
    return directory


def display_filename(filename):
    clean = secure_filename(filename)
    stem = Path(clean).stem[:251] if clean.lower().endswith(".pdf") else "document"
    return f"{stem or 'document'}.pdf"


def valid_key(key):
    return isinstance(key, str) and re.fullmatch(r"[0-9a-f]{64}", key) is not None


def remove_file(path):
    try:
        path.unlink(missing_ok=True)
    except OSError:
        current_app.logger.warning("Could not remove an unused private upload.")


def save_pdf(upload):
    name = upload.filename or ""
    if Path(name).suffix.lower() != ".pdf" or upload.mimetype != "application/pdf":
        raise InvalidPDF("Choose a PDF file ending in .pdf.")

    header = upload.stream.read(16)
    if re.match(rb"%PDF-(1\.[0-7]|2\.0)(\r\n|\r|\n)", header) is None:
        raise InvalidPDF("The file does not have a valid PDF header.")

    key = token_hex(32)
    path = storage_directory() / key
    try:
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError:
        abort(503, "The PDF could not be saved.")

    size = len(header)
    try:
        with os.fdopen(descriptor, "wb") as destination:
            destination.write(header)
            while chunk := upload.stream.read(64 * 1024):
                size += len(chunk)
                if size > MAX_PDF_BYTES:
                    raise InvalidPDF("PDF files must be 10 MiB or smaller.")
                destination.write(chunk)
            destination.flush()
            os.fsync(destination.fileno())
    except (InvalidPDF, OSError) as error:
        remove_file(path)
        if isinstance(error, InvalidPDF):
            raise
        abort(503, "The PDF could not be saved.")

    return StoredPDF(key, display_filename(name), size)


def discard_replaced_file(key):
    if not valid_key(key):
        return
    try:
        with db.engine.connect() as connection:
            for model in (CourseMaterial, Submission):
                if (
                    connection.scalar(select(model.id).where(model.storage_key == key))
                    is not None
                ):
                    return
    except SQLAlchemyError:
        current_app.logger.warning("Could not confirm that a replaced PDF was unused.")
        return

    remove_file(storage_directory() / key)


def save_upload(record, upload, *, event, target_type, details, submitted_at=None):
    pdf = save_pdf(upload)
    previous_key = record.storage_key
    record.storage_key = pdf.key
    record.original_filename = pdf.filename
    record.file_size = pdf.size
    record.mime_type = "application/pdf"
    if submitted_at is not None:
        record.submitted_at = submitted_at

    committing = False
    try:
        db.session.add(record)
        db.session.flush()
        record_event(
            event,
            "success",
            actor_id=current_user().id,
            target_type=target_type,
            target_id=record.id,
            details=details,
        )
        db.session.flush()
        committing = True
        db.session.commit()
    except SQLAlchemyError as error:
        db.session.rollback()
        # Keep both files if the commit result is uncertain.
        if not committing or isinstance(error, IntegrityError):
            remove_file(storage_directory() / pdf.key)
        current_app.logger.warning("Could not commit private upload metadata.")
        abort(503, "The PDF could not be saved. Please try again.")

    discard_replaced_file(previous_key)


def pdf_response(record):
    if not valid_key(record.storage_key):
        return None
    path = storage_directory() / record.storage_key
    try:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except OSError:
        return None

    stream = os.fdopen(descriptor, "rb")
    info = os.fstat(stream.fileno())
    if (
        not stat.S_ISREG(info.st_mode)
        or info.st_uid != os.geteuid()
        or info.st_mode & 0o077
    ):
        stream.close()
        return None
    response = send_file(
        stream,
        download_name=display_filename(record.original_filename),
        mimetype="application/pdf",
        as_attachment=True,
        conditional=False,
    )
    response.content_length = info.st_size
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    return response


@files.get("/courses/<course_id>/materials/<material_id>/download")
@login_required
def material_download(course_id, material_id):
    course_id, material_id = record_id(course_id), record_id(material_id)
    if course_id is None or material_id is None:
        deny_access("course_material", material_id)

    allowed_courses = visible_courses(
        current_user(), "material.read"
    ).with_only_columns(Course.id)
    material = db.session.scalar(
        select(CourseMaterial).where(
            CourseMaterial.id == material_id,
            CourseMaterial.course_id == course_id,
            CourseMaterial.course_id.in_(allowed_courses),
        )
    )
    response = pdf_response(material) if material is not None else None
    if response is None:
        deny_access("course_material", material_id)
    return response


@files.get("/submissions/<submission_id>/download")
@login_required
def submission_download(submission_id):
    submission_id = record_id(submission_id)
    submission = db.session.get(Submission, submission_id) if submission_id else None
    if submission is None or not can_view_submission(current_user(), submission):
        deny_access("submission", submission_id)

    response = pdf_response(submission)
    if response is None:
        deny_access("submission", submission_id)
    return response
