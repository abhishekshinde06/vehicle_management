import pytest

from app.core.config import settings
from app.services import storage


@pytest.fixture(autouse=True)
def private_s3_test_client(monkeypatch):
    objects = {}

    class Body:
        def __init__(self, value):
            self.value = value

        def read(self):
            return self.value

    class FakeS3:
        def put_object(self, **kwargs):
            objects[kwargs["Key"]] = kwargs["Body"]

        def get_object(self, **kwargs):
            return {"Body": Body(objects[kwargs["Key"]])}

        def delete_object(self, **kwargs):
            objects.pop(kwargs["Key"], None)

        def generate_presigned_url(self, ClientMethod, Params, ExpiresIn):
            return f"https://private-s3.test/{Params['Key']}?expires={ExpiresIn}"

    client = FakeS3()
    monkeypatch.setattr(settings, "S3_BUCKET_NAME", "test-bucket")
    monkeypatch.setattr(settings, "AWS_REGION", "us-east-1")
    monkeypatch.setattr(storage, "get_s3_client", lambda: client)
    return client
