"""client.config: named configuration blocks and their revisions."""
from ..routing import router
from ..schema import account

CONFIG = "/client.config.ClientConfig"

DEFAULT_CONFIG = "gamesettings"


@router.method(CONFIG + "/getConfig")
def get_config(call):
    request = call.read(account.GetConfigRequest)
    return call.services.catalog.config(request.name or DEFAULT_CONFIG)


@router.method(CONFIG + "/getConfigRevision")
def get_config_revision(call):
    """Look a block up by the revision digest the client holds."""
    request = call.read(account.GetConfigRevisionRequest)
    catalog = call.services.catalog
    found = catalog.config_by_revision(request.revision)
    if found is None:
        return catalog.config(DEFAULT_CONFIG)
    return found
