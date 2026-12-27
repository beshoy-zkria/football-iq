"""بديل للنشر على PythonAnywhere (WSGI): يلفّ تطبيق FastAPI بـa2wsgi.

الخطوات: pip install --user a2wsgi  ثم حط محتوى الملف ده في ملف الـWSGI بتاع الويب آب.
"""
import os
import sys

path = os.path.dirname(os.path.abspath(__file__))
if path not in sys.path:
    sys.path.insert(0, path)

os.environ.setdefault("FOOTBALLIQ_DB", os.path.join(path, "data", "footballiq.db"))

from a2wsgi import ASGIMiddleware  # noqa: E402
from app.main import app as asgi_app  # noqa: E402

application = ASGIMiddleware(asgi_app)
