class DomainError(Exception):
    """An expected failure with a stable code. The message is safe to show to the user."""

    code = "error"
    message = "The request could not be completed."

    def __init__(self, message: str | None = None) -> None:
        self.message = message or type(self).message
        super().__init__(self.message)


class InvalidCredentialsError(DomainError):
    code = "invalid_credentials"
    message = "Email or password is wrong."


class TooManyLoginsError(DomainError):
    code = "too_many_logins"
    message = "Too many failed logins. Try again later."

    def __init__(self, *, retry_after: int) -> None:
        super().__init__()
        self.retry_after = retry_after


class DocumentNotFoundError(DomainError):
    code = "document_not_found"
    message = "Document not found."


class JobNotFoundError(DomainError):
    code = "job_not_found"
    message = "Job not found."


class NothingToProcessError(DomainError):
    code = "nothing_to_process"
    message = "The document is being processed, or is ready and made with the current settings."


class FileTooLargeError(DomainError):
    code = "file_too_large"
    message = "The file is larger than the allowed size."


class NotAPdfError(DomainError):
    code = "not_a_pdf"
    message = "The file is not a PDF."


class InvalidCursorError(DomainError):
    code = "invalid_cursor"
    message = "The cursor is not valid."


class SearchUnavailableError(DomainError):
    code = "search_unavailable"
    message = "Search is not available right now. Try again in a minute."


class RerankingDisabledError(DomainError):
    code = "reranking_disabled"
    message = "This installation runs without a reranker."


class UploadConflictError(DomainError):
    code = "upload_conflict"
    message = "The same file was being deleted. Try again."


class ModelNotFoundError(DomainError):
    code = "model_not_found"
    message = "This installation offers no model with this id."


class ModelUnavailableError(DomainError):
    code = "model_unavailable"
    message = "This model is not set up completely on the server: its API key is missing."


class ModelCannotSeeError(DomainError):
    code = "model_cannot_see"
    message = "This model cannot read images, so it cannot be given the pages."


class ConversationNotFoundError(DomainError):
    code = "conversation_not_found"
    message = "Conversation not found."


class DatasetNotFoundError(DomainError):
    code = "dataset_not_found"
    message = "Dataset not found."


class DatasetExistsError(DomainError):
    code = "dataset_exists"
    message = "This workspace has a dataset with this name and version. Raise the version."


class DatasetPublishedError(DomainError):
    code = "dataset_published"
    message = "The dataset is published and cannot change. Make a new version."


class DatasetNotPublishedError(DomainError):
    code = "dataset_not_published"
    message = "Only a published dataset can be measured: publish it first."


class InvalidDatasetError(DomainError):
    code = "invalid_dataset"
    message = "The dataset is not valid."


class ExperimentNotFoundError(DomainError):
    code = "experiment_not_found"
    message = "Experiment not found."


class RunNotFoundError(DomainError):
    code = "run_not_found"
    message = "The experiment has no run with this key."


class InvalidExperimentError(DomainError):
    code = "invalid_experiment"
    message = "The experiment cannot run with these settings."


class DocumentsMissingError(DomainError):
    code = "documents_missing"
    message = "Some documents of the dataset are not uploaded and ready in this workspace."


class BudgetRequiredError(DomainError):
    code = "budget_required"
    message = "The experiment uses a paid model: give budget_usd."


class ExperimentFinishedError(DomainError):
    code = "experiment_finished"
    message = "The experiment has already finished."
