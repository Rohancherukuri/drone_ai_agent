"""The application object that uvicorn serves."""

from .api.app import create_app

app = create_app()
