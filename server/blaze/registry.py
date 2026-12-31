"""Import every handler module, which registers it on the dispatcher.

Handlers register themselves with a decorator at import time, so a
module nobody imports answers nothing. Importing this one module is
how the server, and any tool, gets the whole command surface.
"""
from . import handlers        # noqa: F401
from . import authentication  # noqa: F401
from . import usersessions    # noqa: F401
from . import util            # noqa: F401
from . import gamemanager     # noqa: F401
from . import gameadmin       # noqa: F401
from . import gamebrowser     # noqa: F401
from . import messaging       # noqa: F401
from . import stats           # noqa: F401
from . import gamereporting   # noqa: F401
from . import redirector      # noqa: F401
