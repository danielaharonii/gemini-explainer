# gemini-explainer-client

A small Python client for the Gemini Explainer Web API.

```bash
pip install --editable .        # from this folder
```

```python
from explainer_client import ExplainerClient

with ExplainerClient("http://127.0.0.1:5000") as client:
    uid = client.upload("lecture.pptx", email="me@gmail.com")   # the email is optional
    status = client.wait_until_done(uid)
    for slide in status.explanation:
        print(slide["slide_number"], slide["explanation"])

    latest = client.status_by_filename("lecture.pptx", "me@gmail.com")
    for upload in client.history("me@gmail.com"):
        print(upload.timestamp, upload.filename, upload.status)
```
