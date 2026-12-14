class DomainError(Exception):
    """An expected failure with a stable code. The message is safe to show to the user."""

    code = "error"
    message = "The request could not be completed."

    def __init__(self, message: str | None = None) -> None:
        self.message = message or type(self).message
        super().__init__(self.message)


class DocumentNotFoundError(DomainError):
    code = "document_not_found"
    message = "Document not found."


class FileTooLargeError(DomainError):
    code = "file_too_large"
    message = "The file is larger than the allowed size."


class NotAPdfError(DomainError):
    code = "not_a_pdf"
    message = "The file is not a PDF."


class InvalidCursorError(DomainError):
    code = "invalid_cursor"
    message = "The cursor is not valid."


class UploadConflictError(DomainError):
    code = "upload_conflict"
    message = "The same file was being deleted. Try again."
