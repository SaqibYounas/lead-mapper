"""
The WSGI entry point, for gunicorn and anything else that serves traffic.

    gunicorn config.wsgi:application

**The default is production, and that is deliberate.** `manage.py` defaults to
`config.settings.development`, because a developer running `runserver` wants DEBUG and a
throwaway key. Nothing runs *this* module by accident: if a WSGI server is loading it,
something is serving requests to somebody.


`setdefault`, not an assignment, so an explicit `DJANGO_SETTINGS_MODULE` still wins --
including `config.settings.development`, if you really do want to point a WSGI server at
the development settings.
"""

import os

from django.core.wsgi import get_wsgi_application

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings.production")

application = get_wsgi_application()
