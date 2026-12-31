"""The QoS coordinator endpoint."""
from ..routing import router
from ..schema import qos

COORDINATOR = "/eadp.qoscoordinator.QOSCoordinator"


@router.method(COORDINATOR + "/ClientCall")
def client_call(call):
    request = call.read(qos.ClientCallRequest)
    address = getattr(call, "peer_address", "") or "127.0.0.1"
    return call.services.qos.client_call(request, address)
