"""client.authentication: trading the client's credential for a session.

Kingston sends a one time auth code to viaAuthCode. Glacier sends
its EA access token to viaJWT, under /santiago.client, which the
transport strips before routing.
"""
from ..routing import router
from ..schema import account

AUTHENTICATION = "/client.authentication.ClientAuthentication"


@router.method(AUTHENTICATION + "/viaAuthCode")
def via_auth_code(call):
    request = call.read(account.ViaAuthCodeRequest)
    return call.services.identity.authenticate(call.session, request)


@router.method(AUTHENTICATION + "/viaJWT")
def via_jwt(call):
    request = call.read(account.ViaJwtRequest)
    return call.services.identity.authenticate_jwt(call.session, request)
