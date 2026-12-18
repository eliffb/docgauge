import pytest

from app.modules.documents.language import detect_language


@pytest.mark.parametrize(
    ("text", "language"),
    [
        ("Şirketin geliri bu yıl arttı ve giderler için yeni bir plan yapıldı.", "turkish"),
        ("The income of the company rose and a new plan was made for this year.", "english"),
        ("Worker bir job alır ve lease için heartbeat gönderir.", "turkish"),
        ("1.234,56 7.890 | 42", "simple"),
        ("", "simple"),
    ],
)
def test_detect_language(text: str, language: str) -> None:
    assert detect_language([text]) == language
