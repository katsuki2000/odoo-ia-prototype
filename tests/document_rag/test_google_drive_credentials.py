from unittest.mock import patch

from engine.document_rag.ingestion import google_drive as drive


def test_a_credentials_file_is_loaded_as_a_service_account():
    with patch("google.oauth2.service_account.Credentials.from_service_account_file") as load:
        assert drive.load_credentials("/srv/miro/drive.json") is load.return_value
    load.assert_called_once_with("/srv/miro/drive.json", scopes=[drive.DRIVE_SCOPE])


def test_without_a_file_the_application_default_credentials_are_used():
    with patch("google.auth.default", return_value=("credentials", "project")):
        assert drive.load_credentials("") == "credentials"
